"""Strict Pydantic schemas and Gemini structured output schema contract."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, StrictBool, StrictInt, StrictStr


class LineItem(BaseModel):
    """Single invoice line item under the strict MVP extraction contract."""

    model_config = ConfigDict(strict=True, extra="forbid")

    description: StrictStr | None
    quantity: StrictStr | None
    unit_price: StrictStr | None
    line_discount: StrictStr | None
    line_total: StrictStr | None


class EvidenceItem(BaseModel):
    """Model-proposed page and text quote supporting an extracted field."""

    model_config = ConfigDict(strict=True, extra="forbid")

    field: StrictStr
    page: StrictInt
    quote: StrictStr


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
    confirmed: StrictBool = True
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


def gemini_response_schema() -> dict[str, Any]:
    """Return a Gemini generateContent OpenAPI 3.0 responseSchema matching InvoiceExtraction."""
    return {
        "type": "OBJECT",
        "properties": {
            "document_type": {
                "type": "STRING",
                "nullable": True,
                "description": "Document classification, e.g. 'invoice' or 'credit_note'.",
            },
            "supplier_name": {
                "type": "STRING",
                "nullable": True,
                "description": "Seller / vendor legal or trading name (not buyer).",
            },
            "supplier_tax_id": {
                "type": "STRING",
                "nullable": True,
                "description": "Seller tax ID / VAT / TIN if printed, else null.",
            },
            "invoice_number": {
                "type": "STRING",
                "nullable": True,
                "description": "Exact invoice identifier preserving punctuation and leading zeros.",
            },
            "invoice_date": {
                "type": "STRING",
                "nullable": True,
                "description": "Invoice issue date in YYYY-MM-DD format if unambiguous, else null.",
            },
            "due_date": {
                "type": "STRING",
                "nullable": True,
                "description": "Payment due date in YYYY-MM-DD format if unambiguous, else null.",
            },
            "currency": {
                "type": "STRING",
                "nullable": True,
                "description": "3-letter currency code such as 'USD' if unambiguous, else null.",
            },
            "subtotal": {
                "type": "STRING",
                "nullable": True,
                "description": "Subtotal string without currency symbols or thousands separators.",
            },
            "tax_total": {
                "type": "STRING",
                "nullable": True,
                "description": "Tax total string without symbols/commas, or null if absent.",
            },
            "shipping_total": {
                "type": "STRING",
                "nullable": True,
                "description": "Shipping total string without symbols/commas, or null if absent.",
            },
            "total": {
                "type": "STRING",
                "nullable": True,
                "description": "Grand total string without currency symbols or thousands separators.",
            },
            "line_items": {
                "type": "ARRAY",
                "description": "Line items in the exact order printed on the document.",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "description": {"type": "STRING", "nullable": True},
                        "quantity": {"type": "STRING", "nullable": True},
                        "unit_price": {"type": "STRING", "nullable": True},
                        "line_discount": {
                            "type": "STRING",
                            "nullable": True,
                            "description": "Total discount for the entire line (not per unit), or null if absent.",
                        },
                        "line_total": {"type": "STRING", "nullable": True},
                    },
                    "required": [
                        "description",
                        "quantity",
                        "unit_price",
                        "line_discount",
                        "line_total",
                    ],
                    "propertyOrdering": [
                        "description",
                        "quantity",
                        "unit_price",
                        "line_discount",
                        "line_total",
                    ],
                },
            },
            "evidence": {
                "type": "ARRAY",
                "description": "Supporting quotes and 1-based page numbers from the source document.",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "field": {"type": "STRING"},
                        "page": {"type": "INTEGER"},
                        "quote": {"type": "STRING"},
                    },
                    "required": ["field", "page", "quote"],
                    "propertyOrdering": ["field", "page", "quote"],
                },
            },
        },
        "required": [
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
            "line_items",
            "evidence",
        ],
        "propertyOrdering": [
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
            "line_items",
            "evidence",
        ],
    }
