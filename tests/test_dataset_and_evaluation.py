"""Tests for the 60-document synthetic dataset, batch runner, and evaluator."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock

from PIL import Image
import pymupdf

from invoice_intake.evaluate import compare_reports, evaluate_predictions
from invoice_intake.run_batch import _run_versions, run_batch
from invoice_intake.schema import InvoiceExtraction
from invoice_intake.validation import validate_invoice

ROOT = Path(__file__).resolve().parent.parent


class TestDatasetAndEvaluation(unittest.TestCase):
    def test_run_versions_hashes_contract_schema(self) -> None:
        versions = _run_versions()
        self.assertEqual(len(versions["schema_sha256"]), 64)
        self.assertIn("pipeline_version", versions)

    def test_batch_checks_all_hashes_before_calling_provider(self) -> None:
        manifest = json.loads((ROOT / "dataset/manifest.json").read_text(encoding="utf-8"))
        manifest["documents"][1]["sha256"] = "0" * 64
        provider = Mock()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "manifest.json"
            path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                run_batch(
                    provider_name="local_ai", split="dev", limit=2, manifest_path=path,
                    output_path=Path(tmp) / "predictions.json", provider=provider,
                )
            provider.extract.assert_not_called()

    def test_archived_gemini_report_and_hungarian_alignment_and_calibration(self) -> None:
        archived = json.loads(
            (ROOT / "reports/archived/gemini-dev-v1-part4-evaluation.json").read_text(encoding="utf-8")
        )
        fixture_dev = json.loads((ROOT / "reports/fixture-dev-evaluation.json").read_text(encoding="utf-8"))
        diff = compare_reports(archived, fixture_dev)
        self.assertEqual(diff["a"]["provider"], "gemini")
        self.assertIn("all_scored_rate", diff["metrics"])

        # Verify order-invariant Hungarian matching & calibration ECE when 1 line item is dropped.
        gold = json.loads((ROOT / "dataset/gold/test-001.json").read_text(encoding="utf-8"))
        pred = json.loads(json.dumps(gold))
        if len(pred["line_items"]) >= 2:
            pred["line_items"] = pred["line_items"][1:]  # drop row 0, shift row 1
        pred["subtotal"] = pred["total"]  # inject label confusion (subtotal predicted as total)
        with tempfile.TemporaryDirectory() as tmp:
            ppath = Path(tmp) / "preds.json"
            ppath.write_text(
                json.dumps(
                    {
                        "run_metadata": {
                            "provider": "local_ai",
                            "model": "unit-test-model",
                            "ocr_mode": "auto",
                            "simulated": False,
                            "dataset_version": "synthetic-v1.0",
                            "split": "test",
                        },
                        "predictions": [
                            {
                                "doc_id": "test-001",
                                "ok": True,
                                "business_valid": False,
                                "attempts": 1,
                                "latency_ms": 50,
                                "usage_metadata": {
                                    "engine": "onnxruntime",
                                    "total_word_tokens": 80,
                                    "page_sources": ["ocr"],
                                    "stage_latency_ms": {"ingestion": 20, "inference": 25, "postprocess": 5},
                                    "field_confidences": {"total": 0.99, "subtotal": 0.95},
                                },
                                "prediction": pred,
                            }
                        ],
                    }
                ),
                encoding="utf-8",
            )
            report = evaluate_predictions(predictions_path=ppath, split="test", root_dir=ROOT)
            m = report["metrics"]
            self.assertEqual(m["line_item_alignment"]["exact_row_match"]["tp"], len(pred["line_items"]))
            self.assertEqual(m["confusion_matrix"]["subtotal"]["total"], 1)
            self.assertGreaterEqual(m["error_taxonomy"].get("label_confusion", 0), 1)
            self.assertIsNotNone(m["calibration"])
            self.assertEqual(m["cost"]["mode"], "offline_local")
            self.assertEqual(report["by_input_source"]["ocr"]["schema_pass"], 1)

    def test_evaluation_rejects_duplicate_or_mismatched_predictions(self) -> None:
        row = {"doc_id": "dev-001"}
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "run.json"
            for payload, message in [
                ({"predictions": [row, row]}, "Duplicate"),
                ({"predictions": [{**row, "sha256": "0" * 64}]}, "SHA-256"),
                ({"run_metadata": {"split": "test"}}, "Split"),
                ({"run_metadata": {"dataset_version": "other"}}, "dataset"),
            ]:
                file.write_text(json.dumps(payload), encoding="utf-8")
                with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                    evaluate_predictions(predictions_path=file, split="dev")

    def test_manifest_counts_layout_and_supplier_split(self) -> None:
        manifest = json.loads((ROOT / "dataset" / "manifest.json").read_text(encoding="utf-8"))
        docs = manifest["documents"]
        self.assertEqual(len(docs), 60)
        self.assertEqual(manifest["counts"]["pdf"], 52)
        self.assertEqual(manifest["counts"]["png"], 8)
        self.assertEqual(manifest["counts"]["dev"], 45)
        self.assertEqual(manifest["counts"]["test"], 15)

        dev_suppliers = {d["supplier_name"] for d in docs if d["split"] == "dev"}
        test_suppliers = {d["supplier_name"] for d in docs if d["split"] == "test"}
        self.assertEqual(dev_suppliers & test_suppliers, set())

        dev_layouts = {d["layout_id"] for d in docs if d["split"] == "dev"}
        test_layouts = {d["layout_id"] for d in docs if d["split"] == "test"}
        self.assertEqual(dev_layouts, {"classic", "banded", "compact"})
        self.assertEqual(test_layouts, {"receipt"})

    def test_all_60_files_readable_and_all_gold_records_valid(self) -> None:
        manifest = json.loads((ROOT / "dataset" / "manifest.json").read_text(encoding="utf-8"))
        for entry in manifest["documents"]:
            fpath = ROOT / entry["file_path"]
            self.assertTrue(fpath.exists(), entry["file_path"])
            if entry["mime_type"] == "application/pdf":
                doc = pymupdf.open(str(fpath))
                self.assertEqual(doc.page_count, 1)
                doc.close()
            else:
                with Image.open(fpath) as img:
                    img.verify()

            gold = json.loads((ROOT / entry["gold_path"]).read_text(encoding="utf-8"))
            parsed = InvoiceExtraction.model_validate(gold)
            val = validate_invoice(parsed, page_count=1)
            self.assertTrue(val.is_valid, f"{entry['doc_id']}: {val.issues_as_dicts()}")

    def test_fixture_batch_and_evaluation_on_test_split(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pred_path = Path(tmp) / "test-preds.json"
            eval_path = Path(tmp) / "test-eval.json"

            batch = run_batch(
                provider_name="fixture",
                split="test",
                output_path=pred_path,
                root_dir=ROOT,
            )
            self.assertEqual(batch["run_metadata"]["processed_count"], 15)

            # Must refuse to overwrite existing batch output
            with self.assertRaises(FileExistsError):
                run_batch(
                    provider_name="fixture",
                    split="test",
                    output_path=pred_path,
                    root_dir=ROOT,
                )

            report = evaluate_predictions(
                predictions_path=pred_path,
                split="test",
                simulated=True,
                output_path=eval_path,
                root_dir=ROOT,
            )
            m = report["metrics"]
            self.assertTrue(report["is_simulated"])
            self.assertEqual(m["total_documents"], 15)
            self.assertEqual(m["critical_header_all_correct"]["count"], 10)
            self.assertEqual(m["all_scored_fields_correct"]["count"], 7)
            self.assertGreater(m["null_hallucination"]["hallucinations"], 0)

    def test_limit_run_keeps_full_split_denominator(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            pred_path = Path(tmp) / "limit1.json"
            run_batch(
                provider_name="fixture",
                split="test",
                limit=1,
                output_path=pred_path,
                root_dir=ROOT,
            )
            report = evaluate_predictions(
                predictions_path=pred_path,
                split="test",
                simulated=True,
                root_dir=ROOT,
            )
            m = report["metrics"]
            self.assertEqual(m["total_documents"], 15)
            self.assertEqual(m["predicted_documents"], 1)
            self.assertEqual(m["missing_predictions"], 14)
            self.assertEqual(m["schema_pass_count"], 1)

    def test_scorer_normalization_and_missing_key_vs_null(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            tmp_root = Path(tmp)
            (tmp_root / "gold").mkdir()
            gold = {
                "document_type": "invoice",
                "supplier_name": "Kestrel Office Systems",
                "supplier_tax_id": None,
                "invoice_number": "RC-00101",
                "invoice_date": "2026-10-01",
                "due_date": None,
                "currency": "USD",
                "subtotal": "100.00",
                "tax_total": None,
                "shipping_total": "0.00",
                "total": "100.00",
                "line_items": [
                    {
                        "description": "Paper   Box",
                        "quantity": "2",
                        "unit_price": "50.00",
                        "line_discount": None,
                        "line_total": "100.00",
                    }
                ],
                "evidence": [],
            }
            (tmp_root / "gold" / "t1.json").write_text(json.dumps(gold), encoding="utf-8")
            manifest = {
                "dataset_version": "unit",
                "documents": [
                    {
                        "doc_id": "t1",
                        "split": "test",
                        "layout_id": "receipt",
                        "gold_path": "gold/t1.json",
                    }
                ],
            }
            mpath = tmp_root / "manifest.json"
            mpath.write_text(json.dumps(manifest), encoding="utf-8")

            # Case 1: Missing key 'supplier_tax_id' (NOT null), normalized text/decimal, bad date
            pred = {
                "document_type": "invoice",
                "supplier_name": "  kestrel  office   systems ",
                # supplier_tax_id intentionally missing
                "invoice_number": "rc-00101",
                "invoice_date": "2026/10/01",  # invalid non-ISO date -> fail
                "due_date": "2026-10-30",  # null hallucination!
                "currency": "usd",
                "subtotal": "100",
                "tax_total": None,
                "shipping_total": "0",
                "total": "100.00",
                "line_items": [
                    {
                        "description": "paper box",
                        "quantity": "2.00",
                        "unit_price": "50",
                        "line_discount": None,
                        "line_total": "100.00",
                    }
                ],
                "evidence": [],
            }
            ppath = tmp_root / "preds.json"
            ppath.write_text(
                json.dumps(
                    {
                        "run_metadata": {"simulated": False},
                        "predictions": [{"doc_id": "t1", "prediction": pred}],
                    }
                ),
                encoding="utf-8",
            )
            report = evaluate_predictions(
                predictions_path=ppath,
                split="test",
                manifest_path=mpath,
                root_dir=tmp_root,
            )
            m = report["metrics"]
            self.assertEqual(m["schema_pass_count"], 0)
            self.assertEqual(m["field_accuracy"]["supplier_name"]["correct"], 1)
            self.assertEqual(m["field_accuracy"]["supplier_tax_id"]["correct"], 0)
            self.assertEqual(m["field_accuracy"]["invoice_date"]["correct"], 0)
            self.assertEqual(m["field_accuracy"]["subtotal"]["correct"], 1)
            self.assertEqual(m["null_hallucination"]["hallucinations"], 1)
            self.assertEqual(m["line_cell_accuracy"]["accuracy"], 1.0)


if __name__ == "__main__":
    unittest.main()
