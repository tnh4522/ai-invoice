"""Strict Pydantic data contracts for local pure-AI invoice extraction and review."""

from __future__ import annotations

import math
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt, StrictStr, field_validator


class LineItem(BaseModel):
    """Single invoice line item under the strict MVP extraction contract."""

    model_config = ConfigDict(strict=True, extra="forbid")

    description: StrictStr | None
    quantity: StrictStr | None
    unit_price: StrictStr | None
    line_discount: StrictStr | None
    line_total: StrictStr | None


class EvidenceItem(BaseModel):
    """Document grounding (page, quote, optional normalized 0-1000 bbox & confidence)."""

    model_config = ConfigDict(strict=True, extra="forbid")

    field: StrictStr
    page: StrictInt
    quote: StrictStr
    bbox: list[StrictInt] | None = None
    confidence: float | None = None
    source: Literal["pdf_text", "ocr", "manual"] | None = None

    @field_validator("bbox")
    @classmethod
    def _validate_bbox(cls, value: list[int] | None) -> list[int] | None:
        if value is None:
            return None
        if len(value) != 4:
            raise ValueError("bbox must contain exactly 4 integers: [x0, y0, x1, y1].")
        x0, y0, x1, y1 = value
        if any(coord < 0 or coord > 1000 for coord in value):
            raise ValueError("bbox coordinates must be normalized integers in [0, 1000].")
        if x0 > x1 or y0 > y1:
            raise ValueError("bbox must satisfy x0 <= x1 and y0 <= y1.")
        return value

    @field_validator("confidence", mode="before")
    @classmethod
    def _validate_confidence(cls, value: Any) -> float | None:
        if value is None:
            return None
        # Accept JSON integer 0/1 (e.g. from JS JSON.stringify(1.0)) but reject bools and strings.
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ValueError("confidence must be a finite number in [0.0, 1.0].")
        numeric = float(value)
        if not math.isfinite(numeric) or not (0.0 <= numeric <= 1.0):
            raise ValueError("confidence must be a finite number in [0.0, 1.0].")
        return numeric


class InvoiceExtraction(BaseModel):
    """Strict structured payload returned by extraction providers and edited in review."""

    model_config = ConfigDict(strict=True, extra="forbid")

    document_type: StrictStr | None
    supplier_name: StrictStr | None
    supplier_tax_id: StrictStr | None
    invoice_number: StrictStr | None
    invoice_date: StrictStr | None
    due_date: StrictStr | None
    currency: StrictStr | None
    subtotal: StrictStr | None
    tax_total: StrictStr | None
    shipping_total: StrictStr | None
    total: StrictStr | None
    line_items: list[LineItem]
    evidence: list[EvidenceItem]


class ExtractRequest(BaseModel):
    """Request body for triggering extraction or retry."""

    model_config = ConfigDict(strict=True, extra="forbid")

    expected_revision: StrictInt | None = None
    provider: StrictStr | None = None
    model: StrictStr | None = None
    ocr_mode: Literal["auto", "force"] | None = None
    actor: StrictStr = "reviewer"


class ReviewRequest(BaseModel):
    """Request body for saving human edits with optimistic concurrency and reason."""

    model_config = ConfigDict(strict=True, extra="forbid")

    expected_revision: StrictInt
    reason: StrictStr
    data: InvoiceExtraction
    actor: StrictStr = "reviewer"


class ApproveRequest(BaseModel):
    """Request body for approving reviewed invoice data."""

    model_config = ConfigDict(strict=True, extra="forbid")

    expected_revision: StrictInt
    confirmed: StrictBool
    reason: StrictStr | None = None
    actor: StrictStr = "reviewer"


class RejectRequest(BaseModel):
    """Request body for rejecting a document with an audit reason."""

    model_config = ConfigDict(strict=True, extra="forbid")

    expected_revision: StrictInt
    reason: StrictStr
    actor: StrictStr = "reviewer"


class RecoverRequest(BaseModel):
    """Request body for recovering a stuck processing attempt."""

    model_config = ConfigDict(strict=True, extra="forbid")

    expected_revision: StrictInt
    reason: StrictStr = "Recover interrupted extraction attempt"
    actor: StrictStr = "reviewer"


class ExportRequest(BaseModel):
    """Request body for creating or replaying a local mock ERP draft."""

    model_config = ConfigDict(strict=True, extra="forbid")

    expected_revision: StrictInt | None = None
    actor: StrictStr = "reviewer"


def contract_json_schema() -> dict[str, Any]:
    """Return the canonical JSON Schema dict for InvoiceExtraction (used for schema hashing)."""
    return InvoiceExtraction.model_json_schema()
