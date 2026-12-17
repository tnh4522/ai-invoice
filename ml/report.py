"""Generate Markdown, HTML, and matplotlib visual reports from evaluation JSON & training history."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import html
import json
from pathlib import Path
import sys
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

from invoice_intake.evaluate import HEADER_FIELDS, LINE_CELL_FIELDS, compare_reports


def _fmt_pct(val: float | None) -> str:
    if val is None:
        return "—"
    return f"{val * 100:.2f}%"


def _fmt_num(val: float | int | None, suffix: str = "") -> str:
    if val is None:
        return "—"
    if isinstance(val, float):
        return f"{val:.2f}{suffix}" if abs(val) < 10000 else f"{val:,.0f}{suffix}"
    return f"{val:,}{suffix}"


def _plot_learning_curve(history: list[dict[str, Any]], out_path: Path) -> bool:
    if not history:
        return False
    epochs = [row["epoch"] for row in history]
    train_loss = [row.get("train_loss") for row in history]
    val_loss = [row.get("val_loss") for row in history]
    macro_f1 = [row.get("val_macro_f1") for row in history]
    row_f1 = [row.get("val_row_pair_f1") for row in history]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.5, 3.8), dpi=140)
    ax1.plot(epochs, train_loss, marker="o", label="Train Loss", color="#2563eb")
    ax1.plot(epochs, val_loss, marker="s", label="Val Loss", color="#dc2626")
    ax1.set_title("Loss per Epoch")
    ax1.set_xlabel("Epoch")
    ax1.set_ylabel("Loss")
    ax1.grid(alpha=0.3)
    ax1.legend()

    ax2.plot(epochs, macro_f1, marker="o", label="Val Entity Macro-F1", color="#059669")
    if any(v is not None for v in row_f1):
        ax2.plot(epochs, row_f1, marker="^", label="Val Row-Pair F1", color="#7c3aed")
    ax2.set_title("Validation F1 per Epoch")
    ax2.set_xlabel("Epoch")
    ax2.set_ylabel("F1 Score")
    ax2.set_ylim(0.0, 1.03)
    ax2.grid(alpha=0.3)
    ax2.legend()

    fig.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)
    return True


def _plot_entity_f1(report: dict[str, Any], out_path: Path) -> bool:
    prf = report.get("metrics", {}).get("entity_prf")
    if not prf:
        return False
    labels = list(HEADER_FIELDS) + [f"line.{c}" for c in LINE_CELL_FIELDS]
    labels = [l for l in labels if l in prf]
    if not labels:
        return False
    f1s = [prf[l]["f1"] * 100.0 for l in labels]
    y = np.arange(len(labels))
    fig, ax = plt.subplots(figsize=(8.8, 5.2), dpi=140)
    bars = ax.barh(y, f1s, color=["#2563eb" if not l.startswith("line.") else "#059669" for l in labels])
    ax.set_yticks(y)
    ax.set_yticklabels(labels, fontsize=8.5)
    ax.invert_yaxis()
    ax.set_xlim(0, 108)
    ax.set_xlabel("F1 Score (%)")
    ax.set_title("Per-Entity Strict F1 (Blue: Header, Green: Line Item)")
    ax.grid(axis="x", alpha=0.3)
    for bar, val in zip(bars, f1s):
        ax.text(val + 1.0, bar.get_y() + bar.get_height() / 2, f"{val:.1f}%", va="center", fontsize=7.5)
    fig.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)
    return True


def _plot_confusion_matrix(report: dict[str, Any], out_path: Path) -> bool:
    cm = report.get("metrics", {}).get("confusion_matrix")
    if not cm:
        return False
    rows = [f for f in (*HEADER_FIELDS, "NULL") if f in cm]
    if not rows:
        return False
    cols_set = {c for r in rows for c in cm[r]}
    preferred_cols = [c for c in (*HEADER_FIELDS, "NULL", "OCR_TYPO", "NORM_ERR", "OTHER") if c in cols_set]
    cols = preferred_cols + sorted(cols_set - set(preferred_cols))
    mat = np.zeros((len(rows), len(cols)), dtype=np.int32)
    for i, r in enumerate(rows):
        for j, c in enumerate(cols):
            mat[i, j] = int(cm[r].get(c, 0))
    if mat.sum() == 0:
        return False

    fig, ax = plt.subplots(figsize=(max(7.5, len(cols) * 0.62), max(5.2, len(rows) * 0.45)), dpi=140)
    im = ax.imshow(mat, cmap="Blues", aspect="auto")
    ax.set_xticks(np.arange(len(cols)))
    ax.set_yticks(np.arange(len(rows)))
    ax.set_xticklabels(cols, rotation=45, ha="right", fontsize=7.5)
    ax.set_yticklabels(rows, fontsize=7.5)
    ax.set_xlabel("Predicted / Error Category")
    ax.set_ylabel("Gold Field")
    ax.set_title("Header Field Confusion & Error Matrix")
    thresh = mat.max() * 0.5
    for i in range(len(rows)):
        for j in range(len(cols)):
            if mat[i, j] > 0:
                ax.text(j, i, str(mat[i, j]), ha="center", va="center", fontsize=6.8, color="white" if mat[i, j] > thresh else "black")
    fig.colorbar(im, ax=ax, fraction=0.03, pad=0.02)
    fig.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)
    return True


def _plot_calibration(report: dict[str, Any], out_path: Path) -> bool:
    cal = report.get("metrics", {}).get("calibration")
    if not cal or not cal.get("reliability_bins"):
        return False
    bins = [b for b in cal["reliability_bins"] if b["count"] > 0]
    curve = [c for c in cal.get("accuracy_vs_coverage") or [] if c["accuracy"] is not None]
    if not bins and not curve:
        return False

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(10.2, 3.9), dpi=140)
    ax1.plot([0, 1], [0, 1], "--", color="#94a3b8", label="Perfect")
    if bins:
        xs = [b["avg_confidence"] for b in bins]
        ys = [b["accuracy"] for b in bins]
        ax1.plot(xs, ys, marker="o", color="#2563eb", label=f"Model (ECE={cal['ece']:.4f})")
    ax1.set_title("Reliability Diagram (Field Level)")
    ax1.set_xlabel("Mean Confidence")
    ax1.set_ylabel("Empirical Accuracy")
    ax1.set_xlim(0, 1.02)
    ax1.set_ylim(0, 1.02)
    ax1.grid(alpha=0.3)
    ax1.legend()

    if curve:
        cov = [c["coverage"] * 100.0 for c in curve]
        acc = [c["accuracy"] * 100.0 for c in curve]
        ax2.plot(cov, acc, marker="s", color="#059669")
        for c in curve[::2]:
            ax2.annotate(f"τ={c['threshold']:.2f}", (c["coverage"] * 100.0, c["accuracy"] * 100.0), fontsize=7, xytext=(3, -8), textcoords="offset points")
    ax2.set_title("Accuracy vs. Auto-Approve Coverage")
    ax2.set_xlabel("Coverage (% of docs with min conf ≥ τ)")
    ax2.set_ylabel("Exact-Doc Accuracy (%)")
    ax2.set_xlim(0, 105)
    ax2.set_ylim(0, 105)
    ax2.grid(alpha=0.3)

    fig.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)
    return True


def _plot_layout_slicing(report: dict[str, Any], out_path: Path) -> bool:
    by_layout = report.get("by_layout") or {}
    if not by_layout:
        return False
    names = sorted(by_layout.keys())
    crit = [by_layout[k]["critical_header_correct"] / max(1, by_layout[k]["total"]) * 100.0 for k in names]
    all_ok = [by_layout[k]["all_scored_correct"] / max(1, by_layout[k]["total"]) * 100.0 for k in names]
    x = np.arange(len(names))
    w = 0.36
    fig, ax = plt.subplots(figsize=(max(6.5, len(names) * 1.15), 3.8), dpi=140)
    ax.bar(x - w / 2, crit, w, label="Critical Header Exact", color="#2563eb")
    ax.bar(x + w / 2, all_ok, w, label="All Scored Exact", color="#059669")
    ax.set_xticks(x)
    ax.set_xticklabels([f"{k}\n(n={by_layout[k]['total']})" for k in names], fontsize=8.5)
    ax.set_ylim(0, 108)
    ax.set_ylabel("Accuracy (%)")
    ax.set_title("Accuracy by Invoice Layout")
    ax.grid(axis="y", alpha=0.3)
    ax.legend()
    fig.tight_layout()
    fig.savefig(out_path)
    plt.close(fig)
    return True


def _slice_table_md(title: str, buckets: dict[str, dict[str, int]] | None) -> list[str]:
    if not buckets:
        return []
    lines = [
        f"### {title}",
        "",
        "| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |",
        "|---|---:|---:|---:|---:|",
    ]
    for key in sorted(buckets.keys()):
        b = buckets[key]
        t = max(1, b["total"])
        lines.append(
            f"| `{key}` | {b['total']} | {b['schema_pass']}/{b['total']} ({b['schema_pass']/t*100:.1f}%) "
            f"| {b['critical_header_correct']}/{b['total']} ({b['critical_header_correct']/t*100:.1f}%) "
            f"| {b['all_scored_correct']}/{b['total']} ({b['all_scored_correct']/t*100:.1f}%) |"
        )
    lines.append("")
    return lines


def generate_single_report(
    *,
    evaluation_path: Path,
    out_dir: Path,
    history_path: Path | None = None,
    title: str | None = None,
) -> dict[str, str]:
    report = json.loads(evaluation_path.read_text(encoding="utf-8"))
    history = json.loads(history_path.read_text(encoding="utf-8")) if (history_path and history_path.is_file()) else []
    out_dir.mkdir(parents=True, exist_ok=True)
    plots_dir = out_dir / "plots"
    plots_dir.mkdir(parents=True, exist_ok=True)

    plots: dict[str, str] = {}
    if _plot_learning_curve(history, plots_dir / "learning_curve.png"):
        plots["learning_curve"] = "plots/learning_curve.png"
    if _plot_entity_f1(report, plots_dir / "entity_f1.png"):
        plots["entity_f1"] = "plots/entity_f1.png"
    if _plot_confusion_matrix(report, plots_dir / "confusion_matrix.png"):
        plots["confusion_matrix"] = "plots/confusion_matrix.png"
    if _plot_calibration(report, plots_dir / "calibration_curve.png"):
        plots["calibration_curve"] = "plots/calibration_curve.png"
    if _plot_layout_slicing(report, plots_dir / "layout_slicing.png"):
        plots["layout_slicing"] = "plots/layout_slicing.png"

    m = report["metrics"]
    card = report.get("model_card") or {}
    model_name = report.get("model") or report.get("requested_model") or "unknown"
    heading = title or f"Extraction Evaluation Report — {model_name} ({report.get('split')})"

    md: list[str] = [
        f"# {heading}",
        "",
        f"- **Generated:** {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
        f"- **Provider / Model:** `{report.get('provider')}` / `{model_name}`",
        f"- **Dataset / Split:** `{report.get('dataset_version')}` / `{report.get('split')}` (n={m['total_documents']})",
        f"- **OCR Mode:** `{report.get('ocr_mode') or 'n/a'}`",
        f"- **Pipeline / Schema SHA-256:** `{report.get('pipeline_version') or report.get('prompt_version')}` / `{(report.get('schema_sha256') or '')[:12]}`",
        f"- **Git Commit:** `{(report.get('git_commit') or 'unknown')[:12]}`",
        f"- **Note:** {report.get('disclaimer')}",
        "",
    ]
    if card:
        exp = card.get("export") or {}
        md.extend([
            "## Model Card",
            "",
            "| Property | Value |",
            "|---|---|",
            f"| Architecture | `{card.get('architecture')}` |",
            f"| Backbone | `{card.get('backbone') or 'None (trained from scratch)'}` |",
            f"| License | {card.get('license') or '—'} |",
            f"| Commercial Safe | `{card.get('commercial_safe')}` |",
            f"| Parameters | {_fmt_num(card.get('parameters_total'))} |",
            f"| ONNX FP32 Size | {_fmt_num(exp.get('onnx_fp32_mb'), ' MB')} (max diff `{exp.get('max_bio_logit_diff')}`) |",
            f"| ONNX INT8 Size | {_fmt_num(exp.get('onnx_int8_mb'), ' MB')} |",
            f"| Training Hardware | {card.get('hardware') or '—'} ({_fmt_num(card.get('training_duration_seconds'), ' s')}) |",
            "",
        ])

    lat = m.get("latency_ms") or {}
    la = m.get("line_item_alignment") or {}
    cal = m.get("calibration") or {}
    md.extend([
        "## Headline Metrics",
        "",
        "| Metric | Value |",
        "|---|---:|",
        f"| Schema Pass | {m['schema_pass_count']}/{m['total_documents']} ({_fmt_pct(m['schema_pass_rate'])}) |",
        f"| Business Valid (`Decimal` math) | {m['business_valid_count']}/{m['total_documents']} ({_fmt_pct(m['business_valid_rate'])}) |",
        f"| Critical Header All Exact | {m['critical_header_all_correct']['count']}/{m['total_documents']} ({_fmt_pct(m['critical_header_all_correct']['rate'])}) |",
        f"| All Scored Fields Exact | {m['all_scored_fields_correct']['count']}/{m['total_documents']} ({_fmt_pct(m['all_scored_fields_correct']['rate'])}) |",
        f"| Entity Micro-F1 / Macro-F1 | {_fmt_pct((m.get('micro_prf') or {}).get('f1'))} / {_fmt_pct(m.get('macro_f1'))} |",
        f"| Header Macro-F1 | {_fmt_pct(m.get('header_macro_f1'))} |",
        f"| Line-Cell Accuracy (indexed) | {m['line_cell_accuracy']['correct_cells']}/{m['line_cell_accuracy']['total_cells']} ({_fmt_pct(m['line_cell_accuracy']['accuracy'])}) |",
        f"| Line-Item Exact Row F1 (Hungarian) | {_fmt_pct((la.get('exact_row_match') or {}).get('f1'))} |",
        f"| Row Count Exact Docs | {la.get('row_count_exact_docs', '—')}/{m['total_documents']} ({_fmt_pct(la.get('row_count_exact_rate'))}) |",
        f"| Null Hallucinations | {m['null_hallucination']['hallucinations']}/{m['null_hallucination']['opportunities']} ({_fmt_pct(m['null_hallucination']['rate'])}) |",
        f"| Calibration ECE / Brier | {_fmt_num(cal.get('ece'))} / {_fmt_num(cal.get('brier_score'))} |",
        f"| Latency p50 / p95 | {_fmt_num(lat.get('p50'), ' ms')} / {_fmt_num(lat.get('p95'), ' ms')} |",
        f"| Throughput | {_fmt_num(lat.get('docs_per_sec'), ' docs/s')} |",
        f"| Silent Errors (valid math, wrong label) | {len(m.get('business_valid_but_incorrect') or [])} |",
        "",
    ])

    for label, key in (
        ("Learning Curve", "learning_curve"),
        ("Per-Entity F1", "entity_f1"),
        ("Layout Slicing", "layout_slicing"),
        ("Calibration & Coverage", "calibration_curve"),
        ("Header Confusion Matrix", "confusion_matrix"),
    ):
        if key in plots:
            md.extend([f"### {label}", "", f"![{label}]({plots[key]})", ""])

    md.extend(["## Error Slicing", ""])
    md.extend(_slice_table_md("By Layout", report.get("by_layout")))
    md.extend(_slice_table_md("By Input Source (PDF Text vs OCR)", report.get("by_input_source")))
    md.extend(_slice_table_md("By Noise Tag (Clean vs Scan)", report.get("by_noise")))
    md.extend(_slice_table_md("By Page Count", report.get("by_page_count")))

    tax = m.get("error_taxonomy") or {}
    if tax:
        md.extend(["## Error Taxonomy", "", "| Error Type | Count |", "|---|---:|"])
        for k, v in sorted(tax.items(), key=lambda item: -item[1]):
            md.append(f"| `{k}` | {v} |")
        md.append("")

    md.extend(["## Per-Field Accuracy & PRF", "", "| Field | Exact | Precision | Recall | F1 |", "|---|---:|---:|---:|---:|"])
    prf = m.get("entity_prf") or {}
    for f in HEADER_FIELDS:
        fa = m["field_accuracy"][f]
        p = prf.get(f) or {}
        md.append(
            f"| `{f}` | {fa['correct']}/{fa['total']} ({_fmt_pct(fa['accuracy'])}) "
            f"| {_fmt_pct(p.get('precision'))} | {_fmt_pct(p.get('recall'))} | {_fmt_pct(p.get('f1'))} |"
        )
    md.append("")

    failures = [d for d in report.get("per_document") or [] if not d.get("all_scored_fields_correct")]
    md.extend([f"## Failed Documents ({len(failures)}/{m['total_documents']})", ""])
    if not failures:
        md.append("All documents matched gold labels across every scored header field and line-item cell.")
    else:
        md.extend(["| Doc ID | Layout | Source | Error Code | Header Diffs (gold → pred) | Line Missing/Extra |", "|---|---|---|---|---|---|"])
        for d in failures[:80]:
            diffs = "; ".join(
                f"`{k}`: `{v['gold']}` → `{v['pred']}` ({v['error_type']})"
                for k, v in (d.get("header_diffs") or {}).items()
            )
            if not diffs and d.get("incorrect_header_fields"):
                diffs = ", ".join(d["incorrect_header_fields"])
            md.append(
                f"| `{d['doc_id']}` | `{d.get('layout_id')}` | `{d.get('input_source', '—')}` "
                f"| `{d.get('error_code') or '—'}` | {diffs or '—'} "
                f"| -{d.get('missing_lines', 0)} / +{d.get('extra_lines', 0)} |"
            )
    md.append("")

    md_text = "\n".join(md)
    md_path = out_dir / "report.md"
    md_path.write_text(md_text, encoding="utf-8")

    # Self-contained clean HTML view referencing relative plots.
    img_html = "".join(
        f'<figure><img src="{html.escape(rel)}" alt="{html.escape(k)}"><figcaption>{html.escape(k.replace("_", " ").title())}</figcaption></figure>'
        for k, rel in plots.items()
    )
    html_text = f"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><title>{html.escape(heading)}</title>
<style>
body {{ font-family: system-ui, -apple-system, sans-serif; max-width: 1120px; margin: 24px auto; padding: 0 20px; color: #0f172a; line-height: 1.5; }}
h1, h2, h3 {{ color: #0f172a; }}
.grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(190px, 1fr)); gap: 12px; margin: 16px 0; }}
.card {{ border: 1px solid #cbd5e1; border-radius: 8px; padding: 12px; background: #f8fafc; }}
.card .lbl {{ font-size: 12px; color: #475569; }}
.card .val {{ font-size: 20px; font-weight: 700; margin-top: 4px; }}
figure {{ margin: 18px 0; padding: 10px; border: 1px solid #e2e8f0; border-radius: 8px; background: #fff; text-align: center; }}
figure img {{ max-width: 100%; height: auto; }}
figcaption {{ font-size: 13px; color: #475569; margin-top: 6px; }}
pre {{ background: #0f172a; color: #e2e8f0; padding: 14px; border-radius: 8px; overflow-x: auto; font-size: 12.5px; }}
</style></head><body>
<h1>{html.escape(heading)}</h1>
<p>{html.escape(str(report.get('disclaimer') or ''))}</p>
<div class="grid">
  <div class="card"><div class="lbl">All Scored Exact</div><div class="val">{m['all_scored_fields_correct']['count']}/{m['total_documents']} ({_fmt_pct(m['all_scored_fields_correct']['rate'])})</div></div>
  <div class="card"><div class="lbl">Critical Header Exact</div><div class="val">{m['critical_header_all_correct']['count']}/{m['total_documents']} ({_fmt_pct(m['critical_header_all_correct']['rate'])})</div></div>
  <div class="card"><div class="lbl">Entity Macro-F1</div><div class="val">{_fmt_pct(m.get('macro_f1'))}</div></div>
  <div class="card"><div class="lbl">Line-Cell Accuracy</div><div class="val">{_fmt_pct(m['line_cell_accuracy']['accuracy'])}</div></div>
  <div class="card"><div class="lbl">Null Hallucinations</div><div class="val">{m['null_hallucination']['hallucinations']}/{m['null_hallucination']['opportunities']}</div></div>
  <div class="card"><div class="lbl">Latency p50 / p95</div><div class="val">{_fmt_num(lat.get('p50'), 'ms')} / {_fmt_num(lat.get('p95'), 'ms')}</div></div>
</div>
{img_html}
<h2>Full Markdown Report</h2>
<pre>{html.escape(md_text)}</pre>
</body></html>"""
    html_path = out_dir / "report.html"
    html_path.write_text(html_text, encoding="utf-8")
    return {"markdown": str(md_path), "html": str(html_path), "plots": str(len(plots))}


def generate_comparison_report(report_paths: list[Path], out_path: Path) -> str:
    loaded = [(p.stem.removesuffix("-evaluation"), json.loads(p.read_text(encoding="utf-8"))) for p in report_paths]
    lines = [
        "# Model Comparison & Ablation Report",
        "",
        "| Run | Model | Provider | Split | OCR | Schema Pass | Business Valid | Critical Header | All Scored | Macro-F1 | Line-Cell Acc | Null Halluc. | ECE | Latency p50 | Notes |",
        "|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|",
    ]
    for label, rep in loaded:
        m = rep["metrics"]
        model = rep.get("model") or rep.get("requested_model") or label
        lat = m.get("latency_ms") or {}
        cal = m.get("calibration") or {}
        note_parts = []
        if rep.get("is_partial"):
            note_parts.append(f"partial ({m['predicted_documents']}/{m['total_documents']})")
        if rep.get("is_simulated"):
            note_parts.append("simulated fixture")
        if rep.get("provider") == "gemini":
            errs = m.get("extraction_errors") or {}
            if errs:
                note_parts.append("errors: " + ", ".join(f"{k}={v}" for k, v in errs.items()))
        lines.append(
            f"| `{label}` | `{model}` | `{rep.get('provider')}` | `{rep.get('split')}` | `{rep.get('ocr_mode') or '—'}` "
            f"| {_fmt_pct(m['schema_pass_rate'])} ({m['schema_pass_count']}/{m['total_documents']}) "
            f"| {_fmt_pct(m['business_valid_rate'])} "
            f"| {_fmt_pct(m['critical_header_all_correct']['rate'])} "
            f"| {_fmt_pct(m['all_scored_fields_correct']['rate'])} ({m['all_scored_fields_correct']['count']}/{m['total_documents']}) "
            f"| {_fmt_pct(m.get('macro_f1'))} "
            f"| {_fmt_pct(m['line_cell_accuracy']['accuracy'])} "
            f"| {m['null_hallucination']['hallucinations']}/{m['null_hallucination']['opportunities']} "
            f"| {_fmt_num(cal.get('ece'))} "
            f"| {_fmt_num(lat.get('p50'), ' ms')} "
            f"| {'; '.join(note_parts) or 'offline, $0'} |"
        )

    lines.append("")
    if len(loaded) >= 2:
        base_rep = loaded[0][1]
        base_split = base_rep.get("split")
        same_split = [rep for _, rep in loaded[1:] if rep.get("split") == base_split]
        target_rep = same_split[-1] if same_split else loaded[-1][1]
        if target_rep.get("split") == base_split:
            diff = compare_reports(base_rep, target_rep)
            lines.extend([
                f"## Pairwise Delta ({base_split}): `{diff['b']['model']}` ({diff['b']['ocr_mode'] or '—'}) vs `{diff['a']['model']}` ({diff['a']['ocr_mode'] or '—'})",
                "",
                f"- **Improved documents ({len(diff['improved_documents'])}):** {', '.join(diff['improved_documents'][:25]) or 'None'}",
                f"- **Regressed documents ({len(diff['regressed_documents'])}):** {', '.join(diff['regressed_documents'][:25]) or 'None'}",
                "",
            ])
    text = "\n".join(lines)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(text, encoding="utf-8")
    return text


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate Markdown/HTML evaluation reports and plots.")
    parser.add_argument("--evaluation", type=str, default=None, help="Single evaluation JSON report.")
    parser.add_argument("--history", type=str, default=None, help="Optional training history.json.")
    parser.add_argument("--out-dir", type=str, default=None, help="Output directory for report.md/html & plots.")
    parser.add_argument("--compare", nargs="+", type=str, default=None, help="Multiple evaluation JSONs to compare.")
    parser.add_argument("--compare-out", type=str, default="reports/model-comparison.md")
    parser.add_argument("--title", type=str, default=None)
    args = parser.parse_args(argv)

    if args.evaluation:
        eval_path = Path(args.evaluation)
        out_dir = Path(args.out_dir) if args.out_dir else eval_path.parent / eval_path.stem
        res = generate_single_report(
            evaluation_path=eval_path,
            out_dir=out_dir,
            history_path=Path(args.history) if args.history else None,
            title=args.title,
        )
        print(json.dumps(res, indent=2))
    if args.compare:
        generate_comparison_report([Path(p) for p in args.compare], Path(args.compare_out))
        print(f"Wrote comparison report to {args.compare_out}", file=sys.stderr)
    if not args.evaluation and not args.compare:
        parser.error("Provide --evaluation and/or --compare.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
