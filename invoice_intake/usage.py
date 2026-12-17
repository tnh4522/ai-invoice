"""Runtime telemetry summarization (local AI + read-only compatibility for archived Gemini runs)."""

from __future__ import annotations

from decimal import Decimal
import math
from typing import Any


def _percentile(values: list[int | float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(float(v) for v in values)
    idx = max(0, min(len(ordered) - 1, math.ceil(pct * len(ordered)) - 1))
    return round(ordered[idx], 2)


def summarize_usage(predictions: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize attempts, token/word counts, and optional stage latencies across batch rows."""
    totals: dict[str, Any] = {
        "total_attempts": 0,
        "retries": 0,
        "documents_attempted": 0,
        "attempts_without_full_usage": 0,
        "input_tokens": 0,
        "cached_input_tokens": 0,
        "output_tokens": 0,
        "thinking_tokens": 0,
        "total_word_tokens": 0,
    }
    stage_ingest: list[int] = []
    stage_infer: list[int] = []
    stage_post: list[int] = []
    ocr_pages = 0
    pdf_text_pages = 0

    for prediction in predictions:
        attempts = prediction.get("attempts") or 0
        if not attempts:
            continue
        totals["documents_attempted"] += 1
        totals["total_attempts"] += attempts
        totals["retries"] += attempts - 1

        meta = prediction.get("usage_metadata")
        is_local = isinstance(meta, dict) and (
            meta.get("engine") == "onnxruntime" or "stage_latency_ms" in meta
        )
        if is_local:
            assert isinstance(meta, dict)
            word_count = int(meta.get("total_word_tokens") or prediction.get("input_tokens") or 0)
            totals["total_word_tokens"] += word_count
            totals["input_tokens"] += word_count
            totals["output_tokens"] += int(prediction.get("output_tokens") or 0)
            stages = meta.get("stage_latency_ms") or {}
            if isinstance(stages.get("ingestion"), (int, float)):
                stage_ingest.append(int(stages["ingestion"]))
            if isinstance(stages.get("inference"), (int, float)):
                stage_infer.append(int(stages["inference"]))
            if isinstance(stages.get("postprocess"), (int, float)):
                stage_post.append(int(stages["postprocess"]))
            for src in meta.get("page_sources") or []:
                if src == "ocr":
                    ocr_pages += 1
                elif src == "pdf_text":
                    pdf_text_pages += 1
            continue

        # Backward-compatible token accounting for archived LLM runs.
        totals["attempts_without_full_usage"] += attempts
        final = meta or {
            "promptTokenCount": prediction.get("input_tokens"),
            "candidatesTokenCount": prediction.get("output_tokens"),
        }
        retries = prediction.get("retry_usage", [])
        if len(retries) >= attempts:
            raise ValueError("Retry usage entries exceed the total attempt count.")
        for usage in [*retries, final]:
            if not isinstance(usage, dict):
                continue
            prompt = usage.get("promptTokenCount")
            output = usage.get("candidatesTokenCount")
            cached = usage.get("cachedContentTokenCount", 0)
            thinking = usage.get("thoughtsTokenCount", 0)
            counts = [prompt, output, cached, thinking]
            if any(n is not None and (type(n) is not int or n < 0) for n in counts):
                raise ValueError("Invalid token count.")
            totals["input_tokens"] += prompt or 0
            totals["output_tokens"] += output or 0
            totals["cached_input_tokens"] += cached or 0
            totals["thinking_tokens"] += thinking or 0
            if None in counts or cached > prompt:
                continue
            if usage.get("totalTokenCount", prompt + output + thinking) == prompt + output + thinking:
                totals["attempts_without_full_usage"] -= 1

    if stage_ingest or stage_infer or stage_post:
        totals["stage_latency_ms"] = {
            "ingestion_p50": _percentile(stage_ingest, 0.50),
            "ingestion_p95": _percentile(stage_ingest, 0.95),
            "inference_p50": _percentile(stage_infer, 0.50),
            "inference_p95": _percentile(stage_infer, 0.95),
            "postprocess_p50": _percentile(stage_post, 0.50),
            "postprocess_p95": _percentile(stage_post, 0.95),
        }
        totals["pages_by_source"] = {"pdf_text": pdf_text_pages, "ocr": ocr_pages}

    return totals


def cost_summary(
    usage: dict[str, Any],
    rates: tuple[Decimal, Decimal, Decimal] | None,
    billed_usd: Decimal | None,
) -> dict[str, Any]:
    """Compute cost summary (always $0 for offline local AI; preserved for archived API reports)."""
    for amount in [*(rates or ()), billed_usd]:
        if amount is not None and (not amount.is_finite() or amount < 0):
            raise ValueError("USD amounts must be finite and non-negative.")

    count = int(usage.get("documents_attempted") or 0)
    if rates is None and billed_usd is None and usage.get("total_word_tokens", 0) > 0:
        return {
            "currency": "USD",
            "mode": "offline_local",
            "documents_attempted": count,
            "estimated": {"total": "0.00", "per_invoice": "0.000000"},
            "billed": None,
        }

    estimated = None
    if rates and count and (not any(rates) or usage["attempts_without_full_usage"] == 0):
        input_rate, output_rate, cached_rate = rates
        cached = usage["cached_input_tokens"]
        estimated = (
            (usage["input_tokens"] - cached) * input_rate
            + cached * cached_rate
            + (usage["output_tokens"] + usage["thinking_tokens"]) * output_rate
        ) / 1_000_000

    def amounts(total: Decimal | None) -> dict[str, str] | None:
        if total is None or not count:
            return None
        return {"total": format(total, "f"), "per_invoice": format(total / count, ".10f")}

    return {
        "currency": "USD",
        "documents_attempted": count,
        "rates_per_million": dict(zip(("input", "output", "cached_input"), map(str, rates))) if rates else None,
        "estimated": amounts(estimated),
        "billed": amounts(billed_usd),
    }
