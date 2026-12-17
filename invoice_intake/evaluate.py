"""Raw extraction evaluator against gold labels with ML/KIE metrics, calibration, and slicing.

Never excludes failed or missing extractions from the split denominator, and never scores
human-edited review outputs.
"""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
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


def _levenshtein(a: str, b: str, max_dist: int = 3) -> int:
    if a == b:
        return 0
    if abs(len(a) - len(b)) > max_dist:
        return max_dist + 1
    if len(a) > len(b):
        a, b = b, a
    prev = list(range(len(a) + 1))
    for j, cb in enumerate(b, start=1):
        curr = [j]
        row_min = j
        for i, ca in enumerate(a, start=1):
            cost = 0 if ca == cb else 1
            val = min(prev[i] + 1, curr[i - 1] + 1, prev[i - 1] + cost)
            curr.append(val)
            if val < row_min:
                row_min = val
        if row_min > max_dist:
            return max_dist + 1
        prev = curr
    return prev[-1]


def _values_equal(field_name: str, gold_val: str, pred_val: str) -> bool:
    if field_name in TEXT_FIELDS:
        return _normalize_text(pred_val) == _normalize_text(gold_val)
    if field_name in DATE_FIELDS:
        g_dt = parse_strict_iso_date(gold_val)
        p_dt = parse_strict_iso_date(pred_val)
        return g_dt is not None and p_dt is not None and g_dt == p_dt
    if field_name in MONEY_FIELDS:
        g_dec = parse_strict_money(gold_val)
        p_dec = parse_strict_money(pred_val)
        return g_dec is not None and p_dec is not None and g_dec == p_dec
    if field_name in QUANTITY_FIELDS:
        g_qty = parse_strict_quantity(gold_val)
        p_qty = parse_strict_quantity(pred_val)
        return g_qty is not None and p_qty is not None and g_qty == p_qty
    return pred_val == gold_val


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

    return _values_equal(field_name, gold_val, pred_val), False, False


def _hungarian_max_weight(weights: list[list[float]]) -> list[tuple[int, int]]:
    """Exact pure-Python Hungarian algorithm returning maximum-weight row->col pairs."""
    if not weights or not weights[0]:
        return []
    n_rows = len(weights)
    n_cols = len(weights[0])
    transposed = n_rows > n_cols
    mat = [list(col) for col in zip(*weights)] if transposed else weights
    r_cnt, c_cnt = len(mat), len(mat[0])
    max_w = max(max(row) for row in mat)
    cost = [[max_w - mat[i][j] for j in range(c_cnt)] for i in range(r_cnt)]

    u = [0.0] * (r_cnt + 1)
    v = [0.0] * (c_cnt + 1)
    p = [0] * (c_cnt + 1)
    way = [0] * (c_cnt + 1)

    for i in range(1, r_cnt + 1):
        p[0] = i
        j0 = 0
        minv = [math.inf] * (c_cnt + 1)
        used = [False] * (c_cnt + 1)
        while True:
            used[j0] = True
            i0 = p[j0]
            delta = math.inf
            j1 = 0
            for j in range(1, c_cnt + 1):
                if not used[j]:
                    cur = cost[i0 - 1][j - 1] - u[i0] - v[j]
                    if cur < minv[j]:
                        minv[j] = cur
                        way[j] = j0
                    if minv[j] < delta:
                        delta = minv[j]
                        j1 = j
            for j in range(c_cnt + 1):
                if used[j]:
                    u[p[j]] += delta
                    v[j] -= delta
                else:
                    minv[j] -= delta
            j0 = j1
            if p[j0] == 0:
                break
        while True:
            j1 = way[j0]
            p[j0] = p[j1]
            j0 = j1
            if j0 == 0:
                break

    pairs: list[tuple[int, int]] = []
    for j in range(1, c_cnt + 1):
        if p[j] > 0:
            r_idx, c_idx = p[j] - 1, j - 1
            if transposed:
                pairs.append((c_idx, r_idx))
            else:
                pairs.append((r_idx, c_idx))
    return pairs


def _match_line_items_order_invariant(
    gold_lines: list[dict[str, Any]],
    pred_lines: list[Any],
) -> tuple[int, int, int, int, int]:
    """Compute order-invariant line-item alignment stats via Hungarian matching.

    Returns (exact_row_matches, aligned_cells_correct, cell_tp, cell_fp, cell_fn).
    """
    valid_preds = [row for row in pred_lines if isinstance(row, dict)]
    if not gold_lines or not valid_preds:
        cell_fn = sum(1 for g in gold_lines for c in LINE_CELL_FIELDS if g.get(c) is not None)
        cell_fp = sum(1 for p in valid_preds for c in LINE_CELL_FIELDS if p.get(c) is not None)
        return 0, 0, 0, cell_fp, cell_fn

    weights: list[list[float]] = []
    for g_row in gold_lines:
        row_w: list[float] = []
        for p_row in valid_preds:
            matches = 0.0
            for cell in LINE_CELL_FIELDS:
                ok, _, _ = _compare_field(cell, g_row.get(cell), p_row)
                if ok:
                    matches += 1.0 if g_row.get(cell) is not None else 0.25
            row_w.append(matches)
        weights.append(row_w)

    pairs = _hungarian_max_weight(weights)
    matched_g = {gi for gi, _ in pairs}
    matched_p = {pi for _, pi in pairs}

    exact_rows = 0
    aligned_cells_correct = 0
    tp = fp = fn = 0
    for gi, pi in pairs:
        g_row, p_row = gold_lines[gi], valid_preds[pi]
        row_all_ok = True
        for cell in LINE_CELL_FIELDS:
            gv = g_row.get(cell)
            pv = p_row.get(cell)
            ok, _, _ = _compare_field(cell, gv, p_row)
            if ok:
                aligned_cells_correct += 1
                if gv is not None:
                    tp += 1
            else:
                row_all_ok = False
                if gv is None and pv is not None:
                    fp += 1
                elif gv is not None and pv is None:
                    fn += 1
                elif gv is not None and pv is not None:
                    fp += 1
                    fn += 1
        if row_all_ok:
            exact_rows += 1

    for gi, g_row in enumerate(gold_lines):
        if gi not in matched_g:
            for cell in LINE_CELL_FIELDS:
                if g_row.get(cell) is not None:
                    fn += 1
    for pi, p_row in enumerate(valid_preds):
        if pi not in matched_p:
            for cell in LINE_CELL_FIELDS:
                if p_row.get(cell) is not None:
                    fp += 1

    return exact_rows, aligned_cells_correct, tp, fp, fn


def _prf(tp: int, fp: int, fn: int) -> dict[str, Any]:
    prec = tp / (tp + fp) if (tp + fp) > 0 else 0.0
    rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(prec, 4),
        "recall": round(rec, 4),
        "f1": round(f1, 4),
    }


def _percentile(values: list[int], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil(pct * len(ordered)) - 1))
    return float(ordered[idx])


def _extract_field_confidences(pred_entry: dict[str, Any] | None) -> dict[str, float]:
    if not pred_entry:
        return {}
    meta = pred_entry.get("usage_metadata")
    if isinstance(meta, dict) and isinstance(meta.get("field_confidences"), dict):
        return {
            str(k): float(v)
            for k, v in meta["field_confidences"].items()
            if isinstance(v, (int, float)) and not isinstance(v, bool)
        }
    pred_obj = pred_entry.get("prediction")
    out: dict[str, float] = {}
    if isinstance(pred_obj, dict) and isinstance(pred_obj.get("evidence"), list):
        for ev in pred_obj["evidence"]:
            if (
                isinstance(ev, dict)
                and isinstance(ev.get("field"), str)
                and isinstance(ev.get("confidence"), (int, float))
                and not isinstance(ev.get("confidence"), bool)
            ):
                out[ev["field"]] = float(ev["confidence"])
    return out


def _compute_calibration(
    field_samples: list[tuple[float, int]],
    doc_samples: list[tuple[float, int]],
    num_bins: int = 10,
) -> dict[str, Any] | None:
    if not field_samples:
        return None
    n = len(field_samples)
    bins: list[list[tuple[float, int]]] = [[] for _ in range(num_bins)]
    brier = 0.0
    for conf, correct in field_samples:
        c = max(0.0, min(1.0, float(conf)))
        brier += (c - correct) ** 2
        idx = min(num_bins - 1, int(c * num_bins))
        bins[idx].append((c, correct))

    ece = 0.0
    reliability: list[dict[str, Any]] = []
    for b_idx, bucket in enumerate(bins):
        lo = round(b_idx / num_bins, 2)
        hi = round((b_idx + 1) / num_bins, 2)
        if not bucket:
            reliability.append({"bin": [lo, hi], "count": 0, "avg_confidence": None, "accuracy": None})
            continue
        avg_c = sum(c for c, _ in bucket) / len(bucket)
        avg_a = sum(y for _, y in bucket) / len(bucket)
        ece += (len(bucket) / n) * abs(avg_a - avg_c)
        reliability.append(
            {
                "bin": [lo, hi],
                "count": len(bucket),
                "avg_confidence": round(avg_c, 4),
                "accuracy": round(avg_a, 4),
            }
        )

    thresholds = [0.50, 0.60, 0.70, 0.75, 0.80, 0.85, 0.90, 0.95, 0.98, 0.99]
    curve: list[dict[str, Any]] = []
    total_docs = len(doc_samples)
    for tau in thresholds:
        accepted = [y for c, y in doc_samples if c >= tau]
        cov = (len(accepted) / total_docs) if total_docs else 0.0
        acc = (sum(accepted) / len(accepted)) if accepted else None
        curve.append(
            {
                "threshold": tau,
                "accepted_documents": len(accepted),
                "total_documents": total_docs,
                "coverage": round(cov, 4),
                "accuracy": round(acc, 4) if acc is not None else None,
            }
        )

    return {
        "scored_field_samples": n,
        "ece": round(ece, 4),
        "brier_score": round(brier / n, 4),
        "reliability_bins": reliability,
        "accuracy_vs_coverage": curve,
    }


def _classify_header_error(
    field: str,
    gold_val: Any,
    pred_obj: dict[str, Any] | None,
    gold_doc: dict[str, Any],
    confusion: dict[str, dict[str, int]],
) -> str:
    pred_val = pred_obj.get(field) if isinstance(pred_obj, dict) else None
    if gold_val is None and pred_val is not None:
        confusion.setdefault("NULL", Counter())[field] += 1
        return "hallucinated_null"
    if pred_val is None:
        confusion.setdefault(field, Counter())["NULL"] += 1
        return "missing_entity"
    if not isinstance(pred_val, str) or not isinstance(gold_val, str):
        confusion.setdefault(field, Counter())["TYPE_ERR"] += 1
        return "schema_or_type_error"

    # Check if predicted string actually equals another header field's gold value (label confusion).
    p_norm = _normalize_text(pred_val)
    for other_field in HEADER_FIELDS:
        if other_field == field:
            continue
        other_gold = gold_doc.get(other_field)
        if isinstance(other_gold, str) and (
            _normalize_text(other_gold) == p_norm or _values_equal(other_field, other_gold, pred_val)
        ):
            confusion.setdefault(field, Counter())[other_field] += 1
            return "label_confusion"

    # Check normalization issue (e.g., valid digits/date embedded with symbols/slashes).
    if field in MONEY_FIELDS and parse_strict_money(pred_val) is None:
        confusion.setdefault(field, Counter())["NORM_ERR"] += 1
        return "normalization_error"
    if field in DATE_FIELDS and parse_strict_iso_date(pred_val) is None:
        confusion.setdefault(field, Counter())["NORM_ERR"] += 1
        return "normalization_error"

    # Near-match edit distance suggests OCR character typo.
    g_norm = _normalize_text(gold_val)
    if len(g_norm) >= 4 and _levenshtein(g_norm, p_norm, max_dist=2) <= 2:
        confusion.setdefault(field, Counter())["OCR_TYPO"] += 1
        return "ocr_near_match"

    confusion.setdefault(field, Counter())["OTHER"] += 1
    return "wrong_value"


def _resolve_input_source(pred_entry: dict[str, Any] | None, doc: dict[str, Any]) -> str:
    meta = pred_entry.get("usage_metadata") if pred_entry else None
    if isinstance(meta, dict) and isinstance(meta.get("page_sources"), list) and meta["page_sources"]:
        unique = set(meta["page_sources"])
        if unique == {"pdf_text"}:
            return "pdf_text"
        if unique == {"ocr"}:
            return "ocr"
        return "mixed"
    return "image" if str(doc.get("mime_type", "")).startswith("image/") else "pdf"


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
    if not resolved_manifest.is_absolute():
        resolved_manifest = root / resolved_manifest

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

    pred_by_id: dict[str, dict[str, Any]] = {}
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
        raise ValueError("Simulated fixture runs do not have API costs.")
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
    field_tp: Counter[str] = Counter()
    field_fp: Counter[str] = Counter()
    field_fn: Counter[str] = Counter()
    line_cell_tp: Counter[str] = Counter()
    line_cell_fp: Counter[str] = Counter()
    line_cell_fn: Counter[str] = Counter()

    null_opportunities = 0
    null_hallucinations = 0
    line_cells_correct = 0
    line_cells_total = 0

    hungarian_exact_rows = 0
    hungarian_gold_rows = 0
    hungarian_pred_rows = 0
    hungarian_aligned_cells_correct = 0
    hungarian_cell_tp = 0
    hungarian_cell_fp = 0
    hungarian_cell_fn = 0
    row_count_exact_docs = 0

    latencies: list[int] = []
    error_counts = Counter(p["error_code"] for p in matched if p.get("error_code"))
    error_taxonomy: Counter[str] = Counter()
    confusion_raw: dict[str, Counter[str]] = defaultdict(Counter)
    undetected_errors: list[str] = []

    def _new_bucket() -> dict[str, int]:
        return {"total": 0, "schema_pass": 0, "critical_header_correct": 0, "all_scored_correct": 0}

    by_layout: dict[str, dict[str, int]] = {}
    by_input_source: dict[str, dict[str, int]] = {}
    by_noise: dict[str, dict[str, int]] = {}
    by_page_count: dict[str, dict[str, int]] = {}
    per_document: list[dict[str, Any]] = []

    cal_field_samples: list[tuple[float, int]] = []
    cal_doc_samples: list[tuple[float, int]] = []

    for doc in split_docs:
        doc_id = doc["doc_id"]
        layout_id = doc.get("layout_id", "unknown")
        noise_tag = str(doc.get("noise_tag", "clean"))
        page_bucket_key = "1" if int(doc.get("page_count", 1)) == 1 else "2+"

        raw_gold_path = Path(doc["gold_path"])
        if raw_gold_path.is_absolute():
            gold_path = raw_gold_path
        else:
            gold_path = root / raw_gold_path
            if not gold_path.is_file() and (resolved_manifest.parent / raw_gold_path).is_file():
                gold_path = resolved_manifest.parent / raw_gold_path
        gold = json.loads(gold_path.read_text(encoding="utf-8"))
        pred_entry = pred_by_id.get(doc_id)

        input_source = _resolve_input_source(pred_entry, doc)
        layout_bucket = by_layout.setdefault(layout_id, _new_bucket())
        source_bucket = by_input_source.setdefault(input_source, _new_bucket())
        noise_bucket = by_noise.setdefault(noise_tag, _new_bucket())
        page_bucket = by_page_count.setdefault(page_bucket_key, _new_bucket())
        for b in (layout_bucket, source_bucket, noise_bucket, page_bucket):
            b["total"] += 1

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
            for b in (layout_bucket, source_bucket, noise_bucket, page_bucket):
                b["schema_pass"] += 1
        if business_valid:
            business_valid_count += 1

        confs = _extract_field_confidences(pred_entry)
        doc_header_results: dict[str, bool] = {}
        doc_diffs: dict[str, dict[str, Any]] = {}
        doc_error_types: list[str] = []

        for field in HEADER_FIELDS:
            gv = gold[field]
            ok, is_null_opp, is_halluc = _compare_field(field, gv, pred_obj)
            doc_header_results[field] = ok
            pv = pred_obj.get(field) if isinstance(pred_obj, dict) else None
            if ok:
                field_correct[field] += 1
                if gv is not None:
                    field_tp[field] += 1
                    confusion_raw[field][field] += 1
            else:
                if gv is None and pv is not None:
                    field_fp[field] += 1
                elif gv is not None and pv is None:
                    field_fn[field] += 1
                elif gv is not None and pv is not None:
                    field_fp[field] += 1
                    field_fn[field] += 1
                err_kind = _classify_header_error(field, gv, pred_obj, gold, confusion_raw)
                error_taxonomy[err_kind] += 1
                doc_error_types.append(f"{field}:{err_kind}")
                doc_diffs[field] = {"gold": gv, "pred": pv, "error_type": err_kind}

            if is_null_opp:
                null_opportunities += 1
            if is_halluc:
                null_hallucinations += 1
            if field in confs and (gv is not None or pv is not None):
                cal_field_samples.append((confs[field], 1 if ok else 0))

        critical_ok = all(doc_header_results[f] for f in CRITICAL_HEADER_FIELDS)
        if critical_ok:
            critical_header_correct_count += 1
            for b in (layout_bucket, source_bucket, noise_bucket, page_bucket):
                b["critical_header_correct"] += 1

        gold_lines = gold["line_items"]
        pred_lines = (
            pred_obj.get("line_items")
            if isinstance(pred_obj, dict) and isinstance(pred_obj.get("line_items"), list)
            else []
        )
        if len(gold_lines) == len(pred_lines):
            row_count_exact_docs += 1
        elif pred_entry is not None:
            error_taxonomy["row_count_mismatch"] += 1
            doc_error_types.append("line_items:row_count_mismatch")

        max_rows = max(len(gold_lines), len(pred_lines))
        doc_line_cells_total = max_rows * len(LINE_CELL_FIELDS)
        doc_line_cells_correct = 0
        incorrect_cells: list[str] = []

        for idx in range(max_rows):
            has_gold = idx < len(gold_lines)
            has_pred = idx < len(pred_lines) and isinstance(pred_lines[idx], dict)
            if has_gold and has_pred:
                g_row = gold_lines[idx]
                p_row = pred_lines[idx]
                for cell in LINE_CELL_FIELDS:
                    gv = g_row[cell]
                    pv = p_row.get(cell)
                    ok, is_null_opp, is_halluc = _compare_field(cell, gv, p_row)
                    if ok:
                        doc_line_cells_correct += 1
                        if gv is not None:
                            line_cell_tp[cell] += 1
                    else:
                        incorrect_cells.append(f"line_items[{idx}].{cell}")
                        if gv is None and pv is not None:
                            line_cell_fp[cell] += 1
                        elif gv is not None and pv is None:
                            line_cell_fn[cell] += 1
                        elif gv is not None and pv is not None:
                            line_cell_fp[cell] += 1
                            line_cell_fn[cell] += 1
                    if is_null_opp:
                        null_opportunities += 1
                    if is_halluc:
                        null_hallucinations += 1
                    c_key = f"line_items[{idx}].{cell}"
                    if c_key in confs and (gv is not None or pv is not None):
                        cal_field_samples.append((confs[c_key], 1 if ok else 0))
            elif has_gold:
                for cell in LINE_CELL_FIELDS:
                    if gold_lines[idx][cell] is not None:
                        line_cell_fn[cell] += 1
            elif has_pred:
                for cell in LINE_CELL_FIELDS:
                    if pred_lines[idx].get(cell) is not None:
                        line_cell_fp[cell] += 1

        line_cells_correct += doc_line_cells_correct
        line_cells_total += doc_line_cells_total

        h_exact, h_cells, h_tp, h_fp, h_fn = _match_line_items_order_invariant(gold_lines, pred_lines)
        hungarian_exact_rows += h_exact
        hungarian_gold_rows += len(gold_lines)
        hungarian_pred_rows += sum(1 for r in pred_lines if isinstance(r, dict))
        hungarian_aligned_cells_correct += h_cells
        hungarian_cell_tp += h_tp
        hungarian_cell_fp += h_fp
        hungarian_cell_fn += h_fn

        all_headers_ok = all(doc_header_results.values())
        all_lines_ok = (len(gold_lines) == len(pred_lines)) and (
            doc_line_cells_correct == doc_line_cells_total
        )
        all_scored_ok = all_headers_ok and all_lines_ok
        if all_scored_ok:
            all_scored_correct_count += 1
            for b in (layout_bucket, source_bucket, noise_bucket, page_bucket):
                b["all_scored_correct"] += 1
        elif business_valid:
            undetected_errors.append(doc_id)

        if confs:
            min_conf = min(confs.values())
            cal_doc_samples.append((min_conf, 1 if all_scored_ok else 0))

        per_document.append(
            {
                "doc_id": doc_id,
                "layout_id": layout_id,
                "noise_tag": noise_tag,
                "input_source": input_source,
                "missing_prediction": pred_entry is None,
                "error_code": pred_entry.get("error_code") if pred_entry else None,
                "previous_errors": pred_entry.get("previous_errors", []) if pred_entry else [],
                "attempts": pred_entry.get("attempts") if pred_entry else 0,
                "latency_ms": pred_entry.get("latency_ms") if pred_entry else None,
                "validation_errors": [
                    issue["code"]
                    for issue in (pred_entry or {}).get("issues", [])
                    if issue.get("severity") == "error"
                ],
                "schema_valid": schema_valid,
                "business_valid": business_valid,
                "critical_header_all_correct": critical_ok,
                "all_scored_fields_correct": all_scored_ok,
                "incorrect_header_fields": [f for f, ok in doc_header_results.items() if not ok],
                "header_diffs": doc_diffs,
                "error_types": doc_error_types,
                "incorrect_line_cells": incorrect_cells,
                "missing_lines": max(len(gold_lines) - len(pred_lines), 0),
                "extra_lines": max(len(pred_lines) - len(gold_lines), 0),
                "line_cells_correct": doc_line_cells_correct,
                "line_cells_total": doc_line_cells_total,
                "min_field_confidence": round(min(confs.values()), 4) if confs else None,
            }
        )

    entity_prf: dict[str, dict[str, Any]] = {}
    for f in HEADER_FIELDS:
        entity_prf[f] = _prf(field_tp[f], field_fp[f], field_fn[f])
    for c in LINE_CELL_FIELDS:
        entity_prf[f"line.{c}"] = _prf(line_cell_tp[c], line_cell_fp[c], line_cell_fn[c])

    tot_tp = sum(field_tp.values()) + sum(line_cell_tp.values())
    tot_fp = sum(field_fp.values()) + sum(line_cell_fp.values())
    tot_fn = sum(field_fn.values()) + sum(line_cell_fn.values())
    micro_prf = _prf(tot_tp, tot_fp, tot_fn)
    macro_f1 = round(sum(v["f1"] for v in entity_prf.values()) / max(1, len(entity_prf)), 4)

    hdr_tp = sum(field_tp.values())
    hdr_fp = sum(field_fp.values())
    hdr_fn = sum(field_fn.values())
    header_micro_prf = _prf(hdr_tp, hdr_fp, hdr_fn)
    header_macro_f1 = round(sum(entity_prf[f]["f1"] for f in HEADER_FIELDS) / len(HEADER_FIELDS), 4)

    row_fp = max(0, hungarian_pred_rows - hungarian_exact_rows)
    row_fn = max(0, hungarian_gold_rows - hungarian_exact_rows)
    line_alignment = {
        "row_count_exact_docs": row_count_exact_docs,
        "row_count_exact_rate": round(row_count_exact_docs / total_docs, 4),
        "gold_rows": hungarian_gold_rows,
        "predicted_rows": hungarian_pred_rows,
        "exact_row_match": _prf(hungarian_exact_rows, row_fp, row_fn),
        "aligned_cell_accuracy": round(
            (hungarian_aligned_cells_correct / line_cells_total) if line_cells_total else 0.0, 4
        ),
        "aligned_cell_prf": _prf(hungarian_cell_tp, hungarian_cell_fp, hungarian_cell_fn),
    }

    total_latency_ms = sum(latencies)
    throughput = round((len(latencies) * 1000.0 / total_latency_ms), 3) if total_latency_ms > 0 else None

    confusion_matrix = {
        gold_key: dict(sorted(pred_counts.items()))
        for gold_key, pred_counts in sorted(confusion_raw.items())
    }
    calibration = _compute_calibration(cal_field_samples, cal_doc_samples)

    report = {
        "evaluated_at": datetime.now(timezone.utc).isoformat(timespec="milliseconds"),
        "predictions_file": pred_file.relative_to(root).as_posix()
        if pred_file.is_relative_to(root)
        else str(pred_file),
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
        "model_card": run_meta.get("model_card"),
        "ocr_mode": run_meta.get("ocr_mode"),
        "pipeline_version": run_meta.get("pipeline_version") or run_meta.get("prompt_version"),
        "prompt_version": run_meta.get("prompt_version"),
        "git_commit": run_meta.get("git_commit"),
        "source_modified": run_meta.get("source_modified"),
        "schema_sha256": run_meta.get("schema_sha256"),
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
            "entity_prf": entity_prf,
            "micro_prf": micro_prf,
            "macro_f1": macro_f1,
            "header_micro_prf": header_micro_prf,
            "header_macro_f1": header_macro_f1,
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
            "line_item_alignment": line_alignment,
            "calibration": calibration,
            "latency_ms": {
                "p50": _percentile(latencies, 0.50),
                "p95": _percentile(latencies, 0.95),
                "total": total_latency_ms,
                "docs_per_sec": throughput,
            },
            "usage_totals": usage,
            "cost": costs,
            "extraction_errors": dict(error_counts),
            "error_taxonomy": dict(sorted(error_taxonomy.items())),
            "confusion_matrix": confusion_matrix,
            "business_valid_but_incorrect": undetected_errors,
        },
        "by_layout": by_layout,
        "by_input_source": by_input_source,
        "by_noise": by_noise,
        "by_page_count": by_page_count,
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


def compare_reports(report_a: dict[str, Any], report_b: dict[str, Any]) -> dict[str, Any]:
    """Return structured side-by-side metric deltas (B minus A) for two evaluation reports."""
    ma = report_a.get("metrics") or {}
    mb = report_b.get("metrics") or {}

    def get_num(m: dict[str, Any], *path: str) -> float | None:
        cur: Any = m
        for key in path:
            if not isinstance(cur, dict) or key not in cur:
                return None
            cur = cur[key]
        return float(cur) if isinstance(cur, (int, float)) else None

    specs = [
        ("schema_pass_rate", ("schema_pass_rate",)),
        ("business_valid_rate", ("business_valid_rate",)),
        ("critical_header_rate", ("critical_header_all_correct", "rate")),
        ("all_scored_rate", ("all_scored_fields_correct", "rate")),
        ("line_cell_accuracy", ("line_cell_accuracy", "accuracy")),
        ("null_hallucination_rate", ("null_hallucination", "rate")),
        ("macro_f1", ("macro_f1",)),
        ("micro_f1", ("micro_prf", "f1")),
        ("header_macro_f1", ("header_macro_f1",)),
        ("line_exact_row_f1", ("line_item_alignment", "exact_row_match", "f1")),
        ("ece", ("calibration", "ece")),
        ("latency_p50_ms", ("latency_ms", "p50")),
        ("latency_p95_ms", ("latency_ms", "p95")),
    ]
    summary_deltas: dict[str, dict[str, float | None]] = {}
    for label, path in specs:
        va = get_num(ma, *path)
        vb = get_num(mb, *path)
        delta = round(vb - va, 4) if (va is not None and vb is not None) else None
        summary_deltas[label] = {"a": va, "b": vb, "delta": delta}

    field_deltas: dict[str, dict[str, float | None]] = {}
    fa = ma.get("field_accuracy") or {}
    fb = mb.get("field_accuracy") or {}
    for field in HEADER_FIELDS:
        va = fa.get(field, {}).get("accuracy")
        vb = fb.get(field, {}).get("accuracy")
        field_deltas[field] = {
            "a": va,
            "b": vb,
            "delta": round(vb - va, 4) if (va is not None and vb is not None) else None,
        }

    docs_a = {d["doc_id"]: d for d in report_a.get("per_document") or [] if isinstance(d, dict)}
    docs_b = {d["doc_id"]: d for d in report_b.get("per_document") or [] if isinstance(d, dict)}
    improved: list[str] = []
    regressed: list[str] = []
    for doc_id in sorted(set(docs_a) & set(docs_b)):
        ok_a = bool(docs_a[doc_id].get("all_scored_fields_correct"))
        ok_b = bool(docs_b[doc_id].get("all_scored_fields_correct"))
        if not ok_a and ok_b:
            improved.append(doc_id)
        elif ok_a and not ok_b:
            regressed.append(doc_id)

    return {
        "a": {
            "provider": report_a.get("provider"),
            "model": report_a.get("model") or report_a.get("requested_model"),
            "split": report_a.get("split"),
            "ocr_mode": report_a.get("ocr_mode"),
            "is_partial": report_a.get("is_partial"),
            "dataset_version": report_a.get("dataset_version"),
        },
        "b": {
            "provider": report_b.get("provider"),
            "model": report_b.get("model") or report_b.get("requested_model"),
            "split": report_b.get("split"),
            "ocr_mode": report_b.get("ocr_mode"),
            "is_partial": report_b.get("is_partial"),
            "dataset_version": report_b.get("dataset_version"),
        },
        "metrics": summary_deltas,
        "field_accuracy": field_deltas,
        "improved_documents": improved,
        "regressed_documents": regressed,
    }


def _usd_amount(value: str) -> Decimal:
    try:
        return Decimal(value)
    except InvalidOperation as exc:
        raise argparse.ArgumentTypeError("Invalid USD amount.") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Score raw predictions against gold labels.")
    parser.add_argument("--predictions", type=str, required=True)
    parser.add_argument("--split", type=str, default="test")
    parser.add_argument("--simulated", action="store_true")
    parser.add_argument("--manifest", type=str, default=None)
    parser.add_argument("--output", type=str, default=None)
    parser.add_argument(
        "--rates-usd-per-million",
        nargs=3,
        type=_usd_amount,
        metavar=("INPUT", "OUTPUT", "CACHED_INPUT"),
        help="Optional USD rates for legacy archived API runs.",
    )
    parser.add_argument("--billed-usd", type=_usd_amount, help="Optional reconciled USD billed for legacy runs.")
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
                "provider": report["provider"],
                "model": report["model"],
                "ocr_mode": report["ocr_mode"],
                "total_documents": m["total_documents"],
                "schema_pass": f"{m['schema_pass_count']}/{m['total_documents']}",
                "critical_header_all_correct": f"{m['critical_header_all_correct']['count']}/{m['critical_header_all_correct']['total']}",
                "all_scored_fields_correct": f"{m['all_scored_fields_correct']['count']}/{m['all_scored_fields_correct']['total']}",
                "macro_f1": m["macro_f1"],
                "micro_f1": m["micro_prf"]["f1"],
                "line_cell_accuracy": m["line_cell_accuracy"]["accuracy"],
                "line_exact_row_f1": m["line_item_alignment"]["exact_row_match"]["f1"],
                "null_hallucinations": f"{m['null_hallucination']['hallucinations']}/{m['null_hallucination']['opportunities']}",
                "ece": (m["calibration"] or {}).get("ece"),
                "error_taxonomy": m["error_taxonomy"],
                "latency_ms": m["latency_ms"],
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
