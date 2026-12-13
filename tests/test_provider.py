"""Unit tests for FixtureProvider and GeminiProvider using httpx.MockTransport."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import unittest

import httpx

from invoice_intake.provider import FixtureProvider, GeminiProvider, SYSTEM_PROMPT

ROOT = Path(__file__).resolve().parent.parent


def valid_invoice_json() -> dict:
    return {
        "document_type": "invoice",
        "supplier_name": "Demo Supply Studio",
        "supplier_tax_id": "DEMO-TAX-001",
        "invoice_number": "DEMO-2026-001",
        "invoice_date": "2026-11-01",
        "due_date": "2026-11-30",
        "currency": "USD",
        "subtotal": "240.00",
        "tax_total": "24.00",
        "shipping_total": "10.00",
        "total": "274.00",
        "line_items": [
            {
                "description": "Demo service A",
                "quantity": "2",
                "unit_price": "75.00",
                "line_discount": "0.00",
                "line_total": "150.00",
            }
        ],
        "evidence": [{"field": "total", "page": 1, "quote": "Total USD 274.00"}],
    }


class TestProviders(unittest.TestCase):
    def test_fixture_provider_loads_demo_files_with_expected_errors(self) -> None:
        provider = FixtureProvider()
        demo007 = ROOT / "demo" / "demo-007.pdf"
        raw = demo007.read_bytes()
        res = provider.extract(
            file_bytes=raw,
            mime_type="application/pdf",
            filename="demo-007.pdf",
            sha256=hashlib.sha256(raw).hexdigest(),
        )
        self.assertTrue(res.ok)
        self.assertIsNotNone(res.data)
        self.assertEqual(res.data.total, "458.76")

    def test_fixture_provider_strict_catalog_misses_unknown_sha(self) -> None:
        provider = FixtureProvider(strict_catalog=True, allow_filename_lookup=False)
        res = provider.extract(
            file_bytes=b"%PDF-1.4...",
            mime_type="application/pdf",
            filename="unknown.pdf",
            sha256="0" * 64,
        )
        self.assertFalse(res.ok)
        self.assertEqual(res.error_code, "fixture_not_found")

    def test_fixture_provider_catches_invalid_schema_fixture(self) -> None:
        sha = "a" * 64
        bad = valid_invoice_json()
        bad["total"] = 274.0
        provider = FixtureProvider(
            entries_by_sha={sha: {"model": "fixture-sim-v1", "prediction": bad}},
            strict_catalog=True,
        )
        res = provider.extract(
            file_bytes=b"bytes",
            mime_type="application/pdf",
            filename="bad.pdf",
            sha256=sha,
        )
        self.assertFalse(res.ok)
        self.assertEqual(res.error_code, "schema_validation_failed")
        self.assertIsNotNone(res.raw_response)

    def test_gemini_requires_api_key_and_model(self) -> None:
        p_no_key = GeminiProvider(api_key="", model="gemini-test")
        res1 = p_no_key.extract(
            file_bytes=b"abc", mime_type="application/pdf", filename="a.pdf", sha256="1" * 64
        )
        self.assertFalse(res1.ok)
        self.assertEqual(res1.error_code, "missing_api_key")
        self.assertEqual(res1.attempts, 0)

        p_no_model = GeminiProvider(api_key="test-key", model="")
        res2 = p_no_model.extract(
            file_bytes=b"abc", mime_type="application/pdf", filename="a.pdf", sha256="1" * 64
        )
        self.assertFalse(res2.ok)
        self.assertEqual(res2.error_code, "missing_model")
        self.assertEqual(res2.attempts, 0)

    def test_gemini_request_headers_payload_and_usage_metadata(self) -> None:
        captured: dict = {}

        def handler(request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            captured["headers"] = dict(request.headers)
            captured["body"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(
                200,
                json={
                    "modelVersion": "gemini-test-model-001",
                    "candidates": [
                        {
                            "finishReason": "STOP",
                            "content": {"parts": [{"text": json.dumps(valid_invoice_json())}]},
                        }
                    ],
                    "usageMetadata": {
                        "promptTokenCount": 512,
                        "candidatesTokenCount": 144,
                        "thoughtsTokenCount": 32,
                        "totalTokenCount": 688,
                    },
                },
            )

        provider = GeminiProvider(
            api_key="secret-key",
            model="gemini-test-model",
            transport=httpx.MockTransport(handler),
        )
        res = provider.extract(
            file_bytes=b"%PDF-1.4 sample",
            mime_type="application/pdf",
            filename="inv.pdf",
            sha256="2" * 64,
        )
        self.assertTrue(res.ok)
        self.assertEqual(captured["headers"]["x-goog-api-key"], "secret-key")
        self.assertNotIn("key=", captured["url"])
        self.assertEqual(
            captured["body"]["generationConfig"]["responseMimeType"], "application/json"
        )
        self.assertIn("responseSchema", captured["body"]["generationConfig"])
        self.assertEqual(
            captured["body"]["systemInstruction"]["parts"][0]["text"], SYSTEM_PROMPT
        )
        self.assertIn("inlineData", captured["body"]["contents"][0]["parts"][1])
        self.assertEqual(res.model, "gemini-test-model-001")
        self.assertEqual(res.input_tokens, 512)
        self.assertEqual(res.output_tokens, 144)
        self.assertEqual(res.usage_metadata["thoughtsTokenCount"], 32)
        self.assertEqual(res.attempts, 1)

    def test_gemini_retries_on_429_and_503_then_succeeds(self) -> None:
        calls = 0
        sleeps: list[float] = []

        def handler(_request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls == 1:
                return httpx.Response(429, json={"error": "rate_limit"})
            if calls == 2:
                return httpx.Response(503, json={"error": "unavailable"})
            return httpx.Response(
                200,
                json={
                    "candidates": [
                        {
                            "finishReason": "STOP",
                            "content": {"parts": [{"text": json.dumps(valid_invoice_json())}]},
                        }
                    ],
                    "usageMetadata": {"promptTokenCount": 100, "candidatesTokenCount": 50},
                },
            )

        provider = GeminiProvider(
            api_key="k",
            model="m",
            transport=httpx.MockTransport(handler),
            sleep_fn=sleeps.append,
        )
        res = provider.extract(
            file_bytes=b"abc", mime_type="image/png", filename="a.png", sha256="3" * 64
        )
        self.assertTrue(res.ok)
        self.assertEqual(calls, 3)
        self.assertEqual(res.attempts, 3)
        self.assertEqual(len(sleeps), 2)

    def test_gemini_retries_timeout_up_to_3_attempts_and_does_not_fallback(self) -> None:
        calls = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            raise httpx.ReadTimeout("timed out", request=request)

        provider = GeminiProvider(
            api_key="k",
            model="m",
            transport=httpx.MockTransport(handler),
            sleep_fn=lambda _s: None,
        )
        res = provider.extract(
            file_bytes=b"abc", mime_type="image/png", filename="a.png", sha256="4" * 64
        )
        self.assertFalse(res.ok)
        self.assertEqual(res.provider, "gemini")
        self.assertEqual(res.error_code, "timeout")
        self.assertEqual(calls, 3)
        self.assertEqual(res.attempts, 3)

    def test_gemini_does_not_retry_http_400(self) -> None:
        calls = 0

        def handler(_request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(400, json={"error": {"message": "Bad schema"}})

        provider = GeminiProvider(
            api_key="k",
            model="m",
            transport=httpx.MockTransport(handler),
            sleep_fn=lambda _s: None,
        )
        res = provider.extract(
            file_bytes=b"abc", mime_type="application/pdf", filename="a.pdf", sha256="5" * 64
        )
        self.assertFalse(res.ok)
        self.assertEqual(res.error_code, "http_400")
        self.assertEqual(calls, 1)
        self.assertEqual(res.attempts, 1)

    def test_gemini_handles_max_tokens_blocked_invalid_json_and_bad_schema(self) -> None:
        scenarios = [
            (
                {
                    "promptFeedback": {"blockReason": "SAFETY"},
                    "candidates": [],
                },
                "prompt_blocked",
            ),
            (
                {
                    "candidates": [
                        {"finishReason": "MAX_TOKENS", "content": {"parts": [{"text": '{"doc'}]}}
                    ]
                },
                "max_tokens_truncated",
            ),
            (
                {
                    "candidates": [
                        {"finishReason": "STOP", "content": {"parts": [{"text": "{not json"}]}}
                    ]
                },
                "invalid_json",
            ),
            (
                {
                    "candidates": [
                        {
                            "finishReason": "STOP",
                            "content": {
                                "parts": [
                                    {
                                        "text": json.dumps(
                                            {**valid_invoice_json(), "total": 274.0}
                                        )
                                    }
                                ]
                            },
                        }
                    ]
                },
                "schema_validation_failed",
            ),
        ]
        for body, expected_code in scenarios:
            provider = GeminiProvider(
                api_key="k",
                model="m",
                transport=httpx.MockTransport(lambda _r, b=body: httpx.Response(200, json=b)),
            )
            res = provider.extract(
                file_bytes=b"abc", mime_type="image/png", filename="a.png", sha256="6" * 64
            )
            self.assertFalse(res.ok, expected_code)
            self.assertEqual(res.error_code, expected_code)
            self.assertIsNotNone(res.raw_response)


if __name__ == "__main__":
    unittest.main()
