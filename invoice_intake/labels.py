"""Single-source-of-truth label taxonomy for invoice KIE models (BIO2 + document types)."""

from __future__ import annotations

HEADER_ENTITIES: tuple[str, ...] = (
    "SUPPLIER_NAME",
    "SUPPLIER_TAX_ID",
    "INVOICE_NUMBER",
    "INVOICE_DATE",
    "DUE_DATE",
    "CURRENCY",
    "SUBTOTAL",
    "TAX_TOTAL",
    "SHIPPING_TOTAL",
    "TOTAL",
)

LINE_ENTITIES: tuple[str, ...] = (
    "LINE_DESC",
    "LINE_QTY",
    "LINE_UNIT_PRICE",
    "LINE_DISCOUNT",
    "LINE_TOTAL",
)

ALL_ENTITIES: tuple[str, ...] = HEADER_ENTITIES + LINE_ENTITIES

ENTITY_TO_HEADER_FIELD: dict[str, str] = {
    "SUPPLIER_NAME": "supplier_name",
    "SUPPLIER_TAX_ID": "supplier_tax_id",
    "INVOICE_NUMBER": "invoice_number",
    "INVOICE_DATE": "invoice_date",
    "DUE_DATE": "due_date",
    "CURRENCY": "currency",
    "SUBTOTAL": "subtotal",
    "TAX_TOTAL": "tax_total",
    "SHIPPING_TOTAL": "shipping_total",
    "TOTAL": "total",
}

ENTITY_TO_LINE_FIELD: dict[str, str] = {
    "LINE_DESC": "description",
    "LINE_QTY": "quantity",
    "LINE_UNIT_PRICE": "unit_price",
    "LINE_DISCOUNT": "line_discount",
    "LINE_TOTAL": "line_total",
}

BIO_LABELS: tuple[str, ...] = ("O",) + tuple(
    tag for entity in ALL_ENTITIES for tag in (f"B-{entity}", f"I-{entity}")
)
LABEL2ID: dict[str, int] = {label: idx for idx, label in enumerate(BIO_LABELS)}
ID2LABEL: dict[int, str] = {idx: label for idx, label in enumerate(BIO_LABELS)}
ENTITY2ID: dict[str, int] = {entity: idx for idx, entity in enumerate(ALL_ENTITIES)}
NUM_BIO_LABELS: int = len(BIO_LABELS)  # 1 + 15 * 2 = 31

DOCUMENT_TYPES: tuple[str, ...] = ("invoice", "credit_note", "other")
DOCTYPE2ID: dict[str, int] = {name: idx for idx, name in enumerate(DOCUMENT_TYPES)}
ID2DOCTYPE: dict[int, str] = {idx: name for idx, name in enumerate(DOCUMENT_TYPES)}
NUM_DOCUMENT_TYPES: int = len(DOCUMENT_TYPES)

# Multi-page preference: entities normally read near the start vs end of an invoice.
TOP_OF_DOC_ENTITIES: frozenset[str] = frozenset(
    {"SUPPLIER_NAME", "SUPPLIER_TAX_ID", "INVOICE_NUMBER", "INVOICE_DATE", "DUE_DATE"}
)
BOTTOM_OF_DOC_ENTITIES: frozenset[str] = frozenset(
    {"SUBTOTAL", "TAX_TOTAL", "SHIPPING_TOTAL", "TOTAL"}
)


def split_bio_tag(tag: str) -> tuple[str, str | None]:
    """Split a BIO2 tag into (prefix, entity_name) where prefix is 'O', 'B', or 'I'."""
    if tag == "O" or "-" not in tag:
        return "O", None
    prefix, entity = tag.split("-", 1)
    return prefix, entity


def build_label_mask(annotated_entities: set[str] | list[str] | tuple[str, ...]) -> list[bool]:
    """Return a boolean mask of length NUM_BIO_LABELS indicating supervised BIO tags."""
    allowed = set(annotated_entities)
    mask = [True]  # 'O' is always active (masked loss handles unlabeled entities)
    for entity in ALL_ENTITIES:
        active = entity in allowed
        mask.extend((active, active))
    return mask
