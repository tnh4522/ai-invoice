"""Offline/online batch extraction runner independent of the web UI."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

from .provider import (
    ExtractionProvider, FixtureProvider, GeminiProvider, PROMPT_VERSION, SYSTEM_PROMPT, USER_PROMPT,
)
from .schema import gemini_response_schema
from .usage import summarize_usage
from .validation import validate_invoice


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _run_versions() -> dict[str, Any]:
    def digest(content: Any) -> str:
        encoded = json.dumps(content, sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(encoded).hexdigest()

    def git(*args: str) -> str | None:
        try:
            return subprocess.check_output(
                ["git", *args], cwd=Path(__file__).resolve().parent,
                stderr=subprocess.DEVNULL, text=True, timeout=5,
            ).strip()
        except (OSError, subprocess.SubprocessError):
            return None

    changes = git("status", "--porcelain", "--", ".")
    return {
        "git_commit": git("rev-parse", "HEAD"),
        "source_modified": bool(changes) if changes is not None else None,
        "prompt_sha256": digest({"system": SYSTEM_PROMPT, "user": USER_PROMPT}),
        "schema_sha256": digest(gemini_response_schema()),
    }


def _gemini_config(root: Path, model_override: str | None) -> tuple[str, str]:
    settings = {"GEMINI_API_KEY": "", "GEMINI_MODEL": ""}
    env_file = root / ".env"
    if env_file.is_file():
        for line in env_file.read_text(encoding="utf-8-sig").splitlines():
            name, separator, value = line.partition("=")
            if separator and name.strip() in settings:
                settings[name.strip()] = value.strip().strip("\"'")
    key = os.environ.get("GEMINI_API_KEY", settings["GEMINI_API_KEY"]).strip()
    model = (model_override or os.environ.get("GEMINI_MODEL", settings["GEMINI_MODEL"])).strip()
    missing = [name for name, value in (("GEMINI_API_KEY", key), ("GEMINI_MODEL", model)) if not value]
    if missing:
        raise ValueError(f"Thiếu {', '.join(missing)} trong môi trường hoặc .env. Chưa gửi yêu cầu Gemini.")
    return key, model


def _percentile(values: list[int], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil(pct * len(ordered)) - 1))
    return float(ordered[idx])


STOP_ERRORS = {"http_401", "http_403", "http_404", "http_429"}


def _load_previous(
    path: Path, settings: dict[str, Any], selected: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    previous = json.loads(path.read_text(encoding="utf-8"))
    meta = previous["run_metadata"]
    for key in ("provider", "requested_model", "split", "dataset_version", "prompt_version",
                "prompt_sha256", "schema_sha256"):
        if key not in meta or meta[key] != settings[key]:
            raise ValueError(f"Không thể chạy tiếp vì {key} khác lượt trước.")
    rows = previous["predictions"]
    if len(rows) > len(selected):
        raise ValueError("Lượt trước có nhiều chứng từ hơn phạm vi đã chọn.")
    for row, entry in zip(rows, selected):
        if row["doc_id"] != entry["doc_id"] or row["sha256"] != entry["sha256"]:
            raise ValueError(f"Chứng từ {entry['doc_id']} khác lượt trước.")
    return rows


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
    resume_from: Path | str | None = None,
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

    requested_model = model_override or getattr(provider, "model", None)
    if provider is None:
        if provider_name == "fixture":
            provider = FixtureProvider(
                catalog_paths=[root / "dataset" / "fixture_predictions.json"],
                strict_catalog=True,
                allow_filename_lookup=False,
                prompt_version=prompt_version,
            )
        elif provider_name == "gemini":
            api_key, requested_model = _gemini_config(root, model_override)
            provider = GeminiProvider(
                api_key=api_key,
                model=requested_model,
                prompt_version=prompt_version,
            )
        else:
            raise ValueError(f"Provider không hợp lệ: '{provider_name}'. Chọn 'fixture' hoặc 'gemini'.")

    # Verify the entire selection before the first request. Send these exact bytes.
    inputs = []
    for entry in selected:
        content = (root / entry["file_path"]).read_bytes()
        if hashlib.sha256(content).hexdigest() != entry["sha256"]:
            raise ValueError(f"SHA-256 không khớp manifest cho {entry['doc_id']}.")
        inputs.append(content)

    out_file.parent.mkdir(parents=True, exist_ok=True)
    settings = {
        **_run_versions(),
        "provider": provider_name,
        "requested_model": requested_model,
        "prompt_version": prompt_version,
        "dataset_version": manifest.get("dataset_version"),
        "split": split,
    }
    predictions: list[dict[str, Any]] = []
    interrupted = None
    if resume_from:
        predictions = _load_previous(root / resume_from, settings, selected)
        if predictions and predictions[-1].get("error_code") in STOP_ERRORS:
            interrupted = predictions.pop()
        if len(predictions) == len(selected):
            raise ValueError("Lượt trước đã xử lý đủ phạm vi này.")

    resumed_count = len(predictions)
    started_at = _utc_now()
    for entry, file_bytes in zip(selected[resumed_count:], inputs[resumed_count:]):
        result = provider.extract(
            file_bytes=file_bytes,
            mime_type=entry["mime_type"],
            filename=entry["filename"],
            sha256=entry["sha256"],
            model_override=model_override,
        )
        raw_pred_for_eval = result.data.model_dump() if result.data is not None else result.invalid_prediction
        if raw_pred_for_eval is None and result.raw_response and provider_name == "fixture":
            try:
                raw_pred_for_eval = json.loads(result.raw_response)
            except json.JSONDecodeError:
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
                "retry_usage": list(result.retry_usage),
                "model": result.model,
                "prediction": raw_pred_for_eval,
                "raw_response": result.raw_response if not result.ok else None,
            }
        )

        if interrupted:
            row = predictions[-1]
            row["attempts"] += interrupted["attempts"]
            row["latency_ms"] += interrupted["latency_ms"]
            row["previous_errors"] = [*interrupted.get("previous_errors", []), interrupted["error_code"]]
            row["retry_usage"].extend(interrupted.get("retry_usage", []))
            if interrupted.get("usage_metadata"):
                row["retry_usage"].append(interrupted["usage_metadata"])
            interrupted = None

        if provider_name == "gemini":
            print(f"{entry['doc_id']} {result.error_code or 'ok'} {result.latency_ms} ms", file=sys.stderr)
            if result.error_code in STOP_ERRORS:
                break

    completed_at = _utc_now()
    models = sorted({p["model"] for p in predictions if p["model"]})
    latencies = [p["latency_ms"] for p in predictions]
    payload = {
        "run_metadata": {
            **settings,
            "simulated": provider_name == "fixture",
            "resume_from": Path(resume_from).name if resume_from else None,
            "resumed_count": resumed_count,
            "model": models[0] if len(models) == 1 else None,
            "models": models,
            "limit": limit,
            "total_manifest_in_split": total_in_split,
            "selected_count": len(selected),
            "processed_count": len(predictions),
            "started_at": started_at,
            "completed_at": completed_at,
            "latency_summary": {
                "p50_ms": _percentile(latencies, 0.50),
                "p95_ms": _percentile(latencies, 0.95),
                "total_ms": sum(latencies),
            },
            "usage_totals": summarize_usage(predictions),
        },
        "predictions": predictions,
    }

    with out_file.open("x", encoding="utf-8") as out:
        json.dump(payload, out, indent=2, ensure_ascii=False)
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Chạy trích xuất batch độc lập với giao diện.")
    parser.add_argument("--provider", choices=["fixture", "gemini"], default="fixture")
    parser.add_argument("--split", choices=["dev", "test", "all"], default="test")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--resume-from", help="Tệp dự đoán trước đó của cùng model, prompt, schema và split.")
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
            resume_from=args.resume_from,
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
                "business_valid": sum(p["business_valid"] for p in report["predictions"]),
                "models": meta["models"],
                "latency": meta["latency_summary"],
                "usage": meta["usage_totals"],
                "errors": {p["doc_id"]: p["error_code"] for p in report["predictions"] if not p["ok"]},
            },
            ensure_ascii=False,
        )
    )
    if args.provider == "gemini" and (not ok_count or meta["processed_count"] < meta["selected_count"]):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
