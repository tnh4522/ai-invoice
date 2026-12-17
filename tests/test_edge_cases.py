"""Additional edge-case tests across schema, validation, store, API, batch, and evaluator."""

from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from fastapi.testclient import TestClient
import httpx
from pydantic import ValidationError

from invoice_intake.api import create_app
from invoice_intake.evaluate import evaluate_predictions
from invoice_intake.provider import ExtractionResult, LocalAIProvider, PIPELINE_VERSION as PROMPT_VERSION
from invoice_intake.run_batch import run_batch
from invoice_intake.schema import InvoiceExtraction
from invoice_intake.store import InvoiceStore, StoreError
from invoice_intake.validation import compute_business_key, validate_invoice

ROOT = Path(__file__).resolve().parent.parent


def _base_invoice() -> dict:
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
            },
            {
                "description": "Demo service B",
                "quantity": "3",
                "unit_price": "35.00",
                "line_discount": "15.00",
                "line_total": "90.00",
            },
        ],
        "evidence": [{"field": "total", "page": 1, "quote": "Total USD 274.00"}],
    }


class TestEdgeCases(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.tmp_path = Path(self.tmp.name)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _make_store(self) -> InvoiceStore:
        return InvoiceStore(self.tmp_path / "edge.sqlite3", self.tmp_path / "uploads")

    def _make_client(self) -> TestClient:
        app = create_app(
            db_path=self.tmp_path / "api.sqlite3",
            storage_dir=self.tmp_path / "api_uploads",
            reports_dir=ROOT / "reports",
            demo_dir=ROOT / "demo",
        )
        return TestClient(app)

    def test_schema_rejects_bool_for_strings_and_ints(self) -> None:
        payload = _base_invoice()
        payload["supplier_name"] = True
        with self.assertRaises(ValidationError):
            InvoiceExtraction.model_validate(payload)

    def test_schema_rejects_missing_line_item_key_and_extra_line_key(self) -> None:
        p1 = _base_invoice()
        del p1["line_items"][0]["line_discount"]
        with self.assertRaises(ValidationError):
            InvoiceExtraction.model_validate(p1)

        p2 = _base_invoice()
        p2["line_items"][0]["sku"] = "ABC"
        with self.assertRaises(ValidationError):
            InvoiceExtraction.model_validate(p2)

    def test_schema_rejects_extra_evidence_key(self) -> None:
        p = _base_invoice()
        p["evidence"][0]["confidence"] = 0.9
        parsed = InvoiceExtraction.model_validate(p)
        self.assertEqual(parsed.evidence[0].confidence, 0.9)

        p["evidence"][0]["unexpected_key"] = "nope"
        with self.assertRaises(ValidationError):
            InvoiceExtraction.model_validate(p)

    def test_validation_rejects_nonexistent_invoice_date(self) -> None:
        p = _base_invoice()
        p["invoice_date"] = "2026-04-31"
        res = validate_invoice(InvoiceExtraction.model_validate(p), page_count=1)
        self.assertIn("invalid_invoice_date", {e.code for e in res.blocking_errors})

    def test_validation_rejects_line_discount_exceeding_max_digits(self) -> None:
        p = _base_invoice()
        p["line_items"][0]["line_discount"] = "1234567890123.00"
        res = validate_invoice(InvoiceExtraction.model_validate(p), page_count=1)
        self.assertIn("invalid_line_discount", {e.code for e in res.blocking_errors})

    def test_validation_rejects_invalid_quantity_format(self) -> None:
        p = _base_invoice()
        p["line_items"][0]["quantity"] = "02"
        res = validate_invoice(InvoiceExtraction.model_validate(p), page_count=1)
        self.assertIn("invalid_line_quantity", {e.code for e in res.blocking_errors})

    def test_validation_accepts_null_optional_tax_shipping_and_discount(self) -> None:
        p = _base_invoice()
        p["line_items"] = [
            {
                "description": "Service",
                "quantity": "2",
                "unit_price": "50.00",
                "line_discount": None,
                "line_total": "100.00",
            }
        ]
        p["subtotal"] = "100.00"
        p["tax_total"] = None
        p["shipping_total"] = None
        p["total"] = "100.00"
        res = validate_invoice(InvoiceExtraction.model_validate(p), page_count=1)
        self.assertTrue(res.is_valid)

    def test_validation_catches_line_discount_treated_per_unit(self) -> None:
        # qty=3, unit=35, line_discount=15 -> line_total must be 90.00, NOT 60.00 (per-unit discount)
        p = _base_invoice()
        p["line_items"][1]["line_total"] = "60.00"
        p["subtotal"] = "210.00"
        p["total"] = "244.00"
        res = validate_invoice(InvoiceExtraction.model_validate(p), page_count=1)
        self.assertIn("line_total_mismatch", {e.code for e in res.blocking_errors})

    def test_validation_rejects_evidence_page_zero(self) -> None:
        p = _base_invoice()
        p["evidence"] = [{"field": "total", "page": 0, "quote": "Total USD 274.00"}]
        res = validate_invoice(InvoiceExtraction.model_validate(p), page_count=1)
        self.assertIn("evidence_page_out_of_bounds", {e.code for e in res.blocking_errors})

    def test_validation_treats_blank_tax_id_as_warning(self) -> None:
        p = _base_invoice()
        p["supplier_tax_id"] = "   "
        res = validate_invoice(InvoiceExtraction.model_validate(p), page_count=1)
        self.assertTrue(res.is_valid)
        self.assertIn("missing_supplier_tax_id", {w.code for w in res.warnings})

    def test_business_key_returns_none_when_required_parts_missing(self) -> None:
        p = _base_invoice()
        p["invoice_number"] = None
        self.assertIsNone(compute_business_key(InvoiceExtraction.model_validate(p)))

    def test_store_review_requires_non_empty_reason(self) -> None:
        store = self._make_store()
        doc, _ = store.register_upload(
            filename="a.pdf",
            sha256=hashlib.sha256(b"a").hexdigest(),
            file_bytes=b"a",
            mime_type="application/pdf",
            extension=".pdf",
            page_count=1,
        )
        token, rev, _ = store.claim_extraction(
            doc["id"], expected_revision=1, provider="fixture", model="m", prompt_version=PROMPT_VERSION
        )
        doc, _ = store.finalize_extraction(
            doc["id"],
            attempt_token=token,
            claim_revision=rev,
            result=ExtractionResult(
                ok=True,
                provider="fixture",
                model="m",
                prompt_version=PROMPT_VERSION,
                data=InvoiceExtraction.model_validate(_base_invoice()),
                raw_response="{}",
                attempts=1,
                latency_ms=1,
            ),
        )
        with self.assertRaises(StoreError) as ctx:
            store.save_review(
                doc["id"],
                expected_revision=doc["revision"],
                reason="   ",
                data=InvoiceExtraction.model_validate(_base_invoice()),
            )
        self.assertEqual(ctx.exception.code, "missing_reason")

    def test_store_approve_requires_confirmation_true(self) -> None:
        store = self._make_store()
        doc, _ = store.register_upload(
            filename="a.pdf",
            sha256=hashlib.sha256(b"a2").hexdigest(),
            file_bytes=b"a2",
            mime_type="application/pdf",
            extension=".pdf",
            page_count=1,
        )
        token, rev, _ = store.claim_extraction(
            doc["id"], expected_revision=1, provider="fixture", model="m", prompt_version=PROMPT_VERSION
        )
        doc, _ = store.finalize_extraction(
            doc["id"],
            attempt_token=token,
            claim_revision=rev,
            result=ExtractionResult(
                ok=True,
                provider="fixture",
                model="m",
                prompt_version=PROMPT_VERSION,
                data=InvoiceExtraction.model_validate(_base_invoice()),
                raw_response="{}",
                attempts=1,
                latency_ms=1,
            ),
        )
        with self.assertRaises(StoreError) as ctx:
            store.approve_document(doc["id"], expected_revision=doc["revision"], confirmed=False)
        self.assertEqual(ctx.exception.code, "confirmation_required")

    def test_store_reject_requires_non_empty_reason(self) -> None:
        store = self._make_store()
        doc, _ = store.register_upload(
            filename="a.pdf",
            sha256=hashlib.sha256(b"a3").hexdigest(),
            file_bytes=b"a3",
            mime_type="application/pdf",
            extension=".pdf",
            page_count=1,
        )
        with self.assertRaises(StoreError) as ctx:
            store.reject_document(doc["id"], expected_revision=1, reason="  ")
        self.assertEqual(ctx.exception.code, "missing_reason")

    def test_store_recover_rejected_when_not_processing(self) -> None:
        store = self._make_store()
        doc, _ = store.register_upload(
            filename="a.pdf",
            sha256=hashlib.sha256(b"a4").hexdigest(),
            file_bytes=b"a4",
            mime_type="application/pdf",
            extension=".pdf",
            page_count=1,
        )
        with self.assertRaises(StoreError) as ctx:
            store.recover_document(doc["id"], expected_revision=1)
        self.assertEqual(ctx.exception.code, "invalid_state_transition")

    def test_store_export_rejected_when_not_approved(self) -> None:
        store = self._make_store()
        doc, _ = store.register_upload(
            filename="a.pdf",
            sha256=hashlib.sha256(b"a5").hexdigest(),
            file_bytes=b"a5",
            mime_type="application/pdf",
            extension=".pdf",
            page_count=1,
        )
        with self.assertRaises(StoreError) as ctx:
            store.export_document(doc["id"], expected_revision=1)
        self.assertEqual(ctx.exception.code, "invalid_state_transition")

    def test_store_stale_revision_rejected_on_all_actions(self) -> None:
        store = self._make_store()
        doc, _ = store.register_upload(
            filename="a.pdf",
            sha256=hashlib.sha256(b"a6").hexdigest(),
            file_bytes=b"a6",
            mime_type="application/pdf",
            extension=".pdf",
            page_count=1,
        )
        with self.assertRaises(StoreError) as ctx_ext:
            store.claim_extraction(
                doc["id"], expected_revision=99, provider="fixture", model="m", prompt_version=PROMPT_VERSION
            )
        self.assertEqual(ctx_ext.exception.code, "revision_conflict")

        with self.assertRaises(StoreError) as ctx_rej:
            store.reject_document(doc["id"], expected_revision=99, reason="test")
        self.assertEqual(ctx_rej.exception.code, "revision_conflict")

        with self.assertRaises(StoreError) as ctx_rec:
            store.recover_document(doc["id"], expected_revision=99)
        self.assertEqual(ctx_rec.exception.code, "revision_conflict")

    def test_store_dynamic_duplicate_business_key_surfaces_in_get_document(self) -> None:
        store = self._make_store()
        for idx, raw in enumerate((b"file-x", b"file-y")):
            doc, _ = store.register_upload(
                filename=f"f{idx}.pdf",
                sha256=hashlib.sha256(raw).hexdigest(),
                file_bytes=raw,
                mime_type="application/pdf",
                extension=".pdf",
                page_count=1,
            )
            tok, rev, _ = store.claim_extraction(
                doc["id"], expected_revision=doc["revision"], provider="fixture", model="m", prompt_version=PROMPT_VERSION
            )
            doc, _ = store.finalize_extraction(
                doc["id"],
                attempt_token=tok,
                claim_revision=rev,
                result=ExtractionResult(
                    ok=True,
                    provider="fixture",
                    model="m",
                    prompt_version=PROMPT_VERSION,
                    data=InvoiceExtraction.model_validate(_base_invoice()),
                    raw_response="{}",
                    attempts=1,
                    latency_ms=1,
                ),
            )
            if idx == 0:
                store.approve_document(doc["id"], expected_revision=doc["revision"], confirmed=True)
            else:
                fetched = store.get_document(doc["id"])
                self.assertIn("duplicate_business_key", {i["code"] for i in fetched["issues"]})

    def test_api_demo_001_clean_flow_through_export(self) -> None:
        client = self._make_client()
        raw = (ROOT / "demo" / "demo-001.png").read_bytes()
        up = client.post("/api/documents", files={"file": ("demo-001.png", raw, "image/png")})
        self.assertEqual(up.status_code, 201)
        doc = up.json()["document"]

        ext = client.post(f"/api/documents/{doc['id']}/extract", json={"expected_revision": doc["revision"]})
        doc = ext.json()["document"]
        self.assertEqual(doc["status"], "needs_review")
        self.assertEqual(doc["blocking_error_count"], 0)
        self.assertEqual(doc["current_data"]["total"], "274.00")

        app = client.post(
            f"/api/documents/{doc['id']}/approve",
            json={"expected_revision": doc["revision"], "confirmed": True},
        )
        doc = app.json()["document"]
        self.assertEqual(doc["status"], "approved")

        exp = client.post(
            f"/api/documents/{doc['id']}/export",
            json={"expected_revision": doc["revision"]},
        )
        self.assertEqual(exp.status_code, 200)
        self.assertEqual(exp.json()["document"]["status"], "exported")

    def test_api_demo_011_wrong_supplier_passes_math_then_corrected_with_reason(self) -> None:
        client = self._make_client()
        raw = (ROOT / "demo" / "demo-011.pdf").read_bytes()
        up = client.post("/api/documents", files={"file": ("demo-011.pdf", raw, "application/pdf")})
        doc = up.json()["document"]

        ext = client.post(f"/api/documents/{doc['id']}/extract", json={"expected_revision": doc["revision"]})
        doc = ext.json()["document"]
        self.assertEqual(doc["blocking_error_count"], 0)
        self.assertEqual(doc["current_data"]["supplier_name"], "Northbridge Office Co.")

        fixed = copy.deepcopy(doc["current_data"])
        fixed["supplier_name"] = "Northbridge Supply Corp."
        rev = client.patch(
            f"/api/documents/{doc['id']}/review",
            json={
                "expected_revision": doc["revision"],
                "reason": "Corrected supplier name from source document header",
                "data": fixed,
            },
        )
        self.assertEqual(rev.status_code, 200)
        updated = rev.json()["document"]
        self.assertEqual(updated["original_data"]["supplier_name"], "Northbridge Office Co.")
        self.assertEqual(updated["current_data"]["supplier_name"], "Northbridge Supply Corp.")

    def test_api_recover_rejected_on_uploaded_state(self) -> None:
        client = self._make_client()
        raw = (ROOT / "demo" / "demo-001.png").read_bytes()
        up = client.post("/api/documents", files={"file": ("demo-001.png", raw, "image/png")})
        doc = up.json()["document"]
        res = client.post(
            f"/api/documents/{doc['id']}/recover",
            json={"expected_revision": doc["revision"]},
        )
        self.assertEqual(res.status_code, 409)
        self.assertEqual(res.json()["code"], "invalid_state_transition")

    def test_api_reject_flow_and_status_filter_via_http(self) -> None:
        client = self._make_client()
        raw = (ROOT / "demo" / "demo-001.png").read_bytes()
        up = client.post("/api/documents", files={"file": ("demo-001.png", raw, "image/png")})
        doc = up.json()["document"]

        rej = client.post(
            f"/api/documents/{doc['id']}/reject",
            json={"expected_revision": doc["revision"], "reason": "Sample invoice rejection test"},
        )
        self.assertEqual(rej.status_code, 200)
        self.assertEqual(rej.json()["document"]["status"], "rejected")

        filtered = client.get("/api/documents?status=rejected").json()["documents"]
        self.assertEqual(len(filtered), 1)
        self.assertEqual(filtered[0]["id"], doc["id"])

    def test_api_reports_endpoint_blocks_path_traversal_and_serves_valid_json(self) -> None:
        client = self._make_client()
        bad = client.get("/api/reports/..secret.json")
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(bad.json()["code"], "invalid_report_name")

        listing = client.get("/api/reports").json()["reports"]
        self.assertGreater(len(listing), 0)
        first_name = listing[0]["name"]
        ok = client.get(f"/api/reports/{first_name}")
        self.assertEqual(ok.status_code, 200)

    def test_api_extract_unknown_provider_returns_400(self) -> None:
        client = self._make_client()
        raw = (ROOT / "demo" / "demo-001.png").read_bytes()
        up = client.post("/api/documents", files={"file": ("demo-001.png", raw, "image/png")})
        doc = up.json()["document"]

        res = client.post(
            f"/api/documents/{doc['id']}/extract",
            json={"expected_revision": doc["revision"], "provider": "nonexistent"},
        )
        self.assertEqual(res.status_code, 400)
        self.assertEqual(res.json()["code"], "unknown_provider")

    def test_evaluator_penalizes_missing_and_extra_line_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            (troot / "gold").mkdir()
            gold = _base_invoice()
            (troot / "gold" / "g1.json").write_text(json.dumps(gold), encoding="utf-8")
            mpath = troot / "manifest.json"
            mpath.write_text(
                json.dumps(
                    {
                        "dataset_version": "u",
                        "documents": [
                            {"doc_id": "g1", "split": "test", "layout_id": "receipt", "gold_path": "gold/g1.json"}
                        ],
                    }
                ),
                encoding="utf-8",
            )
            pred = copy.deepcopy(gold)
            pred["line_items"].append(copy.deepcopy(gold["line_items"][0]))  # 3 rows instead of 2
            ppath = troot / "preds.json"
            ppath.write_text(
                json.dumps({"run_metadata": {"simulated": False}, "predictions": [{"doc_id": "g1", "prediction": pred}]}),
                encoding="utf-8",
            )
            report = evaluate_predictions(predictions_path=ppath, split="test", manifest_path=mpath, root_dir=troot)
            m = report["metrics"]
            self.assertEqual(m["line_cell_accuracy"]["correct_cells"], 10)
            self.assertEqual(m["line_cell_accuracy"]["total_cells"], 15)
            self.assertEqual(m["all_scored_fields_correct"]["count"], 0)

    def test_evaluator_leading_zeros_in_invoice_number_not_stripped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            troot = Path(tmp)
            (troot / "gold").mkdir()
            gold = _base_invoice()
            gold["invoice_number"] = "00421"
            (troot / "gold" / "g1.json").write_text(json.dumps(gold), encoding="utf-8")
            mpath = troot / "manifest.json"
            mpath.write_text(
                json.dumps(
                    {
                        "dataset_version": "u",
                        "documents": [
                            {"doc_id": "g1", "split": "test", "layout_id": "receipt", "gold_path": "gold/g1.json"}
                        ],
                    }
                ),
                encoding="utf-8",
            )
            pred = copy.deepcopy(gold)
            pred["invoice_number"] = "421"
            ppath = troot / "preds.json"
            ppath.write_text(
                json.dumps({"run_metadata": {"simulated": False}, "predictions": [{"doc_id": "g1", "prediction": pred}]}),
                encoding="utf-8",
            )
            report = evaluate_predictions(predictions_path=ppath, split="test", manifest_path=mpath, root_dir=troot)
            self.assertEqual(report["metrics"]["field_accuracy"]["invoice_number"]["correct"], 0)

    def test_batch_with_mocked_local_ai_provider_records_tokens_and_latency(self) -> None:
        from invoice_intake.inference_runtime import ModelPrediction

        class StubRunner:
            model_id = "local-stub-v1"
            architecture = "lilt_multihead"

            def predict(self, document):
                ext = InvoiceExtraction.model_validate(_base_invoice())
                return ModelPrediction(
                    model_id=self.model_id,
                    architecture=self.architecture,
                    extraction=ext,
                    field_confidences={"total": 0.98, "invoice_number": 0.95},
                    document_type_probs={"invoice": 0.99, "credit_note": 0.005, "other": 0.005},
                    page_tag_ids=[[0] * len(p.tokens) for p in document.pages],
                    page_token_confidences=[[0.99] * len(p.tokens) for p in document.pages],
                    inference_ms=12,
                    postprocess_ms=2,
                    model_sha256="a" * 64,
                    quantization="fp32",
                    row_grouping_mode="biaffine",
                )

        from invoice_intake.ingestion import WordToken

        class StubOcr:
            name = "stub-ocr"

            def recognize(self, image):
                _ = image
                return [WordToken(text="INVOICE", bbox=(10, 10, 100, 30), confidence=0.99, source="ocr")]

        local_provider = LocalAIProvider(runner=StubRunner(), ocr_engine=StubOcr())
        with tempfile.TemporaryDirectory() as tmp:
            out_path = Path(tmp) / "local-batch.json"
            report = run_batch(
                provider_name="local_ai",
                split="test",
                limit=2,
                output_path=out_path,
                provider=local_provider,
                root_dir=ROOT,
            )
            meta = report["run_metadata"]
            self.assertFalse(meta["simulated"])
            self.assertEqual(meta["processed_count"], 2)
            self.assertGreater(meta["usage_totals"]["total_word_tokens"], 0)
            self.assertEqual(meta["usage_totals"]["total_attempts"], 2)


if __name__ == "__main__":
    unittest.main()
