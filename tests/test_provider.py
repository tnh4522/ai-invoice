"""Unit tests for FixtureProvider and LocalAIProvider (no silent fallback)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from invoice_intake.config import load_local_ai_config
from invoice_intake.inference_runtime import ModelPrediction
from invoice_intake.ingestion import OcrUnavailableError, WordToken
from invoice_intake.provider import FixtureProvider, LocalAIProvider
from invoice_intake.schema import InvoiceExtraction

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
        "evidence": [
            {
                "field": "total",
                "page": 1,
                "quote": "Total USD 274.00",
                "bbox": [600, 700, 900, 740],
                "confidence": 0.96,
                "source": "pdf_text",
            }
        ],
    }


class _StubRunner:
    model_id = "lilt-test-v1"
    architecture = "lilt_multihead"

    def predict(self, document):
        return ModelPrediction(
            model_id=self.model_id,
            architecture=self.architecture,
            extraction=InvoiceExtraction.model_validate(valid_invoice_json()),
            field_confidences={"total": 0.96, "supplier_name": 0.91},
            document_type_probs={"invoice": 0.98, "credit_note": 0.01, "other": 0.01},
            page_tag_ids=[[0] * len(p.tokens) for p in document.pages],
            page_token_confidences=[[0.99] * len(p.tokens) for p in document.pages],
            inference_ms=18,
            postprocess_ms=3,
            model_sha256="b" * 64,
            quantization="fp32",
            row_grouping_mode="biaffine",
        )


class _StubOcr:
    name = "stub-ocr"

    def recognize(self, image):
        _ = image
        return [
            WordToken(text="Demo", bbox=(10, 10, 60, 30), confidence=0.95, source="ocr"),
            WordToken(text="274.00", bbox=(700, 700, 820, 730), confidence=0.99, source="ocr"),
        ]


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

    def test_local_ai_fails_cleanly_when_unconfigured_or_missing_dir(self) -> None:
        provider = LocalAIProvider(model_dir=None)
        res = provider.extract(
            file_bytes=b"%PDF-1.4...",
            mime_type="application/pdf",
            filename="a.pdf",
            sha256="1" * 64,
        )
        self.assertFalse(res.ok)
        self.assertEqual(res.provider, "local_ai")
        self.assertEqual(res.error_code, "model_not_configured")
        self.assertEqual(res.attempts, 0)

    def test_local_ai_extracts_digital_pdf_and_reports_diagnostics(self) -> None:
        provider = LocalAIProvider(runner=_StubRunner(), ocr_mode="auto")
        raw = (ROOT / "demo" / "demo-007.pdf").read_bytes()
        res = provider.extract(
            file_bytes=raw,
            mime_type="application/pdf",
            filename="demo-007.pdf",
            sha256=hashlib.sha256(raw).hexdigest(),
        )
        self.assertTrue(res.ok)
        self.assertEqual(res.model, "lilt-test-v1")
        self.assertGreater(res.input_tokens or 0, 20)
        self.assertEqual(res.usage_metadata["page_sources"], ["pdf_text"])
        self.assertEqual(res.usage_metadata["row_grouping_mode"], "biaffine")
        self.assertEqual(res.usage_metadata["min_field_confidence"], 0.91)
        self.assertEqual(res.data.evidence[0].bbox, [600, 700, 900, 740])

    def test_local_ai_force_ocr_uses_ocr_engine_and_handles_unavailable(self) -> None:
        provider = LocalAIProvider(runner=_StubRunner(), ocr_mode="force", ocr_engine=_StubOcr())
        raw = (ROOT / "demo" / "demo-007.pdf").read_bytes()
        res = provider.extract(
            file_bytes=raw,
            mime_type="application/pdf",
            filename="demo-007.pdf",
            sha256=hashlib.sha256(raw).hexdigest(),
        )
        self.assertTrue(res.ok)
        self.assertEqual(res.usage_metadata["page_sources"], ["ocr"])
        self.assertEqual(res.usage_metadata["ocr_engine"], "stub-ocr")

        class _BrokenOcr:
            name = "broken"

            def recognize(self, image):
                _ = image
                raise OcrUnavailableError("missing rapidocr")

        p2 = LocalAIProvider(runner=_StubRunner(), ocr_engine=_BrokenOcr())
        png = (ROOT / "demo" / "demo-001.png").read_bytes()
        res2 = p2.extract(
            file_bytes=png,
            mime_type="image/png",
            filename="demo-001.png",
            sha256=hashlib.sha256(png).hexdigest(),
        )
        self.assertFalse(res2.ok)
        self.assertEqual(res2.error_code, "ocr_engine_unavailable")

    def test_local_ai_config_reads_dotenv_and_env_overrides(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / ".env").write_text(
                "LOCAL_AI_MODEL_DIR=artifacts/models/m1\nLOCAL_AI_OCR_MODE=force\nLOCAL_AI_CONFIDENCE_THRESHOLD=0.75\n",
                encoding="utf-8",
            )
            cfg = load_local_ai_config(root)
            self.assertEqual(cfg.ocr_mode, "force")
            self.assertAlmostEqual(cfg.confidence_threshold, 0.75)
            self.assertEqual(cfg.model_dir, root / "artifacts/models/m1")


if __name__ == "__main__":
    unittest.main()
