"""FastAPI TestClient tests for file validation, HTTP endpoints, demo scripts, and Gemini error handling."""

from __future__ import annotations

import io
import json
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient
import httpx
from PIL import Image
from reportlab.pdfgen import canvas

from invoice_intake.api import MAX_UPLOAD_BYTES, create_app
from invoice_intake.provider import FixtureProvider, GeminiProvider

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
                "reason": "Đối chiếu tổng tiền trang 1 là 458.75",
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

    def test_gemini_failure_does_not_fallback_to_fixture(self) -> None:
        gemini = GeminiProvider(
            api_key="k",
            model="m",
            transport=httpx.MockTransport(lambda _r: httpx.Response(500, text="server err")),
            sleep_fn=lambda _s: None,
        )
        client = self._client(providers={"fixture": FixtureProvider(), "gemini": gemini})
        up = client.post(
            "/api/documents",
            files={"file": ("demo-001.png", (ROOT / "demo" / "demo-001.png").read_bytes(), "image/png")},
        )
        doc = up.json()["document"]

        ext = client.post(
            f"/api/documents/{doc['id']}/extract",
            json={"expected_revision": doc["revision"], "provider": "gemini"},
        )
        self.assertEqual(ext.status_code, 200)
        failed_doc = ext.json()["document"]
        self.assertEqual(failed_doc["status"], "failed")
        self.assertIsNone(failed_doc["current_data"])
        self.assertEqual(failed_doc["extraction_runs"][0]["provider"], "gemini")
        self.assertEqual(failed_doc["extraction_runs"][0]["error_code"], "http_500")
        self.assertEqual(failed_doc["extraction_runs"][0]["attempts"], 3)


if __name__ == "__main__":
    unittest.main()
