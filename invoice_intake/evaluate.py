"""Raw extraction evaluator against gold labels (never excluding failures or scoring edits)."""

from __future__ import annotations

import argparse
from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
import json
import math
from pathlib import Path
import sys
from typing import Any

from pydantic import ValidationError

from .schema import InvoiceExtraction
from .usage import cost_summary, summarize_usage
from .validation import (
    parse_strict_iso_date,
    parse_strict_money,
    parse_strict_quantity,
)

HEADER_FIELDS = (
    "document_type",
    "supplier_name",
    "supplier_tax_id",
    "invoice_number",
    "invoice_date",
    "due_date",
    "currency",
    "subtotal",
    "tax_total",
    "shipping_total",
    "total",
)

CRITICAL_HEADER_FIELDS = (
    "document_type",
    "supplier_name",
    "invoice_number",
    "invoice_date",
    "currency",
    "total",
)

LINE_CELL_FIELDS = (
    "description",
    "quantity",
    "unit_price",
    "line_discount",
    "line_total",
)

TEXT_FIELDS = {
    "document_type",
    "supplier_name",
    "supplier_tax_id",
    "invoice_number",
    "currency",
    "description",
}
DATE_FIELDS = {"invoice_date", "due_date"}
MONEY_FIELDS = {
    "subtotal",
    "tax_total",
    "shipping_total",
    "total",
    "unit_price",
    "line_discount",
    "line_total",
}
QUANTITY_FIELDS = {"quantity"}


def _normalize_text(value: str) -> str:
    return " ".join(value.strip().split()).lower()


def _compare_field(
    field_name: str,
    gold_val: Any,
    pred_container: dict[str, Any] | None,
) -> tuple[bool, bool, bool]:
    """Compare one field between gold and raw prediction dict.

    Returns (is_correct, is_null_opportunity, is_null_hallucination).
    Missing key != null.
    """
    is_null_opp = gold_val is None
    if pred_container is None or field_name not in pred_container:
        return False, is_null_opp, False

    pred_val = pred_container[field_name]
    if gold_val is None:
        if pred_val is None:
            return True, True, False
        return False, True, True

    if pred_val is None or not isinstance(pred_val, str) or not isinstance(gold_val, str):
        return False, False, False

    if field_name in TEXT_FIELDS:
        return _normalize_text(pred_val) == _normalize_text(gold_val), False, False
    if field_name in DATE_FIELDS:
        g_dt = parse_strict_iso_date(gold_val)
        p_dt = parse_strict_iso_date(pred_val)
        return (g_dt is not None and p_dt is not None and g_dt == p_dt), False, False
    if field_name in MONEY_FIELDS:
        g_dec = parse_strict_money(gold_val)
        p_dec = parse_strict_money(pred_val)
        return (g_dec is not None and p_dec is not None and g_dec == p_dec), False, False
    if field_name in QUANTITY_FIELDS:
        g_qty = parse_strict_quantity(gold_val)
        p_qty = parse_strict_quantity(pred_val)
        return (g_qty is not None and p_qty is not None and g_qty == p_qty), False, False

    return pred_val == gold_val, False, False


def _percentile(values: list[int], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil(pct * len(ordered)) - 1))
    return float(ordered[idx])


def evaluate_predictions(
    *,
    predictions_path: Path | str,
    split: str,
    simulated: bool = False,
    manifest_path: Path | str | None = None,
    output_path: Path | str | None = None,
    root_dir: Path | str | None = None,
    rates_usd_per_million: tuple[Decimal, Decimal, Decimal] | None = None,
    billed_usd: Decimal | None = None,
) -> dict[str, Any]:
    """Evaluate raw batch predictions against all gold records in the split."""
    root = Path(root_dir) if root_dir else Path(__file__).resolve().parent.parent
    pred_file = Path(predictions_path)
    if not pred_file.is_absolute():
        pred_file = root / pred_file
    resolved_manifest = Path(manifest_path) if manifest_path else root / "dataset" / "manifest.json"

    manifest = json.loads(resolved_manifest.read_text(encoding="utf-8"))
    split_docs = (
        list(manifest["documents"])
        if split == "all"
        else [d for d in manifest["documents"] if d["split"] == split]
    )
    if not split_docs:
        raise ValueError(f"No documents found in manifest for split '{split}'.")

    pred_payload = json.loads(pred_file.read_text(encoding="utf-8"))
    run_meta = pred_payload.get("run_metadata", {})
    if run_meta.get("dataset_version") and run_meta["dataset_version"] != manifest.get("dataset_version"):
        raise ValueError("Run dataset version differs from manifest.")
    if split != "all" and run_meta.get("split") not in (None, "all", split):
        raise ValueError("Split selection differs from run split.")
    pred_by_id = {}
    for prediction in pred_payload.get("predictions", []):
        doc_id = prediction["doc_id"]
        if doc_id in pred_by_id:
            raise ValueError(f"Duplicate prediction for {doc_id}.")
        pred_by_id[doc_id] = prediction

    is_simulated = bool(simulated or run_meta.get("simulated") or run_meta.get("provider") == "fixture")
    matched = [pred_by_id[d["doc_id"]] for d in split_docs if d["doc_id"] in pred_by_id]
    if billed_usd is not None and len(matched) != len(pred_by_id):
        raise ValueError("Reconciled billed cost must cover the exact documents of the run.")
    if is_simulated and (rates_usd_per_million or billed_usd is not None):
        raise ValueError("Simulated fixture runs do not have Gemini API costs.")
    usage = summarize_usage(matched)
    costs = None if is_simulated else cost_summary(usage, rates_usd_per_million, billed_usd)

    total_docs = len(split_docs)
    predicted_docs = 0
    missing_predictions = 0
    schema_pass_count = 0
    business_valid_count = 0
    critical_header_correct_count = 0
    all_scored_correct_count = 0

    field_correct: dict[str, int] = {f: 0 for f in HEADER_FIELDS}
    null_opportunities = 0
    null_hallucinations = 0
    line_cells_correct = 0
    line_cells_total = 0

    latencies: list[int] = []
    error_counts = Counter(p["error_code"] for p in matched if p.get("error_code"))
    undetected_errors: list[str] = []
    by_layout: dict[str, dict[str, int]] = {}
    per_document: list[dict[str, Any]] = []

    for doc in split_docs:
        doc_id = doc["doc_id"]
        layout_id = doc["layout_id"]
        layout_bucket = by_layout.setdefault(
            layout_id,
            {"total": 0, "schema_pass": 0, "critical_header_correct": 0, "all_scored_correct": 0},
        )
        layout_bucket["total"] += 1

        gold = json.loads((root / doc["gold_path"]).read_text(encoding="utf-8"))
        pred_entry = pred_by_id.get(doc_id)

        if pred_entry is None:
            missing_predictions += 1
            pred_obj = None
            schema_valid = False
            business_valid = False
        else:
            predicted_docs += 1
            if doc.get("sha256") and pred_entry.get("sha256") and doc["sha256"] != pred_entry["sha256"]:
                raise ValueError(f"SHA-256 mismatch against manifest for {doc_id}.")
            if isinstance(pred_entry.get("latency_ms"), int):
                latencies.append(pred_entry["latency_ms"])

            pred_obj = pred_entry.get("prediction")
            if isinstance(pred_obj, dict):
                try:
                    InvoiceExtraction.model_validate(pred_obj)
                    schema_valid = pred_entry.get("ok", True) is True
                except ValidationError:
                    schema_valid = False
            else:
                schema_valid = False
                pred_obj = None
            business_valid = bool(pred_entry.get("business_valid")) and schema_valid

        if schema_valid:
            schema_pass_count += 1
            layout_bucket["schema_pass"] += 1
        if business_valid:
            business_valid_count += 1

        doc_header_results: dict[str, bool] = {}
        for field in HEADER_FIELDS:
            ok, is_null_opp, is_halluc = _compare_field(field, gold[field], pred_obj)
            doc_header_results[field] = ok
            if ok:
                field_correct[field] += 1
            if is_null_opp:
                null_opportunities += 1
            if is_halluc:
                null_hallucinations += 1

        critical_ok = all(doc_header_results[f] for f in CRITICAL_HEADER_FIELDS)
        if critical_ok:
            critical_header_correct_count += 1
            layout_bucket["critical_header_correct"] += 1

        gold_lines = gold["line_items"]
        pred_lines = (
            pred_obj.get("line_items")
            if isinstance(pred_obj, dict) and isinstance(pred_obj.get("line_items"), list)
            else []
        )
        max_rows = max(len(gold_lines), len(pred_lines))
        doc_line_cells_total = max_rows * len(LINE_CELL_FIELDS)
        doc_line_cells_correct = 0
        incorrect_cells = []

        for idx in range(max_rows):
            has_gold = idx < len(gold_lines)
            has_pred = idx < len(pred_lines) and isinstance(pred_lines[idx], dict)
            if has_gold and has_pred:
                g_row = gold_lines[idx]
                p_row = pred_lines[idx]
                for cell in LINE_CELL_FIELDS:
                    ok, is_null_opp, is_halluc = _compare_field(cell, g_row[cell], p_row)
                    if ok:
                        doc_line_cells_correct += 1
                    else:
                        incorrect_cells.append(f"line_items[{idx}].{cell}")
                    if is_null_opp:
                        null_opportunities += 1
                    if is_halluc:
                        null_hallucinations += 1

        line_cells_correct += doc_line_cells_correct
        line_cells_total += doc_line_cells_total

        all_headers_ok = all(doc_header_results.values())
        all_lines_ok = (len(gold_lines) == len(pred_lines)) and (
            doc_line_cells_correct == doc_line_cells_total
        )
        all_scored_ok = all_headers_ok and all_lines_ok
        if all_scored_ok:
            all_scored_correct_count += 1
            layout_bucket["all_scored_correct"] += 1
        elif business_valid:
            undetected_errors.append(doc_id)

        per_document.append(
            {
                "doc_id": doc_id,
                "layout_id": layout_id,
                "missing_prediction": pred_entry is None,
                "error_code": pred_entry.get("error_code") if pred_entry else None,
                "previous_errors": pred_entry.get("previous_errors", []) if pred_entry else [],
                "attempts": pred_entry.get("attempts") if pred_entry else 0,
                "latency_ms": pred_entry.get("latency_ms") if pred_entry else None,
                "validation_errors": [
                    issue["code"] for issue in (pred_entry or {}).get("issues", [])
                    if issue.get("severity") == "error"
                ],
                "schema_valid": schema_valid,
                "business_valid": business_valid,
                "critical_header_all_correct": critical_ok,
                "all_scored_fields_correct": all_scored_ok,
                "incorrect_header_fields": [f for f, ok in doc_header_results.items() if not ok],
                "incorrect_line_cells": incorrect_cells,
                "missing_lines": max(len(gold_lines) - len(pred_lines), 0),
                "extra_lines": max(len(pred_lines) - len(gold_lines), 0),
                "line_cells_correct": doc_line_cells_correct,
                "line_cells_total": doc_line_cells_total,
            }
        )

    report = {
        "evaluated_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "predictions_file": pred_file.relative_to(root).as_posix() if pred_file.is_relative_to(root) else str(pred_file),
        "resume_from": run_meta.get("resume_from"),
        "resumed_count": run_meta.get("resumed_count", 0),
        "completed_at": run_meta.get("completed_at"),
        "is_partial": missing_predictions > 0,
        "split": split,
        "is_simulated": is_simulated,
        "provider": run_meta.get("provider"),
        "model": run_meta.get("model"),
        "models": run_meta.get("models"),
        "requested_model": run_meta.get("requested_model"),
        "git_commit": run_meta.get("git_commit"),
        "source_modified": run_meta.get("source_modified"),
        "prompt_sha256": run_meta.get("prompt_sha256"),
        "schema_sha256": run_meta.get("schema_sha256"),
        "prompt_version": run_meta.get("prompt_version"),
        "dataset_version": manifest.get("dataset_version"),
        "disclaimer": (
            "This evaluation uses simulated predictions (fixture) and does NOT reflect real AI model accuracy."
            if is_simulated
            else "Raw output evaluation. Denominator includes the entire split, including unattempted files and errors."
        ),
        "metrics": {
            "total_documents": total_docs,
            "predicted_documents": predicted_docs,
            "missing_predictions": missing_predictions,
            "schema_pass_count": schema_pass_count,
            "schema_pass_rate": round(schema_pass_count / total_docs, 4),
            "business_valid_count": business_valid_count,
            "business_valid_rate": round(business_valid_count / total_docs, 4),
            "critical_header_fields": list(CRITICAL_HEADER_FIELDS),
            "critical_header_all_correct": {
                "count": critical_header_correct_count,
                "total": total_docs,
                "rate": round(critical_header_correct_count / total_docs, 4),
            },
            "all_scored_fields_correct": {
                "count": all_scored_correct_count,
                "total": total_docs,
                "rate": round(all_scored_correct_count / total_docs, 4),
            },
            "field_accuracy": {
                f: {
                    "correct": field_correct[f],
                    "total": total_docs,
                    "accuracy": round(field_correct[f] / total_docs, 4),
                }
                for f in HEADER_FIELDS
            },
            "null_hallucination": {
                "opportunities": null_opportunities,
                "hallucinations": null_hallucinations,
                "rate": round(
                    (null_hallucinations / null_opportunities) if null_opportunities else 0.0, 4
                ),
            },
            "line_cell_accuracy": {
                "correct_cells": line_cells_correct,
                "total_cells": line_cells_total,
                "accuracy": round(
                    (line_cells_correct / line_cells_total) if line_cells_total else 0.0, 4
                ),
            },
            "latency_ms": {
                "p50": _percentile(latencies, 0.50),
                "p95": _percentile(latencies, 0.95),
            },
            "usage_totals": usage,
            "cost": costs,
            "extraction_errors": dict(error_counts),
            "business_valid_but_incorrect": undetected_errors,
        },
        "by_layout": by_layout,
        "per_document": per_document,
    }

    if output_path:
        out_file = Path(output_path)
        if not out_file.is_absolute():
            out_file = root / out_file
        if out_file.exists():
            raise FileExistsError(
                f"Report file '{out_file}' already exists. Choose a different filename to avoid overwriting evaluation history."
            )
        out_file.parent.mkdir(parents=True, exist_ok=True)
        with out_file.open("x", encoding="utf-8") as out:
            json.dump(report, out, indent=2, ensure_ascii=False)

    return report


def _usd_amount(value: str) -> Decimal:
    try:
        return Decimal(value)
    except InvalidOperation as exc:
        raise argparse.ArgumentTypeError("Invalid USD amount.") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score raw predictions against gold labels.")
    parser.add_argument("--predictions", type=str, required=True)
    parser.add_argument("--split", choices=["dev", "test", "all"], default="test")
    parser.add_argument("--simulated", action="store_true")
    parser.add_argument("--manifest", type=str, default=None)
    parser.add_argument("--output", type=str, default=None)
    parser.add_argument(
        "--rates-usd-per-million", nargs=3, type=_usd_amount,
        metavar=("INPUT", "OUTPUT", "CACHED_INPUT"),
        help="USD rates per million uncached input, output (including thinking), and cached input tokens.",
    )
    parser.add_argument("--billed-usd", type=_usd_amount, help="Total reconciled USD billed for the entire run.")
    args = parser.parse_args(argv)

    try:
        report = evaluate_predictions(
            predictions_path=args.predictions,
            split=args.split,
            simulated=args.simulated,
            manifest_path=args.manifest,
            output_path=args.output,
            rates_usd_per_million=tuple(args.rates_usd_per_million) if args.rates_usd_per_million else None,
            billed_usd=args.billed_usd,
        )
    except Exception as exc:
        print(f"Evaluation error: {exc}", file=sys.stderr)
        return 1

    m = report["metrics"]
    print(
        json.dumps(
            {
                "split": report["split"],
                "is_simulated": report["is_simulated"],
                "total_documents": m["total_documents"],
                "schema_pass": f"{m['schema_pass_count']}/{m['total_documents']}",
                "critical_header_all_correct": f"{m['critical_header_all_correct']['count']}/{m['critical_header_all_correct']['total']}",
                "all_scored_fields_correct": f"{m['all_scored_fields_correct']['count']}/{m['all_scored_fields_correct']['total']}",
                "null_hallucinations": f"{m['null_hallucination']['hallucinations']}/{m['null_hallucination']['opportunities']}",
                "line_cell_accuracy": m["line_cell_accuracy"]["accuracy"],
                "extraction_errors": m["extraction_errors"],
                "business_valid_but_incorrect": m["business_valid_but_incorrect"],
                "latency_ms": m["latency_ms"],
                "usage": m["usage_totals"],
                "cost": m["cost"],
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
