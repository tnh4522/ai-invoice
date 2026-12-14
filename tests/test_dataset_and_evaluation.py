"""Tests for the 60-document synthetic dataset, batch runner, and evaluator."""

from __future__ import annotations

from decimal import Decimal
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import Mock, patch

import httpx
from PIL import Image
import pymupdf

from invoice_intake.evaluate import evaluate_predictions
from invoice_intake.provider import GeminiProvider
from invoice_intake.run_batch import _gemini_config, run_batch
from invoice_intake.schema import InvoiceExtraction
from invoice_intake.validation import validate_invoice

ROOT = Path(__file__).resolve().parent.parent


class TestDatasetAndEvaluation(unittest.TestCase):
    def test_gemini_configuration_is_local_and_environment_takes_precedence(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, {}, clear=True):
            root = Path(tmp)
            with self.assertRaisesRegex(ValueError, "GEMINI_API_KEY, GEMINI_MODEL"):
                _gemini_config(root, None)
            (root / ".env").write_text('GEMINI_API_KEY="local"\nGEMINI_MODEL=example', encoding="utf-8-sig")
            self.assertEqual(_gemini_config(root, None), ("local", "example"))
            os.environ["GEMINI_API_KEY"] = "from-process"
            self.assertEqual(_gemini_config(root, "override"), ("from-process", "override"))

    def test_batch_checks_all_hashes_before_calling_provider(self) -> None:
        manifest = json.loads((ROOT / "dataset/manifest.json").read_text(encoding="utf-8"))
        manifest["documents"][1]["sha256"] = "0" * 64
        provider = Mock()
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "manifest.json"
            path.write_text(json.dumps(manifest), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                run_batch(
                    provider_name="gemini", split="dev", limit=2, manifest_path=path,
                    output_path=Path(tmp) / "predictions.json", provider=provider,
                )
            provider.extract.assert_not_called()

    def test_usage_includes_retries_cached_and_thinking_tokens(self) -> None:
        gold = json.loads((ROOT / "dataset/gold/dev-001.json").read_text(encoding="utf-8"))
        gold["supplier_name"] = "Different supplier"
        retry = {"promptTokenCount": 10, "candidatesTokenCount": 0}
        usage = {
            "promptTokenCount": 100, "cachedContentTokenCount": 20,
            "candidatesTokenCount": 30, "thoughtsTokenCount": 10, "totalTokenCount": 140,
        }
        responses = iter([
            httpx.Response(503, json={"usageMetadata": retry}),
            httpx.Response(200, json={
                "modelVersion": "test-version",
                "usageMetadata": usage,
                "candidates": [{"content": {"parts": [{"text": json.dumps(gold)}]}}],
            }),
        ])
        provider = GeminiProvider(
            api_key="not-a-real-key", model="test-model",
            transport=httpx.MockTransport(lambda request: next(responses)), sleep_fn=lambda delay: None,
        )
        rates = (Decimal("1"), Decimal("2"), Decimal("0.5"))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "predictions.json"
            batch = run_batch(
                provider_name="gemini", provider=provider, split="dev", limit=1, output_path=path,
            )
            self.assertNotIn("not-a-real-key", path.read_text(encoding="utf-8"))
            meta = batch["run_metadata"]
            self.assertEqual(len(meta["prompt_sha256"]), 64)
            self.assertEqual(len(meta["schema_sha256"]), 64)
            self.assertEqual(meta["model"], "test-version")
            report = evaluate_predictions(
                predictions_path=path, split="dev", rates_usd_per_million=rates, billed_usd=Decimal("0.01"),
            )
            metrics = report["metrics"]
            self.assertEqual(metrics["business_valid_but_incorrect"], ["dev-001"])
            self.assertEqual(metrics["usage_totals"]["retries"], 1)
            self.assertEqual(metrics["usage_totals"]["input_tokens"], 110)
            self.assertEqual(Decimal(metrics["cost"]["estimated"]["total"]), Decimal("0.00018"))
            self.assertEqual(Decimal(metrics["cost"]["billed"]["per_invoice"]), Decimal("0.01"))
            # Older reports cannot account for token usage on a failed first attempt.
            del batch["predictions"][0]["retry_usage"]
            path.write_text(json.dumps(batch), encoding="utf-8")
            report = evaluate_predictions(predictions_path=path, split="dev", rates_usd_per_million=rates)
            self.assertIsNone(report["metrics"]["cost"]["estimated"])
            self.assertEqual(report["metrics"]["usage_totals"]["attempts_without_full_usage"], 1)

    def test_daily_quota_resumes_without_resending_completed_documents(self) -> None:
        def response(number: int) -> httpx.Response:
            gold = (ROOT / f"dataset/gold/dev-{number:03d}.json").read_text(encoding="utf-8")
            return httpx.Response(200, json={
                "candidates": [{"content": {"parts": [{"text": gold}]}}],
                "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5},
            })

        quota = {"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier"}
        blocked = httpx.Response(429, json={"error": {"details": [{"violations": [quota]}]}})
        responses = iter([response(1), blocked, response(2), response(3)])
        provider = GeminiProvider(
            api_key="mock", model="mock-model", transport=httpx.MockTransport(lambda req: next(responses)),
            sleep_fn=lambda seconds: self.fail("Daily quota should stop immediately"),
        )
        with tempfile.TemporaryDirectory() as tmp:
            first = Path(tmp) / "first.json"
            second = Path(tmp) / "second.json"
            options = dict(provider_name="gemini", provider=provider, split="dev", limit=3)
            partial = run_batch(**options, output_path=first)
            self.assertEqual(partial["run_metadata"]["processed_count"], 2)
            self.assertEqual(partial["predictions"][-1]["error_code"], "http_429")
            with self.assertRaisesRegex(ValueError, "requested_model"):
                run_batch(**options, output_path=second, resume_from=first, model_override="other")
            resumed = run_batch(**options, output_path=second, resume_from=first)
            self.assertEqual(resumed["run_metadata"]["resumed_count"], 1)
            self.assertEqual(resumed["predictions"][0], partial["predictions"][0])
            self.assertEqual(resumed["predictions"][1]["previous_errors"], ["http_429"])
            self.assertEqual(resumed["predictions"][1]["attempts"], 2)
            self.assertEqual(resumed["run_metadata"]["usage_totals"]["total_attempts"], 4)
            report = evaluate_predictions(
                predictions_path=second, split="dev", rates_usd_per_million=(Decimal(0),) * 3,
            )
            self.assertTrue(report["is_partial"])
            metrics = report["metrics"]
            self.assertEqual(metrics["all_scored_fields_correct"]["count"], 3)
            self.assertEqual(metrics["all_scored_fields_correct"]["total"], 45)
            self.assertEqual(metrics["usage_totals"]["attempts_without_full_usage"], 1)
            self.assertEqual(metrics["cost"]["estimated"]["total"], "0")
            self.assertIsNone(metrics["cost"]["billed"])
            self.assertEqual(json.loads(first.read_text(encoding="utf-8")), partial)

    def test_evaluation_rejects_duplicate_or_mismatched_predictions(self) -> None:
        row = {"doc_id": "dev-001"}
        with tempfile.TemporaryDirectory() as tmp:
            file = Path(tmp) / "run.json"
            for payload, message in [
                ({"predictions": [row, row]}, "Trùng"),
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
