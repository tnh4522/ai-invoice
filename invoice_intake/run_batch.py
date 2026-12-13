"""Offline/online batch extraction runner independent of the web UI."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
import os
from pathlib import Path
import sys
from typing import Any

from .provider import ExtractionProvider, FixtureProvider, GeminiProvider, PROMPT_VERSION
from .validation import validate_invoice


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _percentile(values: list[int], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil(pct * len(ordered)) - 1))
    return float(ordered[idx])


def run_batch(
    *,
    provider_name: str,
    split: str,
    output_path: Path | str,
    manifest_path: Path | str | None = None,
    limit: int | None = None,
    model_override: str | None = None,
    prompt_version: str = PROMPT_VERSION,
    provider: ExtractionProvider | None = None,
    root_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Run extraction across a dataset split and write a non-overwriting prediction file."""
    root = Path(root_dir) if root_dir else Path(__file__).resolve().parent.parent
    resolved_manifest = Path(manifest_path) if manifest_path else root / "dataset" / "manifest.json"
    out_file = Path(output_path)
    if not out_file.is_absolute():
        out_file = root / out_file

    if out_file.exists():
        raise FileExistsError(
            f"File đầu ra '{out_file}' đã tồn tại. Batch không ghi đè file cũ; hãy chọn tên file khác."
        )

    manifest = json.loads(resolved_manifest.read_text(encoding="utf-8"))
    all_docs: list[dict[str, Any]] = manifest["documents"]
    if split == "all":
        selected = list(all_docs)
    else:
        selected = [d for d in all_docs if d["split"] == split]

    if not selected:
        raise ValueError(f"Không tìm thấy tài liệu nào cho split '{split}'.")

    total_in_split = len(selected)
    if limit is not None:
        if limit < 1:
            raise ValueError("--limit phải >= 1.")
        selected = selected[:limit]

    if provider is None:
        if provider_name == "fixture":
            provider = FixtureProvider(
                catalog_paths=[root / "dataset" / "fixture_predictions.json"],
                strict_catalog=True,
                allow_filename_lookup=False,
                prompt_version=prompt_version,
            )
        elif provider_name == "gemini":
            provider = GeminiProvider(
                model=model_override or os.environ.get("GEMINI_MODEL") or None,
                prompt_version=prompt_version,
            )
        else:
            raise ValueError(f"Provider không hợp lệ: '{provider_name}'. Chọn 'fixture' hoặc 'gemini'.")

    started_at = _utc_now()
    predictions: list[dict[str, Any]] = []
    latencies: list[int] = []
    total_input_tokens = 0
    total_output_tokens = 0
    total_attempts = 0
    resolved_model: str | None = model_override

    for entry in selected:
        file_path = root / entry["file_path"]
        file_bytes = file_path.read_bytes()
        result = provider.extract(
            file_bytes=file_bytes,
            mime_type=entry["mime_type"],
            filename=entry["filename"],
            sha256=entry["sha256"],
            model_override=model_override,
        )
        if result.model:
            resolved_model = result.model
        latencies.append(result.latency_ms)
        total_attempts += result.attempts
        if isinstance(result.input_tokens, int):
            total_input_tokens += result.input_tokens
        if isinstance(result.output_tokens, int):
            total_output_tokens += result.output_tokens

        pred_dict = result.data.model_dump() if result.data is not None else None
        raw_pred_for_eval: Any = pred_dict
        if raw_pred_for_eval is None and result.raw_response:
            try:
                raw_pred_for_eval = json.loads(result.raw_response)
            except Exception:
                raw_pred_for_eval = None

        business_valid = False
        issues: list[dict[str, str]] = []
        if result.ok and result.data is not None:
            val = validate_invoice(result.data, page_count=entry.get("page_count", 1))
            business_valid = val.is_valid
            issues = val.issues_as_dicts()

        predictions.append(
            {
                "doc_id": entry["doc_id"],
                "split": entry["split"],
                "layout_id": entry["layout_id"],
                "file_path": entry["file_path"],
                "sha256": entry["sha256"],
                "mime_type": entry["mime_type"],
                "ok": result.ok,
                "schema_valid": result.ok and result.data is not None,
                "business_valid": business_valid,
                "issues": issues,
                "error_code": result.error_code,
                "error_message": result.error_message,
                "attempts": result.attempts,
                "latency_ms": result.latency_ms,
                "input_tokens": result.input_tokens,
                "output_tokens": result.output_tokens,
                "usage_metadata": result.usage_metadata,
                "model": result.model,
                "prediction": raw_pred_for_eval,
                "raw_response": result.raw_response if not result.ok else None,
            }
        )

    completed_at = _utc_now()
    payload = {
        "run_metadata": {
            "provider": provider_name,
            "simulated": provider_name == "fixture",
            "model": resolved_model or ("fixture-sim-v1" if provider_name == "fixture" else None),
            "prompt_version": prompt_version,
            "dataset_version": manifest.get("dataset_version"),
            "split": split,
            "limit": limit,
            "total_manifest_in_split": total_in_split,
            "processed_count": len(predictions),
            "started_at": started_at,
            "completed_at": completed_at,
            "latency_summary": {
                "p50_ms": _percentile(latencies, 0.50),
                "p95_ms": _percentile(latencies, 0.95),
                "total_ms": sum(latencies),
            },
            "usage_totals": {
                "input_tokens": total_input_tokens,
                "output_tokens": total_output_tokens,
                "total_attempts": total_attempts,
            },
        },
        "predictions": predictions,
    }

    out_file.parent.mkdir(parents=True, exist_ok=True)
    out_file.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Chạy trích xuất batch độc lập với giao diện.")
    parser.add_argument("--provider", choices=["fixture", "gemini"], default="fixture")
    parser.add_argument("--split", choices=["dev", "test", "all"], default="test")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--model", type=str, default=None)
    parser.add_argument("--prompt-version", type=str, default=PROMPT_VERSION)
    parser.add_argument("--manifest", type=str, default=None)
    parser.add_argument("--output", type=str, required=True)
    args = parser.parse_args(argv)

    try:
        report = run_batch(
            provider_name=args.provider,
            split=args.split,
            output_path=args.output,
            manifest_path=args.manifest,
            limit=args.limit,
            model_override=args.model,
            prompt_version=args.prompt_version,
        )
    except Exception as exc:
        print(f"Lỗi batch: {exc}", file=sys.stderr)
        return 1

    meta = report["run_metadata"]
    ok_count = sum(1 for p in report["predictions"] if p["ok"])
    print(
        json.dumps(
            {
                "output": args.output,
                "provider": meta["provider"],
                "split": meta["split"],
                "processed": meta["processed_count"],
                "total_in_split": meta["total_manifest_in_split"],
                "schema_ok": ok_count,
            },
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
