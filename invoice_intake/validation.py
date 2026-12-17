"""Business rule validation, Decimal monetary math, and Layer-2 duplicate key logic."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
from typing import Literal

from .schema import InvoiceExtraction

MONEY_PATTERN = re.compile(r"^(?:0|[1-9]\d{0,11})(?:\.\d{1,2})?$")
QUANTITY_PATTERN = re.compile(r"^(?:0|[1-9]\d{0,8})(?:\.\d{1,4})?$")
DATE_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")
CENT = Decimal("0.01")


@dataclass(frozen=True)
class ValidationIssue:
    """Single validation error (blocks approval) or warning (advisory for reviewer)."""

    severity: Literal["error", "warning"]
    code: str
    field: str
    message: str

    def to_dict(self) -> dict[str, str]:
        return asdict(self)


@dataclass(frozen=True)
class ValidationResult:
    """Aggregate result of running all business rules on an InvoiceExtraction."""

    issues: list[ValidationIssue]
    business_key: str | None

    @property
    def blocking_errors(self) -> list[ValidationIssue]:
        return [issue for issue in self.issues if issue.severity == "error"]

    @property
    def warnings(self) -> list[ValidationIssue]:
        return [issue for issue in self.issues if issue.severity == "warning"]

    @property
    def is_valid(self) -> bool:
        return len(self.blocking_errors) == 0

    def issues_as_dicts(self) -> list[dict[str, str]]:
        return [issue.to_dict() for issue in self.issues]


def parse_strict_money(value: str | None) -> Decimal | None:
    """Parse a non-negative monetary string (max 12 int digits, 2 fractional, no leading zeros)."""
    if value is None or not MONEY_PATTERN.fullmatch(value):
        return None
    try:
        dec = Decimal(value)
    except InvalidOperation:
        return None
    if not dec.is_finite():
        return None
    return dec.quantize(CENT)


def parse_strict_quantity(value: str | None) -> Decimal | None:
    """Parse a non-negative quantity string (max 9 int digits, 4 fractional, no leading zeros)."""
    if value is None or not QUANTITY_PATTERN.fullmatch(value):
        return None
    try:
        dec = Decimal(value)
    except InvalidOperation:
        return None
    if not dec.is_finite():
        return None
    return dec


def parse_strict_iso_date(value: str | None) -> date | None:
    """Parse an exact YYYY-MM-DD calendar date."""
    if value is None or not DATE_PATTERN.fullmatch(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _normalize_text(value: str) -> str:
    return " ".join(value.strip().split())


def compute_business_key(data: InvoiceExtraction) -> str | None:
    """Compute Layer-2 deduplication key without using total.

    Uses supplier_tax_id when available, falling back to supplier_name, combined
    with invoice_number (preserving punctuation and leading zeros), invoice year,
    and currency.
    """
    if data.invoice_number is None or not data.invoice_number.strip():
        return None
    inv_date = parse_strict_iso_date(data.invoice_date)
    if inv_date is None:
        return None
    if data.currency is None or not data.currency.strip():
        return None

    if data.supplier_tax_id is not None and data.supplier_tax_id.strip():
        supplier_part = f"tax:{_normalize_text(data.supplier_tax_id).upper()}"
    elif data.supplier_name is not None and data.supplier_name.strip():
        supplier_part = f"name:{_normalize_text(data.supplier_name).lower()}"
    else:
        return None

    inv_part = _normalize_text(data.invoice_number).upper()
    currency_part = _normalize_text(data.currency).upper()
    return f"{supplier_part}|{inv_part}|{inv_date.year}|{currency_part}"


def _validate_header_identity(
    data: InvoiceExtraction, issues: list[ValidationIssue]
) -> date | None:
    if data.document_type != "invoice":
        issues.append(
            ValidationIssue(
                severity="error",
                code="unsupported_document_type",
                field="document_type",
                message="Document type must be 'invoice' within the MVP scope.",
            )
        )

    if data.currency != "USD":
        issues.append(
            ValidationIssue(
                severity="error",
                code="unsupported_currency",
                field="currency",
                message="Currency must be 'USD' within the MVP scope.",
            )
        )

    if data.supplier_name is None or not data.supplier_name.strip():
        issues.append(
            ValidationIssue(
                severity="error",
                code="missing_supplier_name",
                field="supplier_name",
                message="Missing supplier name (supplier_name).",
            )
        )

    if data.supplier_tax_id is None or not data.supplier_tax_id.strip():
        issues.append(
            ValidationIssue(
                severity="warning",
                code="missing_supplier_tax_id",
                field="supplier_tax_id",
                message="Missing supplier tax ID (supplier_tax_id).",
            )
        )

    if data.invoice_number is None or not data.invoice_number.strip():
        issues.append(
            ValidationIssue(
                severity="error",
                code="missing_invoice_number",
                field="invoice_number",
                message="Missing invoice number (invoice_number).",
            )
        )

    inv_date: date | None = None
    if data.invoice_date is None or not data.invoice_date.strip():
        issues.append(
            ValidationIssue(
                severity="error",
                code="missing_invoice_date",
                field="invoice_date",
                message="Missing invoice date (invoice_date).",
            )
        )
    else:
        inv_date = parse_strict_iso_date(data.invoice_date)
        if inv_date is None:
            issues.append(
                ValidationIssue(
                    severity="error",
                    code="invalid_invoice_date",
                    field="invoice_date",
                    message=f"Invalid invoice date '{data.invoice_date}' (YYYY-MM-DD required).",
                )
            )

    if data.due_date is not None:
        due_dt = parse_strict_iso_date(data.due_date)
        if due_dt is None:
            issues.append(
                ValidationIssue(
                    severity="error",
                    code="invalid_due_date",
                    field="due_date",
                    message=f"Invalid due date '{data.due_date}' (YYYY-MM-DD required).",
                )
            )
        elif inv_date is not None and due_dt < inv_date:
            issues.append(
                ValidationIssue(
                    severity="warning",
                    code="due_date_before_invoice_date",
                    field="due_date",
                    message=(
                        f"Due date ({data.due_date}) is earlier than invoice date ({data.invoice_date}); "
                        "reviewer verification required."
                    ),
                )
            )

    return inv_date


def _validate_line_items(
    data: InvoiceExtraction, issues: list[ValidationIssue]
) -> tuple[Decimal | None, bool]:
    if len(data.line_items) == 0:
        issues.append(
            ValidationIssue(
                severity="error",
                code="missing_line_items",
                field="line_items",
                message="Invoice must contain at least one line item (line_items).",
            )
        )
        return None, False

    computed_subtotal = Decimal("0.00")
    all_lines_valid = True

    for idx, item in enumerate(data.line_items):
        prefix = f"line_items[{idx}]"
        if item.description is None or not item.description.strip():
            issues.append(
                ValidationIssue(
                    severity="error",
                    code="missing_line_description",
                    field=f"{prefix}.description",
                    message=f"Line {idx + 1}: missing item/service description.",
                )
            )

        qty_dec: Decimal | None = None
        if item.quantity is None:
            issues.append(
                ValidationIssue(
                    severity="error",
                    code="missing_line_quantity",
                    field=f"{prefix}.quantity",
                    message=f"Line {idx + 1}: missing quantity.",
                )
            )
            all_lines_valid = False
        else:
            qty_dec = parse_strict_quantity(item.quantity)
            if qty_dec is None:
                issues.append(
                    ValidationIssue(
                        severity="error",
                        code="invalid_line_quantity",
                        field=f"{prefix}.quantity",
                        message=(
                            f"Line {idx + 1}: invalid quantity '{item.quantity}' "
                            "(non-negative, up to 9 integer and 4 fractional digits, no leading zeros)."
                        ),
                    )
                )
                all_lines_valid = False

        unit_dec: Decimal | None = None
        if item.unit_price is None:
            issues.append(
                ValidationIssue(
                    severity="error",
                    code="missing_unit_price",
                    field=f"{prefix}.unit_price",
                    message=f"Line {idx + 1}: missing unit price (unit_price).",
                )
            )
            all_lines_valid = False
        else:
            unit_dec = parse_strict_money(item.unit_price)
            if unit_dec is None:
                issues.append(
                    ValidationIssue(
                        severity="error",
                        code="invalid_unit_price",
                        field=f"{prefix}.unit_price",
                        message=(
                            f"Line {idx + 1}: invalid unit price '{item.unit_price}' "
                            "(non-negative amount, up to 12 integer + 2 decimal digits, no currency symbols, grouping, or leading zeros)."
                        ),
                    )
                )
                all_lines_valid = False

        discount_dec = Decimal("0.00")
        discount_valid = True
        if item.line_discount is not None:
            parsed_disc = parse_strict_money(item.line_discount)
            if parsed_disc is None:
                issues.append(
                    ValidationIssue(
                        severity="error",
                        code="invalid_line_discount",
                        field=f"{prefix}.line_discount",
                        message=f"Line {idx + 1}: invalid line discount '{item.line_discount}'.",
                    )
                )
                discount_valid = False
                all_lines_valid = False
            else:
                discount_dec = parsed_disc

        line_total_dec: Decimal | None = None
        if item.line_total is None:
            issues.append(
                ValidationIssue(
                    severity="error",
                    code="missing_line_total",
                    field=f"{prefix}.line_total",
                    message=f"Line {idx + 1}: missing line total (line_total).",
                )
            )
            all_lines_valid = False
        else:
            line_total_dec = parse_strict_money(item.line_total)
            if line_total_dec is None:
                issues.append(
                    ValidationIssue(
                        severity="error",
                        code="invalid_line_total",
                        field=f"{prefix}.line_total",
                        message=f"Line {idx + 1}: invalid line total '{item.line_total}'.",
                    )
                )
                all_lines_valid = False

        if (
            qty_dec is not None
            and unit_dec is not None
            and discount_valid
            and line_total_dec is not None
        ):
            expected_line = (qty_dec * unit_dec - discount_dec).quantize(
                CENT, rounding=ROUND_HALF_UP
            )
            if expected_line < Decimal("0.00"):
                issues.append(
                    ValidationIssue(
                        severity="error",
                        code="negative_line_math",
                        field=f"{prefix}.line_discount",
                        message=(
                            f"Line {idx + 1}: discount ({discount_dec}) exceeds "
                            f"quantity × unit_price ({qty_dec * unit_dec})."
                        ),
                    )
                )
                all_lines_valid = False
            elif line_total_dec != expected_line:
                issues.append(
                    ValidationIssue(
                        severity="error",
                        code="line_total_mismatch",
                        field=f"{prefix}.line_total",
                        message=(
                            f"Line {idx + 1}: line total {line_total_dec} does not match "
                            f"ROUND_HALF_UP({qty_dec} × {unit_dec} - {discount_dec}) = {expected_line}."
                        ),
                    )
                )
                all_lines_valid = False
            else:
                computed_subtotal += line_total_dec

    return computed_subtotal, all_lines_valid


def _validate_totals(
    data: InvoiceExtraction,
    computed_subtotal: Decimal | None,
    all_lines_valid: bool,
    issues: list[ValidationIssue],
) -> None:
    subtotal_dec: Decimal | None = None
    if data.subtotal is None:
        issues.append(
            ValidationIssue(
                severity="error",
                code="missing_subtotal",
                field="subtotal",
                message="Missing subtotal.",
            )
        )
    else:
        subtotal_dec = parse_strict_money(data.subtotal)
        if subtotal_dec is None:
            issues.append(
                ValidationIssue(
                    severity="error",
                    code="invalid_subtotal",
                    field="subtotal",
                    message=f"Invalid subtotal '{data.subtotal}'.",
                )
            )

    tax_dec = Decimal("0.00")
    tax_valid = True
    if data.tax_total is not None:
        parsed_tax = parse_strict_money(data.tax_total)
        if parsed_tax is None:
            issues.append(
                ValidationIssue(
                    severity="error",
                    code="invalid_tax_total",
                    field="tax_total",
                    message=f"Invalid tax total '{data.tax_total}'.",
                )
            )
            tax_valid = False
        else:
            tax_dec = parsed_tax

    shipping_dec = Decimal("0.00")
    shipping_valid = True
    if data.shipping_total is not None:
        parsed_ship = parse_strict_money(data.shipping_total)
        if parsed_ship is None:
            issues.append(
                ValidationIssue(
                    severity="error",
                    code="invalid_shipping_total",
                    field="shipping_total",
                    message=f"Invalid shipping total '{data.shipping_total}'.",
                )
            )
            shipping_valid = False
        else:
            shipping_dec = parsed_ship

    total_dec: Decimal | None = None
    if data.total is None:
        issues.append(
            ValidationIssue(
                severity="error",
                code="missing_total",
                field="total",
                message="Missing total amount (total).",
            )
        )
    else:
        total_dec = parse_strict_money(data.total)
        if total_dec is None:
            issues.append(
                ValidationIssue(
                    severity="error",
                    code="invalid_total",
                    field="total",
                    message=f"Invalid total '{data.total}'.",
                )
            )
        elif total_dec <= Decimal("0.00"):
            issues.append(
                ValidationIssue(
                    severity="error",
                    code="non_positive_total",
                    field="total",
                    message="Total amount must be greater than 0.00.",
                )
            )

    if (
        all_lines_valid
        and computed_subtotal is not None
        and subtotal_dec is not None
        and subtotal_dec != computed_subtotal
    ):
        issues.append(
            ValidationIssue(
                severity="error",
                code="subtotal_mismatch",
                field="subtotal",
                message=(
                    f"Subtotal {subtotal_dec} does not match sum of line items ({computed_subtotal})."
                ),
            )
        )

    if subtotal_dec is not None and tax_valid and shipping_valid and total_dec is not None:
        expected_total = subtotal_dec + tax_dec + shipping_dec
        if total_dec != expected_total:
            issues.append(
                ValidationIssue(
                    severity="error",
                    code="total_mismatch",
                    field="total",
                    message=(
                        f"Total {total_dec} does not match "
                        f"subtotal ({subtotal_dec}) + tax ({tax_dec}) + shipping ({shipping_dec}) = {expected_total}."
                    ),
                )
            )


def _validate_evidence(
    data: InvoiceExtraction,
    page_count: int | None,
    issues: list[ValidationIssue],
    confidence_threshold: float | None = 0.80,
) -> None:
    if len(data.evidence) == 0:
        issues.append(
            ValidationIssue(
                severity="warning",
                code="missing_evidence",
                field="evidence",
                message="Missing source quote/location (evidence).",
            )
        )
        return

    for idx, ev in enumerate(data.evidence):
        if ev.page < 1 or (page_count is not None and ev.page > page_count):
            max_page_note = (
                f" (document only has {page_count} page{'s' if page_count != 1 else ''})"
                if page_count
                else ""
            )
            issues.append(
                ValidationIssue(
                    severity="error",
                    code="evidence_page_out_of_bounds",
                    field=f"evidence[{idx}].page",
                    message=f"Evidence page={ev.page} is out of bounds for this document{max_page_note}.",
                )
            )
        if (
            confidence_threshold is not None
            and ev.confidence is not None
            and ev.confidence < confidence_threshold
        ):
            issues.append(
                ValidationIssue(
                    severity="warning",
                    code="low_confidence_field",
                    field=ev.field,
                    message=(
                        f"Low model confidence ({ev.confidence * 100:.1f}%) for '{ev.field}' "
                        f"(threshold {confidence_threshold * 100:.0f}%); verify directly against the document."
                    ),
                )
            )


def validate_invoice(
    data: InvoiceExtraction,
    *,
    page_count: int | None = None,
    existing_approved_doc_id: str | None = None,
    confidence_threshold: float | None = 0.80,
) -> ValidationResult:
    """Validate an InvoiceExtraction against all MVP business rules."""
    issues: list[ValidationIssue] = []

    _validate_header_identity(data, issues)
    computed_subtotal, all_lines_valid = _validate_line_items(data, issues)
    _validate_totals(data, computed_subtotal, all_lines_valid, issues)
    _validate_evidence(data, page_count, issues, confidence_threshold=confidence_threshold)

    business_key = compute_business_key(data)
    if existing_approved_doc_id is not None:
        issues.append(
            ValidationIssue(
                severity="error",
                code="duplicate_business_key",
                field="invoice_number",
                message=(
                    f"Business key ({business_key}) conflicts with approved document {existing_approved_doc_id}."
                ),
            )
        )

    return ValidationResult(issues=issues, business_key=business_key)
