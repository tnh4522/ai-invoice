"""Summarize generateContent usage and reconcile one run with its billing total."""

from decimal import Decimal
from typing import Any


def summarize_usage(predictions: list[dict[str, Any]]) -> dict[str, int]:
    totals = {
        "total_attempts": 0,
        "retries": 0,
        "documents_attempted": 0,
        "attempts_without_full_usage": 0,
        "input_tokens": 0,
        "cached_input_tokens": 0,
        "output_tokens": 0,
        "thinking_tokens": 0,
    }
    for prediction in predictions:
        attempts = prediction.get("attempts") or 0
        if not attempts:
            continue
        totals["documents_attempted"] += 1
        totals["total_attempts"] += attempts
        totals["retries"] += attempts - 1
        totals["attempts_without_full_usage"] += attempts
        # Older runs recorded just the final response, even when the API retried.
        final = prediction.get("usage_metadata") or {
            "promptTokenCount": prediction.get("input_tokens"),
            "candidatesTokenCount": prediction.get("output_tokens"),
        }
        retries = prediction.get("retry_usage", [])
        if len(retries) >= attempts:
            raise ValueError("Retry usage entries exceed the total attempt count.")
        for usage in [*retries, final]:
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
            # This pipeline sends a single document and uses no external tools.
            if usage.get("totalTokenCount", prompt + output + thinking) == prompt + output + thinking:
                totals["attempts_without_full_usage"] -= 1
    return totals


def cost_summary(
    usage: dict[str, int],
    rates: tuple[Decimal, Decimal, Decimal] | None,
    billed_usd: Decimal | None,
) -> dict[str, Any]:
    """Use separate USD per million rates for uncached input, output and cached input."""
    for amount in [*(rates or ()), billed_usd]:
        if amount is not None and (not amount.is_finite() or amount < 0):
            raise ValueError("USD amounts must be finite and non-negative.")

    count = usage["documents_attempted"]
    estimated = None
    # All-zero rates (Free tier) give a known estimate even without usage on failed requests.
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
