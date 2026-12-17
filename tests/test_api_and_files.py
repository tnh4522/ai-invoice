"""FastAPI TestClient tests for file validation, HTTP endpoints, page rendering, and local AI handling."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import io
import json
from pathlib import Path
import tempfile
from threading import Event
import unittest
from unittest.mock import patch
from urllib.parse import unquote

from fastapi.testclient import TestClient
import httpx
from PIL import Image
from reportlab.pdfgen import canvas

from invoice_intake.api import MAX_UPLOAD_BYTES, create_app
from invoice_intake.provider import FixtureProvider, LocalAIProvider

ROOT = Path(__file__).resolve().parent.parent


def make_pdf_bytes(pages: int = 1) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf)
    for idx in range(pages):
        c.drawString(72, 720, f"Synthetic Test Page {idx + 1}")
        c.showPage()
    c.save()
    return buf.getvalue()


def make_png_bytes(width: int = 200, height: int = 120) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (width, height), color=(245, 245, 245))
    img.save(buf, format="PNG")
    return buf.getvalue()


def make_jpg_bytes(width: int = 200, height: int = 120) -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (width, height), color=(250, 250, 250))
    img.save(buf, format="JPEG")
    return buf.getvalue()


class TestApiAndFiles(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _client(self, providers=None) -> TestClient:
        app = create_app(
            db_path=self.tmp_path / "api.sqlite3",
            storage_dir=self.tmp_path / "uploads",
            providers=providers,
            reports_dir=ROOT / "reports",
            demo_dir=ROOT / "demo",
        )
        return TestClient(app)

    def test_ui_and_health_endpoints_served(self) -> None:
        client = self._client()
        self.assertEqual(client.get("/").status_code, 200)
        self.assertEqual(client.get("/static/app.js").status_code, 200)
        self.assertEqual(client.get("/docs").status_code, 200)
        health = client.get("/api/health").json()
        self.assertEqual(health["status"], "ok")
        self.assertEqual(health["default_provider"], "fixture")
        samples = client.get("/api/demo-samples").json()["samples"]
        self.assertEqual(len(samples), 3)

    def test_models_page_render_compare_and_feedback_endpoints(self) -> None:
        models_root = self.tmp_path / "models"
        m_dir = models_root / "demo-lilt"
        m_dir.mkdir(parents=True)
        (m_dir / "config.json").write_text(json.dumps({"architecture": "lilt_multihead"}), encoding="utf-8")
        (m_dir / "model_card.json").write_text(
            json.dumps({"model_id": "demo-lilt", "architecture": "lilt_multihead", "license": "MIT"}),
            encoding="utf-8",
        )
        (m_dir / "model.onnx").write_bytes(b"placeholder")
        with patch.dict("os.environ", {"INVOICE_INTAKE_DATA_DIR": str(self.tmp_path)}):
            app = create_app(
                db_path=self.tmp_path / "api2.sqlite3",
                storage_dir=self.tmp_path / "uploads2",
                reports_dir=ROOT / "reports",
                demo_dir=ROOT / "demo",
                models_dir=models_root,
                model_dir=m_dir,
            )
            client = TestClient(app)
            health = client.get("/api/health").json()
            self.assertEqual(health["local_ai_model"], "demo-lilt")
            self.assertIn("local_ai", health["available_providers"])
            self.assertNotIn("gemini", health["available_providers"])

            models = client.get("/api/models").json()
            self.assertEqual(models["total"], 1)
            self.assertTrue(models["models"][0]["ready"])

            up = client.post("/api/documents", files={"file": ("two.pdf", make_pdf_bytes(2), "application/pdf")})
            doc_id = up.json()["document"]["id"]
            p1 = client.get(f"/api/documents/{doc_id}/pages/1")
            self.assertEqual(p1.status_code, 200)
            self.assertEqual(p1.headers["content-type"], "image/png")
            self.assertTrue(p1.content.startswith(b"\x89PNG"))
            self.assertEqual(client.get(f"/api/documents/{doc_id}/pages/3").status_code, 404)

            rep_list = client.get("/api/reports").json()["reports"]
            names = [r["name"] for r in rep_list]
            self.assertIn("archived/gemini-dev-v1-part4-evaluation.json", names)
            cmp = client.get(
                "/api/reports/compare",
                params={
                    "a": "archived/gemini-dev-v1-part4-evaluation.json",
                    "b": "fixture-dev-evaluation.json",
                },
            )
            self.assertEqual(cmp.status_code, 200)
            self.assertIn("all_scored_rate", cmp.json()["metrics"])

            self.assertEqual(client.get("/api/reports/../../README.md").status_code, 404)
            self.assertEqual(client.get("/api/reports/..%2FREADME.md").status_code, 400)

            fb = client.post("/api/feedback/export")
            self.assertEqual(fb.status_code, 200)
            self.assertEqual(fb.json()["count"], 0)

    def test_upload_validation_rejects_bad_files_and_accepts_pdf_png_jpeg(self) -> None:
        client = self._client()

        # Empty file
        r_empty = client.post("/api/documents", files={"file": ("empty.pdf", b"", "application/pdf")})
        self.assertEqual(r_empty.status_code, 400)
        self.assertEqual(r_empty.json()["code"], "empty_file")

        # Spoofed extension (.pdf with plain text)
        r_spoof = client.post(
            "/api/documents",
            files={"file": ("evil.pdf", b"<html><script>alert(1)</script></html>", "application/pdf")},
        )
        self.assertEqual(r_spoof.status_code, 400)
        self.assertEqual(r_spoof.json()["code"], "unsupported_file_type")

        # Corrupt PDF
        r_corrupt_pdf = client.post(
            "/api/documents",
            files={"file": ("broken.pdf", b"%PDF-1.4\ngarbage", "application/pdf")},
        )
        self.assertEqual(r_corrupt_pdf.status_code, 400)
        self.assertEqual(r_corrupt_pdf.json()["code"], "corrupt_pdf")

        # > 10 pages PDF
        r_many_pages = client.post(
            "/api/documents",
            files={"file": ("11pages.pdf", make_pdf_bytes(11), "application/pdf")},
        )
        self.assertEqual(r_many_pages.status_code, 400)
        self.assertEqual(r_many_pages.json()["code"], "pdf_too_many_pages")

        # > 20M pixels PNG (5000x5000 = 25M pixels)
        r_huge_img = client.post(
            "/api/documents",
            files={"file": ("huge.png", make_png_bytes(5000, 5000), "image/png")},
        )
        self.assertEqual(r_huge_img.status_code, 400)
        self.assertEqual(r_huge_img.json()["code"], "image_too_many_pixels")

        # > 10 MiB file
        oversized = b"%PDF-1.4\n" + (b"0" * (MAX_UPLOAD_BYTES + 10))
        r_big = client.post(
            "/api/documents",
            files={"file": ("big.pdf", oversized, "application/pdf")},
        )
        self.assertEqual(r_big.status_code, 413)
        self.assertEqual(r_big.json()["code"], "file_too_large")

        # Valid JPEG even with wrong client content-type
        r_jpg = client.post(
            "/api/documents",
            files={"file": ("scan.jpg", make_jpg_bytes(), "application/octet-stream")},
        )
        self.assertEqual(r_jpg.status_code, 201)
        self.assertFalse(r_jpg.json()["duplicate"])
        self.assertEqual(r_jpg.json()["document"]["mime_type"], "image/jpeg")

    def test_approval_requires_explicit_boolean_confirmation(self) -> None:
        client = self._client()
        raw = (ROOT / "demo" / "demo-001.png").read_bytes()
        uploaded = client.post("/api/documents", files={"file": ("demo-001.png", raw)})
        url = "/api/documents/" + uploaded.json()["document"]["id"]
        doc = client.post(url + "/extract").json()["document"]
        self.assertEqual(doc["blocking_error_count"], 0)
        for fields, status in [
            ({}, 422),
            ({"confirmed": False}, 400),
            ({"confirmed": "true"}, 422),
            ({"confirmed": 1}, 422),
        ]:
            with self.subTest(fields=fields):
                response = client.post(
                    url + "/approve", json={"expected_revision": doc["revision"], **fields}
                )
                self.assertEqual(response.status_code, status)
                self.assertEqual(client.get(url).json()["document"], doc)

    def test_inline_preview_with_unicode_filenames(self) -> None:
        client = self._client()
        for filename, content, mime in [
            ("Invoice Summary — №12.pdf", make_pdf_bytes(), "application/pdf"),
            ("Scanned Invoice — §1.png", make_png_bytes(), "image/png"),
        ]:
            with self.subTest(filename=filename):
                up = client.post("/api/documents", files={"file": (filename, content, mime)})
                preview = client.get(f"/api/documents/{up.json()['document']['id']}/file")
                self.assertEqual(preview.status_code, 200)
                self.assertEqual(preview.content, content)
                self.assertEqual(preview.headers["content-type"], mime)
                disposition = preview.headers["content-disposition"]
                self.assertTrue(disposition.startswith("inline;"))
                self.assertIn(filename, unquote(disposition))

    def test_extraction_failures_are_audited_and_retryable(self) -> None:
        provider = FixtureProvider()
        client = self._client(providers={"fixture": provider})
        up = client.post("/api/documents", files={"file": ("sample.pdf", make_pdf_bytes())})
        doc = up.json()["document"]
        url = f"/api/documents/{doc['id']}/extract"
        info = client.app.state.store.get_document_file_info(doc["id"])
        original = Path(info["storage_path"])
        moved = original.rename(self.tmp_path / "moved.pdf")
        missing = client.post(url).json()["document"]
        moved.rename(original)
        with patch.object(provider, "extract", side_effect=RuntimeError("unexpected")):
            broken = client.post(url).json()["document"]
        for failed, code, attempts in [
            (missing, "file_read_failed", 0),
            (broken, "provider_exception", 1),
        ]:
            self.assertEqual(failed["status"], "failed")
            self.assertIsNone(failed["active_attempt_id"])
            run = failed["extraction_runs"][0]
            self.assertEqual(run["status"], "failed")
            self.assertEqual(run["error_code"], code)
            self.assertEqual(run["attempts"], attempts)
            self.assertTrue(any(
                row["event"] == "extraction_failed" and row["after"]["error_code"] == code
                for row in failed["audit_log"]
            ))
        retry = client.post(url, json={"expected_revision": broken["revision"]})
        self.assertEqual(retry.json()["document"]["status"], "needs_review")

    def test_concurrent_recovery_discards_late_provider_exception(self) -> None:
        started = Event()
        release = Event()

        def delayed_error(**kwargs):
            started.set()
            release.wait(timeout=5)
            raise RuntimeError("late failure")

        provider = FixtureProvider()
        with self._client(providers={"fixture": provider}) as client, ThreadPoolExecutor(1) as pool:
            up = client.post("/api/documents", files={"file": ("sample.pdf", make_pdf_bytes())})
            url = f"/api/documents/{up.json()['document']['id']}"
            with patch.object(provider, "extract", side_effect=delayed_error):
                pending = pool.submit(client.post, url + "/extract")
                try:
                    self.assertTrue(started.wait(timeout=5))
                    active = client.get("/api/documents").json()["documents"][0]
                    self.assertEqual(active["status"], "processing")
                    recovered = client.post(url + "/recover", json={"expected_revision": active["revision"]})
                    self.assertEqual(recovered.status_code, 200)
                finally:
                    release.set()
            late = pending.result(timeout=5)
            self.assertEqual(late.status_code, 409)
            self.assertEqual(late.json()["code"], "attempt_discarded")
            current = client.get(url).json()["document"]
            self.assertEqual(current["revision"], recovered.json()["document"]["revision"])
            self.assertEqual(current["extraction_runs"][0]["status"], "discarded")

    def test_demo_007_full_workflow_duplicate_and_replay_via_api(self) -> None:
        client = self._client()
        demo_bytes = (ROOT / "demo" / "demo-007.pdf").read_bytes()

        # Upload
        up = client.post(
            "/api/documents",
            files={"file": ("demo-007.pdf", demo_bytes, "application/pdf")},
        )
        self.assertEqual(up.status_code, 201)
        doc = up.json()["document"]
        doc_id = doc["id"]

        # Preview file endpoint
        preview = client.get(f"/api/documents/{doc_id}/file")
        self.assertEqual(preview.status_code, 200)
        self.assertEqual(preview.headers["content-type"], "application/pdf")
        self.assertEqual(preview.headers["x-content-type-options"], "nosniff")

        # Extract -> fixture intentionally returns 458.76 vs 458.75
        ext = client.post(
            f"/api/documents/{doc_id}/extract",
            json={"expected_revision": doc["revision"], "provider": "fixture"},
        )
        self.assertEqual(ext.status_code, 200)
        doc = ext.json()["document"]
        self.assertEqual(doc["status"], "needs_review")
        self.assertEqual(doc["blocking_error_count"], 1)
        self.assertEqual(doc["issues"][0]["code"], "total_mismatch")

        # Approve blocked
        app_fail = client.post(
            f"/api/documents/{doc_id}/approve",
            json={"expected_revision": doc["revision"], "confirmed": True},
        )
        self.assertEqual(app_fail.status_code, 409)
        self.assertEqual(app_fail.json()["code"], "validation_blocking_errors")

        # Fix total -> save review with reason
        fixed = dict(doc["current_data"])
        fixed["total"] = "458.75"
        rev = client.patch(
            f"/api/documents/{doc_id}/review",
            json={
                "expected_revision": doc["revision"],
                "reason": "Verified page 1 total is 458.75",
                "data": fixed,
            },
        )
        self.assertEqual(rev.status_code, 200)
        doc = rev.json()["document"]
        self.assertEqual(doc["blocking_error_count"], 0)
        self.assertEqual(doc["original_data"]["total"], "458.76")
        self.assertEqual(doc["current_data"]["total"], "458.75")

        # Approve
        app_ok = client.post(
            f"/api/documents/{doc_id}/approve",
            json={"expected_revision": doc["revision"], "confirmed": True},
        )
        self.assertEqual(app_ok.status_code, 200)
        doc = app_ok.json()["document"]
        self.assertEqual(doc["status"], "approved")

        # Export + replay
        exp1 = client.post(
            f"/api/documents/{doc_id}/export",
            json={"expected_revision": doc["revision"]},
        )
        self.assertEqual(exp1.status_code, 200)
        self.assertFalse(exp1.json()["replayed"])
        draft_id = exp1.json()["erp_draft"]["id"]

        exp2 = client.post(
            f"/api/documents/{doc_id}/export",
            json={"expected_revision": doc["revision"]},
        )
        self.assertEqual(exp2.status_code, 200)
        self.assertTrue(exp2.json()["replayed"])
        self.assertEqual(exp2.json()["erp_draft"]["id"], draft_id)

        drafts = client.get("/api/erp-drafts").json()["erp_drafts"]
        self.assertEqual(len(drafts), 1)

        # Upload duplicate bytes under different filename
        dup = client.post(
            "/api/documents",
            files={"file": ("demo-007-resubmitted.pdf", demo_bytes, "application/pdf")},
        )
        self.assertEqual(dup.status_code, 201)
        self.assertTrue(dup.json()["duplicate"])
        self.assertEqual(dup.json()["document"]["id"], doc_id)
        self.assertEqual(dup.json()["document"]["status"], "exported")

    def test_local_ai_failure_does_not_fallback_to_fixture(self) -> None:
        local_unconfigured = LocalAIProvider(model_dir=None)
        client = self._client(providers={"fixture": FixtureProvider(), "local_ai": local_unconfigured})
        up = client.post(
            "/api/documents",
            files={"file": ("demo-001.png", (ROOT / "demo" / "demo-001.png").read_bytes(), "image/png")},
        )
        doc = up.json()["document"]

        ext = client.post(
            f"/api/documents/{doc['id']}/extract",
            json={"expected_revision": doc["revision"], "provider": "local_ai"},
        )
        self.assertEqual(ext.status_code, 200)
        failed_doc = ext.json()["document"]
        self.assertEqual(failed_doc["status"], "failed")
        self.assertIsNone(failed_doc["current_data"])
        self.assertEqual(failed_doc["extraction_runs"][0]["provider"], "local_ai")
        self.assertEqual(failed_doc["extraction_runs"][0]["error_code"], "model_not_configured")
        self.assertEqual(failed_doc["extraction_runs"][0]["attempts"], 0)


if __name__ == "__main__":
    unittest.main()
