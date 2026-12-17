"""Offline batch extraction runner independent of the web UI (fixture & local_ai)."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
from typing import Any

from .config import load_local_ai_config, resolve_default_model_dir
from .provider import ExtractionProvider, FixtureProvider, LocalAIProvider, PIPELINE_VERSION
from .schema import contract_json_schema
from .usage import summarize_usage
from .validation import validate_invoice


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds")


def _run_versions(pipeline_version: str = PIPELINE_VERSION) -> dict[str, Any]:
    def digest(content: Any) -> str:
        encoded = json.dumps(content, sort_keys=True, separators=(",", ":")).encode()
        return hashlib.sha256(encoded).hexdigest()

    def git(*args: str) -> str | None:
        try:
            return subprocess.check_output(
                ["git", *args],
                cwd=Path(__file__).resolve().parent,
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=5,
            ).strip()
        except (OSError, subprocess.SubprocessError):
            return None

    changes = git("status", "--porcelain", "--", ".")
    return {
        "git_commit": git("rev-parse", "HEAD"),
        "source_modified": bool(changes) if changes is not None else None,
        "pipeline_version": pipeline_version,
        "schema_sha256": digest(contract_json_schema()),
    }


def _percentile(values: list[int], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    idx = max(0, min(len(ordered) - 1, math.ceil(pct * len(ordered)) - 1))
    return float(ordered[idx])


def _load_previous(
    path: Path,
    settings: dict[str, Any],
    selected: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    previous = json.loads(path.read_text(encoding="utf-8"))
    meta = previous["run_metadata"]
    for key in ("provider", "requested_model", "split", "dataset_version", "schema_sha256", "ocr_mode"):
        if meta.get(key) != settings.get(key):
            raise ValueError(f"Cannot resume because {key} differs from the previous run.")
    rows = previous["predictions"]
    if len(rows) > len(selected):
        raise ValueError("Previous run contains more documents than the selected scope.")
    for row, entry in zip(rows, selected):
        if row["doc_id"] != entry["doc_id"] or row["sha256"] != entry["sha256"]:
            raise ValueError(f"Document {entry['doc_id']} differs from the previous run.")
    return rows


def run_batch(
    *,
    provider_name: str,
    split: str,
    output_path: Path | str,
    manifest_path: Path | str | None = None,
    limit: int | None = None,
    model_override: str | None = None,
    model_dir: Path | str | None = None,
    ocr_mode: str = "auto",
    onnx_file: str | None = None,
    disable_row_head: bool = False,
    pipeline_version: str = PIPELINE_VERSION,
    provider: ExtractionProvider | None = None,
    root_dir: Path | str | None = None,
    resume_from: Path | str | None = None,
    verbose: bool = False,
) -> dict[str, Any]:
    """Run offline extraction across a dataset split and write a non-overwriting prediction file."""
    root = Path(root_dir) if root_dir else Path(__file__).resolve().parent.parent
    resolved_manifest = Path(manifest_path) if manifest_path else root / "dataset" / "manifest.json"
    if not resolved_manifest.is_absolute():
        resolved_manifest = root / resolved_manifest
    out_file = Path(output_path)
    if not out_file.is_absolute():
        out_file = root / out_file

    if out_file.exists():
        raise FileExistsError(
            f"Output file '{out_file}' already exists. Batch will not overwrite existing files; choose a different filename."
        )

    manifest = json.loads(resolved_manifest.read_text(encoding="utf-8"))
    all_docs: list[dict[str, Any]] = manifest["documents"]
    selected = list(all_docs) if split == "all" else [d for d in all_docs if d["split"] == split]
    if not selected:
        raise ValueError(f"No documents found for split '{split}'.")

    total_in_split = len(selected)
    if limit is not None:
        if limit < 1:
            raise ValueError("--limit must be >= 1.")
        selected = selected[:limit]

    effective_ocr_mode = ocr_mode.strip().lower()
    if effective_ocr_mode not in ("auto", "force"):
        raise ValueError(f"Invalid ocr_mode '{ocr_mode}'. Choose 'auto' or 'force'.")

    if provider is None:
        if provider_name == "fixture":
            provider = FixtureProvider(
                catalog_paths=[root / "dataset" / "fixture_predictions.json"],
                strict_catalog=True,
                allow_filename_lookup=False,
                prompt_version=pipeline_version,
            )
        elif provider_name == "local_ai":
            cfg = load_local_ai_config(
                root,
                model_dir_override=model_dir,
                ocr_mode_override=effective_ocr_mode,
            )
            resolved_dir = resolve_default_model_dir(cfg)
            if resolved_dir is None or not resolved_dir.is_dir():
                raise ValueError(
                    "No local AI model directory found. Pass --model-dir or set LOCAL_AI_MODEL_DIR."
                )
            from .inference_runtime import load_onnx_runner

            def _loader(path: Path | str) -> Any:
                return load_onnx_runner(
                    path,
                    onnx_file_override=onnx_file,
                    use_row_head_override=(False if disable_row_head else None),
                )

            provider = LocalAIProvider(
                model_dir=resolved_dir,
                models_root=cfg.models_root,
                ocr_mode=effective_ocr_mode,
                pipeline_version=pipeline_version,
                runner_loader=_loader,
            )
        else:
            raise ValueError(f"Invalid provider: '{provider_name}'. Choose 'fixture' or 'local_ai'.")

    requested_model = model_override or getattr(provider, "model", None)

    # Verify the entire selection before the first extraction.
    inputs: list[bytes] = []
    manifest_dir = resolved_manifest.parent
    for entry in selected:
        raw_fpath = Path(entry["file_path"])
        if raw_fpath.is_absolute():
            fpath = raw_fpath
        else:
            fpath = root / raw_fpath
            if not fpath.is_file() and (manifest_dir / raw_fpath).is_file():
                fpath = manifest_dir / raw_fpath
        content = fpath.read_bytes()
        if entry.get("sha256") and hashlib.sha256(content).hexdigest() != entry["sha256"]:
            raise ValueError(f"SHA-256 mismatch against manifest for {entry['doc_id']}.")
        inputs.append(content)

    out_file.parent.mkdir(parents=True, exist_ok=True)
    settings = {
        **_run_versions(pipeline_version),
        "provider": provider_name,
        "requested_model": requested_model,
        "ocr_mode": effective_ocr_mode if provider_name == "local_ai" else None,
        "dataset_version": manifest.get("dataset_version"),
        "split": split,
    }
    predictions: list[dict[str, Any]] = []
    if resume_from:
        resume_path = Path(resume_from)
        if not resume_path.is_absolute():
            resume_path = root / resume_path
        predictions = _load_previous(resume_path, settings, selected)

    pending = [i for i in range(len(selected)) if i >= len(predictions) or not predictions[i].get("ok")]
    if not pending:
        raise ValueError("Previous run already completed this scope.")

    resumed_count = len(selected) - len(pending)
    started_at = _utc_now()

    for index in pending:
        entry, file_bytes = selected[index], inputs[index]
        result = provider.extract(
            file_bytes=file_bytes,
            mime_type=entry["mime_type"],
            filename=entry["filename"],
            sha256=entry.get("sha256") or hashlib.sha256(file_bytes).hexdigest(),
            model_override=model_override,
            ocr_mode=effective_ocr_mode if provider_name == "local_ai" else None,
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

        row = {
            "doc_id": entry["doc_id"],
            "split": entry["split"],
            "layout_id": entry.get("layout_id", "unknown"),
            "file_path": entry["file_path"],
            "sha256": entry.get("sha256"),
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

        if index < len(predictions):
            interrupted = predictions[index]
            row["attempts"] += interrupted["attempts"]
            row["latency_ms"] += interrupted["latency_ms"]
            row["previous_errors"] = [*interrupted.get("previous_errors", []), interrupted["error_code"]]
            predictions[index] = row
        else:
            predictions.append(row)

        if verbose:
            print(f"{entry['doc_id']} {result.error_code or 'ok'} {result.latency_ms} ms", file=sys.stderr)

    completed_at = _utc_now()
    models = sorted({p["model"] for p in predictions if p["model"]})
    latencies = [p["latency_ms"] for p in predictions if isinstance(p.get("latency_ms"), int)]
    total_ms = sum(latencies)
    throughput = round((len(predictions) * 1000.0 / total_ms), 3) if total_ms > 0 else None

    model_card = None
    if isinstance(provider, LocalAIProvider) and provider.model_dir is not None:
        card_file = provider.model_dir / "model_card.json"
        if card_file.is_file():
            try:
                model_card = json.loads(card_file.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                model_card = None

    payload = {
        "run_metadata": {
            **settings,
            "simulated": provider_name == "fixture",
            "resume_from": Path(resume_from).name if resume_from else None,
            "resumed_count": resumed_count,
            "model": models[0] if len(models) == 1 else None,
            "models": models,
            "model_card": model_card,
            "limit": limit,
            "total_manifest_in_split": total_in_split,
            "selected_count": len(selected),
            "processed_count": len(predictions),
            "started_at": started_at,
            "completed_at": completed_at,
            "latency_summary": {
                "p50_ms": _percentile(latencies, 0.50),
                "p95_ms": _percentile(latencies, 0.95),
                "total_ms": total_ms,
                "docs_per_sec": throughput,
            },
            "usage_totals": summarize_usage(predictions),
        },
        "predictions": predictions,
    }

    with out_file.open("x", encoding="utf-8") as out:
        json.dump(payload, out, indent=2, ensure_ascii=False)
    return payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run offline batch extraction independently of the web UI.")
    parser.add_argument("--provider", choices=["fixture", "local_ai"], default="fixture")
    parser.add_argument("--split", type=str, default="test")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--resume-from", help="Previous predictions file with matching model, schema, and split.")
    parser.add_argument("--model", type=str, default=None, help="Optional model ID/directory override.")
    parser.add_argument("--model-dir", type=str, default=None, help="Path to exported ONNX model directory.")
    parser.add_argument("--ocr-mode", choices=["auto", "force"], default="auto")
    parser.add_argument("--force-ocr", action="store_true", help="Alias for --ocr-mode force.")
    parser.add_argument("--onnx-file", type=str, default=None, help="Optional ONNX weight override (e.g. model_int8.onnx).")
    parser.add_argument("--disable-row-head", action="store_true", help="Ablation: disable Biaffine row_head.onnx and use geometric grouping.")
    parser.add_argument("--manifest", type=str, default=None)
    parser.add_argument("--output", type=str, required=True)
    parser.add_argument("--verbose", action="store_true")
    args = parser.parse_args(argv)

    ocr_mode = "force" if args.force_ocr else args.ocr_mode
    try:
        report = run_batch(
            provider_name=args.provider,
            split=args.split,
            output_path=args.output,
            manifest_path=args.manifest,
            limit=args.limit,
            resume_from=args.resume_from,
            model_override=args.model,
            model_dir=args.model_dir,
            ocr_mode=ocr_mode,
            onnx_file=args.onnx_file,
            disable_row_head=args.disable_row_head,
            verbose=args.verbose,
        )
    except Exception as exc:
        print(f"Batch error: {exc}", file=sys.stderr)
        return 1

    meta = report["run_metadata"]
    ok_count = sum(1 for p in report["predictions"] if p["ok"])
    print(
        json.dumps(
            {
                "output": args.output,
                "provider": meta["provider"],
                "ocr_mode": meta["ocr_mode"],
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
    if args.provider == "local_ai" and ok_count < meta["selected_count"]:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
