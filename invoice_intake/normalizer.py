"""Deterministic normalization and InvoiceExtraction assembly (strictly NO back-calculation)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import re
from typing import Any, Literal

from .labels import (
    BOTTOM_OF_DOC_ENTITIES,
    ENTITY_TO_HEADER_FIELD,
    ENTITY_TO_LINE_FIELD,
    HEADER_ENTITIES,
    LINE_ENTITIES,
    TOP_OF_DOC_ENTITIES,
)
from .schema import EvidenceItem, InvoiceExtraction, LineItem
from .validation import CENT, parse_strict_iso_date, parse_strict_money, parse_strict_quantity

_NULL_TOKENS = frozenset({"-", "–", "—", "--", "n/a", "na", "none", "null", "nil", ""})
_CURRENCY_ALIASES: dict[str, str] = {
    "USD": "USD",
    "US$": "USD",
    "U.S.$": "USD",
    "US DOLLAR": "USD",
    "US DOLLARS": "USD",
    "$": "USD",
    "EUR": "EUR",
    "€": "EUR",
    "GBP": "GBP",
    "£": "GBP",
    "VND": "VND",
    "₫": "VND",
    "CAD": "CAD",
    "AUD": "AUD",
    "JPY": "JPY",
    "¥": "JPY",
    "CHF": "CHF",
}
_MONEY_EXTRACT_RE = re.compile(r"(?<![A-Za-z0-9.])(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,2}))?(?!\d)")
_QTY_EXTRACT_RE = re.compile(r"^(\d{1,3}(?:,\d{3})+|\d+)(?:\.(\d{1,4}))?")
_ISO_DATE_RE = re.compile(r"^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$")
_SLASH_DATE_RE = re.compile(r"^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})$")
_INV_LABEL_PREFIX_RE = re.compile(
    r"^(?:invoice\s*(?:no\.?|num(?:ber)?|id|#)|inv\.?\s*(?:no\.?|#)|bill\s*(?:no\.?|#)|ref\.?\s*(?:no\.?|#)?)\s*[:#]?\s+",
    re.IGNORECASE,
)
_TAX_LABEL_PREFIX_RE = re.compile(
    r"^(?:(?:supplier|seller|vendor|federal|buyer|customer)\s+)?(?:tax\s*(?:id|no\.?|num(?:ber)?)|vat\s*(?:id|no\.?)?|ein|tin|gst)\s*[:#]\s*",
    re.IGNORECASE,
)
_DATE_LABEL_PREFIX_RE = re.compile(
    r"^(?:invoice\s*date|issue\s*date|issued|bill\s*date|date\s*issued|billing\s*date|due\s*date|payment\s*due|pay\s*by|due\s*by|date)\s*[:]\s*",
    re.IGNORECASE,
)
_MONTH_DATE_FORMATS = (
    "%b %d, %Y",
    "%b %d %Y",
    "%B %d, %Y",
    "%B %d %Y",
    "%d %b %Y",
    "%d %b, %Y",
    "%d %B %Y",
    "%d %B, %Y",
    "%d-%b-%Y",
    "%d-%B-%Y",
    "%b. %d, %Y",
    "%b. %d %Y",
)


@dataclass(frozen=True)
class PredictedSpan:
    """Single contiguous entity span predicted by a KIE model."""

    entity: str
    text: str
    page: int
    bbox: tuple[int, int, int, int]
    confidence: float
    source: Literal["pdf_text", "ocr", "manual"]
    row_id: int | None = None
    word_indices: tuple[int, ...] = ()

    @property
    def y_center(self) -> float:
        return (self.bbox[1] + self.bbox[3]) * 0.5

    @property
    def x_center(self) -> float:
        return (self.bbox[0] + self.bbox[2]) * 0.5

    @property
    def height(self) -> int:
        return max(1, self.bbox[3] - self.bbox[1])


def union_bbox(boxes: list[tuple[int, int, int, int]]) -> tuple[int, int, int, int]:
    """Compute the tight enclosing [x0, y0, x1, y1] bounding box across one or more boxes."""
    if not boxes:
        return (0, 0, 0, 0)
    return (
        min(b[0] for b in boxes),
        min(b[1] for b in boxes),
        max(b[2] for b in boxes),
        max(b[3] for b in boxes),
    )


def normalize_text(raw: str | None) -> str | None:
    if raw is None:
        return None
    cleaned = " ".join(raw.strip().split())
    return cleaned if cleaned else None


def normalize_invoice_number(raw: str | None) -> str | None:
    """Trim whitespace and accidental label prefix while preserving leading zeros & punctuation."""
    cleaned = normalize_text(raw)
    if cleaned is None or cleaned.lower() in _NULL_TOKENS:
        return None
    stripped = _INV_LABEL_PREFIX_RE.sub("", cleaned).strip()
    if stripped.startswith("#") and len(stripped) > 1:
        stripped = stripped[1:].strip()
    return stripped or cleaned


def normalize_tax_id(raw: str | None) -> str | None:
    cleaned = normalize_text(raw)
    if cleaned is None or cleaned.lower() in _NULL_TOKENS:
        return None
    stripped = _TAX_LABEL_PREFIX_RE.sub("", cleaned).strip()
    return stripped or cleaned


def normalize_currency(raw: str | None) -> str | None:
    cleaned = normalize_text(raw)
    if cleaned is None or cleaned.lower() in _NULL_TOKENS:
        return None
    upper = cleaned.upper().strip(".,:;()[]")
    if upper in _CURRENCY_ALIASES:
        return _CURRENCY_ALIASES[upper]
    # Check embedded explicit codes such as "Total USD"
    for token in re.split(r"\s+", upper):
        tok = token.strip(".,:;()[]")
        if tok in _CURRENCY_ALIASES and tok != "$":
            return _CURRENCY_ALIASES[tok]
    if re.fullmatch(r"[A-Z]{3}", upper):
        return upper
    if "$" in upper:
        return "USD"
    return None


def _detect_explicit_currency_from_quote(quote: str) -> str | None:
    upper = quote.upper()
    if re.search(r"\bUSD\b", upper) or "US$" in upper or "U.S.$" in upper:
        return "USD"
    for code in ("EUR", "GBP", "CAD", "AUD", "VND", "JPY", "CHF"):
        if re.search(rf"\b{code}\b", upper):
            return code
    return None


def normalize_money(raw: str | None, *, treat_dash_as_null: bool = True) -> str | None:
    """Normalize a positive monetary string without currency symbols or thousands separators.

    Returns None when absent, dashed, negative, or unparseable (never back-calculates).
    """
    cleaned = normalize_text(raw)
    if cleaned is None:
        return None
    if treat_dash_as_null and cleaned.lower() in _NULL_TOKENS:
        return None
    # Reject explicit negative values such as "-10.00" or "(10.00)".
    compact = cleaned.replace(" ", "")
    if re.search(r"(?:^|[$€£¥])-|\(\d", compact):
        return None

    # Strip leading label words/currency symbols while keeping numeric text.
    matches = list(_MONEY_EXTRACT_RE.finditer(cleaned))
    if not matches:
        return None
    match = matches[-1]
    int_part = match.group(1).replace(",", "").lstrip("0") or "0"
    frac_part = match.group(2)
    candidate = f"{int_part}.{frac_part}" if frac_part is not None else int_part
    try:
        dec = Decimal(candidate)
    except InvalidOperation:
        return None
    if not dec.is_finite() or dec < 0:
        return None
    formatted = f"{dec.quantize(CENT, rounding=ROUND_HALF_UP):.2f}"
    return formatted if parse_strict_money(formatted) is not None else None


def normalize_quantity(raw: str | None) -> str | None:
    """Normalize a non-negative quantity string (up to 4 fractional digits)."""
    cleaned = normalize_text(raw)
    if cleaned is None or cleaned.lower() in _NULL_TOKENS:
        return None
    if cleaned.startswith("-"):
        return None
    match = _QTY_EXTRACT_RE.match(cleaned)
    if not match:
        return None
    int_part = match.group(1).replace(",", "").lstrip("0") or "0"
    frac_part = match.group(2)
    if frac_part is not None:
        candidate = f"{int_part}.{frac_part}"
    else:
        candidate = int_part
    if parse_strict_quantity(candidate) is None:
        return None
    return candidate


def normalize_date(raw: str | None) -> str | None:
    """Normalize strictly unambiguous dates to YYYY-MM-DD; return None if ambiguous or invalid."""
    cleaned = normalize_text(raw)
    if cleaned is None or cleaned.lower() in _NULL_TOKENS:
        return None
    cleaned = _DATE_LABEL_PREFIX_RE.sub("", cleaned).strip().rstrip(".,;")
    if not cleaned:
        return None

    # Remove ordinal suffixes like "1st", "2nd", "3rd", "14th".
    no_ord = re.sub(r"\b(\d{1,2})(?:st|nd|rd|th)\b", r"\1", cleaned, flags=re.IGNORECASE)

    iso_match = _ISO_DATE_RE.fullmatch(no_ord)
    if iso_match:
        year, month, day = map(int, iso_match.groups())
        try:
            iso = date(year, month, day).isoformat()
            return iso if parse_strict_iso_date(iso) is not None else None
        except ValueError:
            return None

    for fmt in _MONTH_DATE_FORMATS:
        try:
            return datetime.strptime(no_ord, fmt).date().isoformat()
        except ValueError:
            continue

    # Numeric DD/MM/YYYY or MM/DD/YYYY: accept ONLY when strictly unambiguous (one part > 12).
    slash_match = _SLASH_DATE_RE.fullmatch(no_ord)
    if slash_match:
        a, b, year = map(int, slash_match.groups())
        if a > 12 and 1 <= b <= 12:
            try:
                return date(year, b, a).isoformat()
            except ValueError:
                return None
        if b > 12 and 1 <= a <= 12:
            try:
                return date(year, a, b).isoformat()
            except ValueError:
                return None
        if a == b and 1 <= a <= 12:
            try:
                return date(year, a, b).isoformat()
            except ValueError:
                return None
        return None

    return None


def normalize_entity_value(entity: str, raw: str | None) -> str | None:
    if entity == "SUPPLIER_NAME":
        return normalize_text(raw)
    if entity == "SUPPLIER_TAX_ID":
        return normalize_tax_id(raw)
    if entity == "INVOICE_NUMBER":
        return normalize_invoice_number(raw)
    if entity in ("INVOICE_DATE", "DUE_DATE"):
        return normalize_date(raw)
    if entity == "CURRENCY":
        return normalize_currency(raw)
    if entity in ("SUBTOTAL", "TAX_TOTAL", "SHIPPING_TOTAL", "TOTAL", "LINE_UNIT_PRICE", "LINE_DISCOUNT", "LINE_TOTAL"):
        return normalize_money(raw, treat_dash_as_null=True)
    if entity == "LINE_DESC":
        return normalize_text(raw)
    if entity == "LINE_QTY":
        return normalize_quantity(raw)
    return normalize_text(raw)


def group_line_spans_geometric(spans: list[PredictedSpan]) -> list[list[PredictedSpan]]:
    """Baseline geometric Y-center row clustering with at most one non-desc cell per row.

    Numeric columns are clustered into rows first so normal rows with tight line spacing are
    never swallowed as wrapped descriptions; only orphan LINE_DESC spans without same-line
    numeric cells attach as wrapped continuations to the row immediately above.
    """
    line_spans = [s for s in spans if s.entity in LINE_ENTITIES]
    if not line_spans:
        return []

    anchors = sorted(
        [s for s in line_spans if s.entity != "LINE_DESC"],
        key=lambda s: (s.page, s.y_center, s.bbox[0]),
    )
    descs = sorted(
        [s for s in line_spans if s.entity == "LINE_DESC"],
        key=lambda s: (s.page, s.y_center, s.bbox[0]),
    )

    rows: list[list[PredictedSpan]] = []
    for span in anchors:
        best_row_idx: int | None = None
        best_dist = float("inf")
        for r_idx, row in enumerate(rows):
            if row[0].page != span.page:
                continue
            if any(item.entity == span.entity for item in row):
                continue
            avg_y = sum(item.y_center for item in row) / len(row)
            avg_h = sum(item.height for item in row) / len(row)
            tol = max(10.0, 0.85 * avg_h)
            dist = abs(span.y_center - avg_y)
            if dist <= tol and dist < best_dist:
                best_dist = dist
                best_row_idx = r_idx
        if best_row_idx is not None:
            rows[best_row_idx].append(span)
        else:
            rows.append([span])

    for span in descs:
        # 1. Prefer a row at the same Y-level that does not yet have a description.
        best_row_idx = None
        best_dist = float("inf")
        for r_idx, row in enumerate(rows):
            if row[0].page != span.page:
                continue
            if any(item.entity == "LINE_DESC" for item in row):
                continue
            avg_y = sum(item.y_center for item in row) / len(row)
            avg_h = sum(item.height for item in row) / len(row)
            tol = max(10.0, 0.85 * avg_h)
            dist = abs(span.y_center - avg_y)
            if dist <= tol and dist < best_dist:
                best_dist = dist
                best_row_idx = r_idx
        if best_row_idx is not None:
            rows[best_row_idx].append(span)
            continue

        # 2. Otherwise attach as a wrapped continuation just below an existing description row.
        best_wrap_idx: int | None = None
        best_gap = float("inf")
        for r_idx, row in enumerate(rows):
            if row[0].page != span.page:
                continue
            desc_items = [item for item in row if item.entity == "LINE_DESC"]
            if not desc_items:
                continue
            avg_h = sum(item.height for item in desc_items) / len(desc_items)
            desc_bottom = max(item.bbox[3] for item in desc_items)
            vertical_gap = span.bbox[1] - desc_bottom
            if -2.0 <= vertical_gap <= max(14.0, 1.3 * avg_h) and vertical_gap < best_gap:
                best_gap = vertical_gap
                best_wrap_idx = r_idx
        if best_wrap_idx is not None:
            rows[best_wrap_idx].append(span)
        else:
            rows.append([span])

    rows.sort(key=lambda r: (r[0].page, min(item.bbox[1] for item in r)))
    return rows


def group_line_spans(spans: list[PredictedSpan]) -> list[list[PredictedSpan]]:
    """Group LINE_* spans using predicted row_id if provided, else geometric Y-clustering."""
    line_spans = [s for s in spans if s.entity in LINE_ENTITIES]
    if not line_spans:
        return []
    if all(s.row_id is not None for s in line_spans):
        buckets: dict[int, list[PredictedSpan]] = {}
        for span in line_spans:
            assert span.row_id is not None
            buckets.setdefault(span.row_id, []).append(span)
        ordered = list(buckets.values())
        ordered.sort(key=lambda r: (min(s.page for s in r), min(s.bbox[1] for s in r)))
        return ordered
    return group_line_spans_geometric(line_spans)


def _select_header_span(entity: str, candidates: list[PredictedSpan], page_count: int) -> PredictedSpan | None:
    if not candidates:
        return None
    if len(candidates) == 1:
        return candidates[0]

    def score(span: PredictedSpan) -> tuple[int, float]:
        normalized = normalize_entity_value(entity, span.text)
        valid_bonus = 1 if normalized is not None else 0
        pos_bias = 0.0
        if page_count > 1:
            frac = (span.page - 1) / max(1, page_count - 1)
            if entity in TOP_OF_DOC_ENTITIES:
                pos_bias = 0.08 * (1.0 - frac)
            elif entity in BOTTOM_OF_DOC_ENTITIES:
                pos_bias = 0.08 * frac
        return (valid_bonus, span.confidence + pos_bias)

    return max(candidates, key=score)


def assemble_extraction(
    *,
    spans: list[PredictedSpan],
    document_type: str | None = "invoice",
    document_type_confidence: float | None = None,
    page_count: int = 1,
    all_page_quotes: list[tuple[int, str]] | None = None,
) -> tuple[InvoiceExtraction, dict[str, float]]:
    """Convert predicted BIO2 entity spans + document_type into strict InvoiceExtraction.

    Returns (InvoiceExtraction, field_confidences) mapping field paths to calibrated scores.
    Strictly preserves missing fields as None and never back-calculates totals.
    """
    header_values: dict[str, str | None] = {ENTITY_TO_HEADER_FIELD[e]: None for e in HEADER_ENTITIES}
    header_values["document_type"] = document_type
    field_confidences: dict[str, float] = {}
    evidence: list[EvidenceItem] = []

    if document_type_confidence is not None:
        field_confidences["document_type"] = round(float(document_type_confidence), 4)

    by_entity: dict[str, list[PredictedSpan]] = {}
    for span in spans:
        by_entity.setdefault(span.entity, []).append(span)

    for entity in HEADER_ENTITIES:
        field = ENTITY_TO_HEADER_FIELD[entity]
        chosen = _select_header_span(entity, by_entity.get(entity, []), page_count=page_count)
        if chosen is None:
            continue
        value = normalize_entity_value(entity, chosen.text)
        header_values[field] = value
        conf = round(max(0.0, min(1.0, float(chosen.confidence))), 4)
        field_confidences[field] = conf
        evidence.append(
            EvidenceItem(
                field=field,
                page=max(1, int(chosen.page)),
                quote=chosen.text.strip(),
                bbox=[int(c) for c in chosen.bbox],
                confidence=conf,
                source=chosen.source,
            )
        )

    # Fallback for currency only when an explicit 3-letter ISO code appears in a total/subtotal quote.
    if header_values["currency"] is None:
        for ev in evidence:
            if ev.field in ("total", "subtotal", "tax_total", "shipping_total"):
                detected = _detect_explicit_currency_from_quote(ev.quote)
                if detected:
                    header_values["currency"] = detected
                    field_confidences["currency"] = ev.confidence or 0.5
                    evidence.append(
                        EvidenceItem(
                            field="currency",
                            page=ev.page,
                            quote=ev.quote,
                            bbox=ev.bbox,
                            confidence=ev.confidence,
                            source=ev.source,
                        )
                    )
                    break

    grouped_rows = group_line_spans(spans)
    candidate_rows: list[
        tuple[dict[str, str | None], list[tuple[str, str, int, tuple[int, int, int, int], float, str, bool]]]
    ] = []
    for row_spans in grouped_rows:
        row_data: dict[str, str | None] = {ENTITY_TO_LINE_FIELD[e]: None for e in LINE_ENTITIES}
        row_cells: list[tuple[str, str, int, tuple[int, int, int, int], float, str, bool]] = []
        row_by_entity: dict[str, list[PredictedSpan]] = {}
        for span in row_spans:
            row_by_entity.setdefault(span.entity, []).append(span)

        for entity in LINE_ENTITIES:
            cell_field = ENTITY_TO_LINE_FIELD[entity]
            cell_spans = row_by_entity.get(entity, [])
            if not cell_spans:
                continue
            cell_spans.sort(key=lambda s: (s.page, s.bbox[1], s.bbox[0]))
            if entity == "LINE_DESC":
                merged_text = " ".join(s.text.strip() for s in cell_spans if s.text.strip())
                merged_conf = sum(s.confidence for s in cell_spans) / len(cell_spans)
                merged_box = union_bbox([s.bbox for s in cell_spans])
                page = cell_spans[0].page
                source = cell_spans[0].source
            else:
                best = max(cell_spans, key=lambda s: s.confidence)
                merged_text = best.text.strip()
                merged_conf = best.confidence
                merged_box = best.bbox
                page = best.page
                source = best.source

            value = normalize_entity_value(entity, merged_text)
            row_data[cell_field] = value
            conf = round(max(0.0, min(1.0, float(merged_conf))), 4)
            include_ev = value is not None or entity != "LINE_DISCOUNT"
            row_cells.append((cell_field, merged_text, max(1, int(page)), merged_box, conf, source, include_ev))

        if any(v is not None for v in row_data.values()):
            candidate_rows.append((row_data, row_cells))

    # Discard orphan description-only rows (e.g., page footers/disclaimers mistagged as LINE_DESC)
    # whenever at least one candidate row contains a numeric line-item column.
    def _has_numeric_cell(row_dict: dict[str, str | None]) -> bool:
        return any(
            row_dict.get(k) is not None
            for k in ("quantity", "unit_price", "line_discount", "line_total")
        )

    if any(_has_numeric_cell(rd) for rd, _ in candidate_rows):
        candidate_rows = [(rd, rc) for rd, rc in candidate_rows if _has_numeric_cell(rd)]

    line_items: list[LineItem] = []
    for row_idx, (row_data, row_cells) in enumerate(candidate_rows):
        line_items.append(LineItem(**row_data))
        for cell_field, merged_text, page, merged_box, conf, source, include_ev in row_cells:
            path = f"line_items[{row_idx}].{cell_field}"
            field_confidences[path] = conf
            if include_ev:
                evidence.append(
                    EvidenceItem(
                        field=path,
                        page=page,
                        quote=merged_text,
                        bbox=[int(c) for c in merged_box],
                        confidence=conf,
                        source=source,
                    )
                )

    # Optional: if all_page_quotes provided and document_type had no evidence, keep clean.
    _ = all_page_quotes

    extraction = InvoiceExtraction(
        **header_values,
        line_items=line_items,
        evidence=evidence,
    )
    return extraction, field_confidences


def decode_bio_tags_to_spans(
    tokens: list[Any],
    tag_ids: list[int],
    confidences: list[float],
    page: int,
    id2label: dict[int, str],
    row_ids: list[int | None] | None = None,
) -> list[PredictedSpan]:
    """Decode word-level BIO2 tag IDs into contiguous PredictedSpan objects."""
    spans: list[PredictedSpan] = []
    cur_entity: str | None = None
    cur_indices: list[int] = []

    def flush() -> None:
        nonlocal cur_entity, cur_indices
        if cur_entity is None or not cur_indices:
            cur_entity = None
            cur_indices = []
            return
        words = [tokens[i] for i in cur_indices]
        text = " ".join(w.text for w in words).strip()
        if text:
            box = union_bbox([w.bbox for w in words])
            avg_conf = sum(float(confidences[i]) for i in cur_indices) / len(cur_indices)
            span_row_id: int | None = None
            if row_ids is not None:
                assigned = [row_ids[i] for i in cur_indices if row_ids[i] is not None]
                if assigned:
                    span_row_id = assigned[0]
            spans.append(
                PredictedSpan(
                    entity=cur_entity,
                    text=text,
                    page=page,
                    bbox=box,
                    confidence=max(0.0, min(1.0, avg_conf)),
                    source=words[0].source,
                    row_id=span_row_id,
                    word_indices=tuple(cur_indices),
                )
            )
        cur_entity = None
        cur_indices = []

    for idx, (tok, tag_id) in enumerate(zip(tokens, tag_ids)):
        _ = tok
        tag = id2label.get(int(tag_id), "O")
        if tag == "O" or "-" not in tag:
            flush()
            continue
        prefix, entity = tag.split("-", 1)
        if prefix == "B" or entity != cur_entity:
            flush()
            cur_entity = entity
            cur_indices = [idx]
        else:
            cur_indices.append(idx)
    flush()
    return spans
