"""Unit tests for InvoiceStore transactions, revisions, concurrency, recover, and ERP drafts."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from invoice_intake.provider import ExtractionResult, PROMPT_VERSION
from invoice_intake.schema import InvoiceExtraction
from invoice_intake.store import InvoiceStore, StoreError


def make_extraction(**overrides: object) -> InvoiceExtraction:
    base = {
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
                "unit_price": "120.00",
                "line_discount": "0.00",
                "line_total": "240.00",
            }
        ],
        "evidence": [{"field": "total", "page": 1, "quote": "Total USD 274.00"}],
    }
    base.update(overrides)
    return InvoiceExtraction.model_validate(base)


class TestStoreAndWorkflow(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.store = InvoiceStore(root / "test.sqlite3", root / "uploads")

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def _upload_and_extract(
        self,
        raw: bytes = b"%PDF-1.4\n%sample",
        filename: str = "inv.pdf",
        data: InvoiceExtraction | None = None,
    ) -> dict:
        doc, dup = self.store.register_upload(
            filename=filename,
            sha256=hashlib.sha256(raw).hexdigest(),
            file_bytes=raw,
            mime_type="application/pdf",
            extension=".pdf",
            page_count=1,
        )
        self.assertFalse(dup)
        token, claim_rev, _meta = self.store.claim_extraction(
            doc["id"],
            expected_revision=doc["revision"],
            provider="fixture",
            model="fixture-sim-v1",
            prompt_version=PROMPT_VERSION,
        )
        final_doc, discarded = self.store.finalize_extraction(
            doc["id"],
            attempt_token=token,
            claim_revision=claim_rev,
            result=ExtractionResult(
                ok=True,
                provider="fixture",
                model="fixture-sim-v1",
                prompt_version=PROMPT_VERSION,
                data=data or make_extraction(),
                raw_response="{}",
                attempts=1,
                latency_ms=5,
            ),
        )
        self.assertFalse(discarded)
        return final_doc

    def test_duplicate_sha256_upload_returns_existing_document_unchanged(self) -> None:
        raw = b"%PDF-1.4-identical"
        sha = hashlib.sha256(raw).hexdigest()
        doc1, dup1 = self.store.register_upload(
            filename="first.pdf",
            sha256=sha,
            file_bytes=raw,
            mime_type="application/pdf",
            extension=".pdf",
            page_count=1,
        )
        self.assertFalse(dup1)
        doc2, dup2 = self.store.register_upload(
            filename="renamed-second.pdf",
            sha256=sha,
            file_bytes=raw,
            mime_type="application/pdf",
            extension=".pdf",
            page_count=1,
        )
        self.assertTrue(dup2)
        self.assertEqual(doc1["id"], doc2["id"])
        self.assertEqual(doc2["filename"], "first.pdf")
        self.assertEqual(doc2["revision"], 1)
        self.assertEqual(doc2["audit_log"][-1]["event"], "duplicate_upload_ignored")

    def test_review_preserves_original_data_and_records_audit_diff(self) -> None:
        bad_data = make_extraction(total="275.00")
        doc = self._upload_and_extract(data=bad_data)
        self.assertEqual(doc["status"], "needs_review")
        self.assertEqual(doc["blocking_error_count"], 1)

        with self.assertRaises(StoreError) as ctx_block:
            self.store.approve_document(doc["id"], expected_revision=doc["revision"], confirmed=True)
        self.assertEqual(ctx_block.exception.code, "validation_blocking_errors")

        fixed = make_extraction(total="274.00")
        updated = self.store.save_review(
            doc["id"],
            expected_revision=doc["revision"],
            reason="Đối chiếu total trên trang 1",
            data=fixed,
        )
        self.assertEqual(updated["original_data"]["total"], "275.00")
        self.assertEqual(updated["current_data"]["total"], "274.00")
        self.assertEqual(updated["blocking_error_count"], 0)
        last_audit = updated["audit_log"][-1]
        self.assertEqual(last_audit["event"], "review_saved")
        self.assertEqual(last_audit["reason"], "Đối chiếu total trên trang 1")
        self.assertEqual(last_audit["before"]["total"], "275.00")
        self.assertEqual(last_audit["after"]["total"], "274.00")

    def test_wrong_ai_evidence_page_can_be_corrected_before_approval(self) -> None:
        data = make_extraction()
        data.evidence[0].page = 2
        doc = self._upload_and_extract(data=data)
        self.assertEqual(doc["issues"][0]["code"], "evidence_page_out_of_bounds")
        with self.assertRaises(StoreError) as blocked:
            self.store.approve_document(doc["id"], expected_revision=doc["revision"], confirmed=True)
        self.assertEqual(blocked.exception.code, "validation_blocking_errors")

        fixed = self.store.save_review(
            doc["id"],
            expected_revision=doc["revision"],
            reason="Đối chiếu trang 1",
            data=make_extraction(),
        )
        self.assertEqual(fixed["blocking_error_count"], 0)
        self.assertEqual(fixed["original_data"]["evidence"][0]["page"], 2)
        self.assertEqual(fixed["current_data"]["evidence"][0]["page"], 1)
        with self.assertRaises(TypeError):
            self.store.approve_document(doc["id"], expected_revision=fixed["revision"])
        approved = self.store.approve_document(
            doc["id"], expected_revision=fixed["revision"], confirmed=True
        )
        self.assertEqual(approved["status"], "approved")

    def test_optimistic_concurrency_conflict_under_parallel_reviews(self) -> None:
        doc = self._upload_and_extract()
        stale_rev = doc["revision"]

        def do_save(idx: int) -> str:
            try:
                self.store.save_review(
                    doc["id"],
                    expected_revision=stale_rev,
                    reason=f"Edit {idx}",
                    data=make_extraction(supplier_tax_id=f"TAX-{idx}"),
                )
                return "ok"
            except StoreError as exc:
                return exc.code

        with ThreadPoolExecutor(max_workers=4) as pool:
            outcomes = list(pool.map(do_save, range(4)))

        self.assertEqual(outcomes.count("ok"), 1)
        self.assertEqual(outcomes.count("revision_conflict"), 3)

    def test_recover_discards_late_extraction_result(self) -> None:
        doc, _ = self.store.register_upload(
            filename="stuck.pdf",
            sha256=hashlib.sha256(b"stuck").hexdigest(),
            file_bytes=b"stuck",
            mime_type="application/pdf",
            extension=".pdf",
            page_count=1,
        )
        token, claim_rev, _ = self.store.claim_extraction(
            doc["id"],
            expected_revision=doc["revision"],
            provider="gemini",
            model="m",
            prompt_version=PROMPT_VERSION,
        )
        recovered = self.store.recover_document(
            doc["id"],
            expected_revision=claim_rev,
            reason="Worker timed out",
        )
        self.assertEqual(recovered["status"], "failed")

        after_late, discarded = self.store.finalize_extraction(
            doc["id"],
            attempt_token=token,
            claim_revision=claim_rev,
            result=ExtractionResult(
                ok=True,
                provider="gemini",
                model="m",
                prompt_version=PROMPT_VERSION,
                data=make_extraction(),
                raw_response="{}",
                attempts=1,
                latency_ms=100,
            ),
        )
        self.assertTrue(discarded)
        self.assertEqual(after_late["status"], "failed")
        self.assertEqual(after_late["revision"], recovered["revision"])
        self.assertEqual(after_late["extraction_runs"][0]["status"], "discarded")

    def test_layer2_business_key_reservation_blocks_second_approve(self) -> None:
        doc1 = self._upload_and_extract(raw=b"%PDF-1.4 file A", filename="a.pdf")
        approved1 = self.store.approve_document(doc1["id"], expected_revision=doc1["revision"], confirmed=True)
        self.assertEqual(approved1["status"], "approved")

        # Different bytes/SHA-256, different total, SAME business key
        doc2 = self._upload_and_extract(
            raw=b"%PDF-1.4 file B",
            filename="b.pdf",
            data=make_extraction(
                subtotal="100.00",
                tax_total="10.00",
                shipping_total="0.00",
                total="110.00",
                line_items=[
                    {
                        "description": "Item",
                        "quantity": "1",
                        "unit_price": "100.00",
                        "line_discount": "0.00",
                        "line_total": "100.00",
                    }
                ],
            ),
        )
        with self.assertRaises(StoreError) as ctx:
            self.store.approve_document(doc2["id"], expected_revision=doc2["revision"], confirmed=True)
        self.assertEqual(ctx.exception.code, "duplicate_business_key")
        self.assertEqual(ctx.exception.extra["conflicting_document_id"], doc1["id"])

    def test_export_idempotent_replay_even_with_pre_export_revision(self) -> None:
        doc = self._upload_and_extract()
        approved = self.store.approve_document(doc["id"], expected_revision=doc["revision"], confirmed=True)
        approved_rev = approved["revision"]

        exported_doc, draft1, replayed1 = self.store.export_document(
            doc["id"], expected_revision=approved_rev
        )
        self.assertFalse(replayed1)
        self.assertEqual(exported_doc["status"], "exported")

        # Replay using the pre-export revision (lost response scenario)
        replayed_doc, draft2, replayed2 = self.store.export_document(
            doc["id"], expected_revision=approved_rev
        )
        self.assertTrue(replayed2)
        self.assertEqual(draft1["id"], draft2["id"])
        self.assertEqual(replayed_doc["revision"], exported_doc["revision"])
        self.assertEqual(len(self.store.list_erp_drafts()), 1)

    def test_export_rolls_back_completely_if_audit_insert_fails(self) -> None:
        doc = self._upload_and_extract()
        approved = self.store.approve_document(doc["id"], expected_revision=doc["revision"], confirmed=True)

        original_insert = self.store._insert_audit_log

        def failing_audit(conn, **kwargs):
            if kwargs.get("event") == "erp_draft_exported":
                raise RuntimeError("Simulated audit disk failure")
            return original_insert(conn, **kwargs)

        self.store._insert_audit_log = failing_audit  # type: ignore[method-assign]
        with self.assertRaises(RuntimeError):
            self.store.export_document(doc["id"], expected_revision=approved["revision"])

        self.store._insert_audit_log = original_insert  # type: ignore[method-assign]
        after = self.store.get_document(doc["id"])
        self.assertEqual(after["status"], "approved")
        self.assertIsNone(after["erp_draft"])
        self.assertEqual(len(self.store.list_erp_drafts()), 0)

    def test_reject_allowed_and_disallowed_states(self) -> None:
        doc, _ = self.store.register_upload(
            filename="reject.pdf",
            sha256=hashlib.sha256(b"rej").hexdigest(),
            file_bytes=b"rej",
            mime_type="application/pdf",
            extension=".pdf",
            page_count=1,
        )
        rejected = self.store.reject_document(
            doc["id"], expected_revision=doc["revision"], reason="Không phải hóa đơn mua hàng"
        )
        self.assertEqual(rejected["status"], "rejected")

        # Cannot extract after rejected
        with self.assertRaises(StoreError) as ctx:
            self.store.claim_extraction(
                doc["id"],
                expected_revision=rejected["revision"],
                provider="fixture",
                model="m",
                prompt_version=PROMPT_VERSION,
            )
        self.assertEqual(ctx.exception.code, "invalid_state_transition")

        # Cannot reject after approved
        doc2 = self._upload_and_extract(raw=b"%PDF-approved", filename="ok.pdf")
        app2 = self.store.approve_document(doc2["id"], expected_revision=doc2["revision"], confirmed=True)
        with self.assertRaises(StoreError) as ctx2:
            self.store.reject_document(
                doc2["id"], expected_revision=app2["revision"], reason="Late reject"
            )
        self.assertEqual(ctx2.exception.code, "invalid_state_transition")


if __name__ == "__main__":
    unittest.main()
