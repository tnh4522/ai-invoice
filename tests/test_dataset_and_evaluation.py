"""Tests for the 60-document synthetic dataset, batch runner, and evaluator."""

from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image
import pymupdf

from invoice_intake.evaluate import evaluate_predictions
from invoice_intake.run_batch import run_batch
from invoice_intake.schema import InvoiceExtraction
from invoice_intake.validation import validate_invoice

ROOT = Path(__file__).resolve().parent.parent


class TestDatasetAndEvaluation(unittest.TestCase):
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
