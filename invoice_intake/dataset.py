"""Deterministic synthetic dataset & demo invoice generator (ReportLab PDF + Pillow PNG)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP
import hashlib
import json
from pathlib import Path
import random
from typing import Any

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

from .schema import InvoiceExtraction
from .validation import CENT, validate_invoice

DATASET_VERSION = "synthetic-v1.0"

DEV_SUPPLIERS = [
    ("Apex Industrial Supply Co.", "TAX-DEV-101", "742 Evergreen Way, Austin, TX 78701"),
    ("Bluewater Logistics LLC", "TAX-DEV-102", "180 Harbor Blvd, Seattle, WA 98101"),
    ("Cedar Grove Stationery", "TAX-DEV-103", "45 Maple Ridge Rd, Denver, CO 80202"),
    ("Delta Precision Hardware", "TAX-DEV-104", "901 Foundry Ave, Cleveland, OH 44114"),
    ("Eastgate Cloud Services", None, "310 Market St, Raleigh, NC 27601"),
    ("Falcon Packaging Group", "TAX-DEV-106", "512 Freight Pkwy, Memphis, TN 38118"),
    ("Granite Office Furnishings", "TAX-DEV-107", "220 Quarry Ln, Portland, OR 97204"),
    ("Harborview Janitorial Supply", None, "88 Pier Rd, Tampa, FL 33602"),
    ("Ironworks Safety Gear Inc.", "TAX-DEV-109", "604 Steel Mill Dr, Pittsburgh, PA 15219"),
]

TEST_SUPPLIERS = [
    ("Kestrel Office Systems", "TAX-TEST-201", "115 Kestrel Pkwy, Phoenix, AZ 85004"),
    ("Northwind Packaging Ltd", "TAX-TEST-202", "808 Gale Ave, Minneapolis, MN 55401"),
    ("Silverpine Catering Supply", None, "39 Pinecrest Ct, Boise, ID 83702"),
    ("Veridian Tech Components", "TAX-TEST-204", "410 Silicon Ct, San Jose, CA 95110"),
    ("Westbrook Facility Depot", "TAX-TEST-205", "92 Brookside Dr, Omaha, NE 68102"),
]

BUYERS = [
    ("Horizon Retail Operations LLC", "500 Commerce Plaza, Suite 400, Chicago, IL 60606"),
    ("Metro Works Procurement", "1200 Union Square, Dallas, TX 75201"),
]

CATALOG_ITEMS = [
    ("Thermal Label Roll 4x6 (Case)", ["1", "2", "3", "4", "1.5"]),
    ("Heavy Duty Packing Tape", ["2", "4", "5", "6", "2.5"]),
    ("A4 Recycled Copy Paper Box", ["1", "2", "3", "5"]),
    ("Ergonomic Desk Lamp LED", ["1", "2", "3"]),
    ("USB-C Docking Adapter", ["1", "2", "4"]),
    ("Industrial Nitrile Gloves (100ct)", ["2", "3", "5", "2.25"]),
    ("Corrugated Shipping Cartons", ["10", "15", "20", "1.5"]),
    ("Laser Toner Cartridge Black", ["1", "2", "3"]),
    ("Stainless Cable Ties Pack", ["3", "4", "6", "0.5"]),
    ("Warehouse Barcode Scanner", ["1", "2"]),
    ("Microfiber Cleaning Cloths", ["4", "6", "8", "1.25"]),
    ("Anti-Fatigue Floor Mat", ["1", "2", "3"]),
]

UNIT_PRICES = [
    "10.03",
    "14.50",
    "15.01",
    "19.99",
    "24.75",
    "32.40",
    "45.00",
    "58.25",
    "75.00",
    "89.50",
    "112.00",
]


@dataclass(frozen=True)
class InvoiceSpec:
    doc_id: str
    split: str
    layout_id: str
    fmt: str  # "pdf" or "png"
    filename: str
    buyer_name: str
    buyer_address: str
    supplier_address: str
    date_display_style: str  # "iso" or "month_name"
    gold: dict[str, Any]


def _fmt_money(dec: Decimal) -> str:
    return f"{dec.quantize(CENT, rounding=ROUND_HALF_UP):.2f}"


def _format_display_date(iso_str: str, style: str) -> str:
    dt = date.fromisoformat(iso_str)
    if style == "month_name":
        return dt.strftime("%b %d, %Y")
    return iso_str


def _load_pil_fonts() -> tuple[Any, Any, Any, Any]:
    font_dir = Path("C:/Windows/Fonts")
    candidates = {
        "regular": [font_dir / "arial.ttf", Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")],
        "bold": [font_dir / "arialbd.ttf", Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")],
        "mono": [font_dir / "consola.ttf", Path("/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf")],
        "mono_bold": [font_dir / "consolab.ttf", Path("/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf")],
    }

    def pick(paths: list[Path], size: int) -> Any:
        for p in paths:
            if p.exists():
                return ImageFont.truetype(str(p), size=size)
        return ImageFont.load_default()

    return (
        pick(candidates["regular"], 22),
        pick(candidates["bold"], 24),
        pick(candidates["bold"], 34),
        pick(candidates["mono"], 20),
    )


def _render_pdf_invoice(spec: InvoiceSpec, out_path: Path) -> None:
    g = spec.gold
    c = canvas.Canvas(str(out_path), pagesize=letter)
    width, height = letter

    layout = spec.layout_id
    accent = {
        "classic": colors.HexColor("#1e3a8a"),
        "banded": colors.HexColor("#0f766e"),
        "compact": colors.HexColor("#334155"),
        "receipt": colors.HexColor("#111827"),
    }.get(layout, colors.HexColor("#1e3a8a"))

    c.setTitle(f"Invoice {g['invoice_number']}")

    if layout == "banded":
        c.setFillColor(accent)
        c.rect(0, height - 92, width, 92, fill=1, stroke=0)
        c.setFillColor(colors.white)
        c.setFont("Helvetica-Bold", 19)
        c.drawString(42, height - 42, g["supplier_name"])
        c.setFont("Helvetica", 9.5)
        c.drawString(42, height - 58, spec.supplier_address)
        if g["supplier_tax_id"]:
            c.drawString(42, height - 72, f"Tax ID: {g['supplier_tax_id']}")
        c.setFont("Helvetica-Bold", 20)
        c.drawRightString(width - 42, height - 45, "PURCHASE INVOICE")
        c.setFillColor(colors.black)
        y = height - 118
    elif layout == "receipt":
        c.setStrokeColor(accent)
        c.setLineWidth(1.5)
        c.rect(48, 56, width - 96, height - 96, fill=0, stroke=1)
        c.setFont("Courier-Bold", 16)
        c.drawCentredString(width / 2, height - 68, g["supplier_name"])
        c.setFont("Courier", 9.5)
        c.drawCentredString(width / 2, height - 84, spec.supplier_address)
        if g["supplier_tax_id"]:
            c.drawCentredString(width / 2, height - 98, f"TAX ID: {g['supplier_tax_id']}")
        c.line(64, height - 112, width - 64, height - 112)
        c.setFont("Courier-Bold", 12)
        c.drawString(64, height - 130, "INVOICE RECEIPT")
        y = height - 150
    else:
        c.setFillColor(accent)
        c.setFont("Helvetica-Bold", 18 if layout == "classic" else 15)
        c.drawString(42, height - 50, g["supplier_name"])
        c.setFillColor(colors.black)
        c.setFont("Helvetica", 9.5)
        c.drawString(42, height - 66, spec.supplier_address)
        if g["supplier_tax_id"]:
            c.drawString(42, height - 80, f"Supplier Tax ID: {g['supplier_tax_id']}")
        c.setFillColor(accent)
        c.setFont("Helvetica-Bold", 20 if layout == "classic" else 16)
        c.drawRightString(width - 42, height - 52, "INVOICE")
        c.setFillColor(colors.black)
        c.setStrokeColor(accent)
        c.setLineWidth(1.2)
        c.line(42, height - 94, width - 42, height - 94)
        y = height - 116

    left_x = 64 if layout == "receipt" else 42
    right_x = width - (64 if layout == "receipt" else 42)
    body_font = "Courier" if layout == "receipt" else "Helvetica"
    bold_font = "Courier-Bold" if layout == "receipt" else "Helvetica-Bold"

    c.setFont(bold_font, 10)
    c.drawString(left_x, y, "Bill To (Buyer):")
    c.setFont(body_font, 9.5)
    c.drawString(left_x, y - 14, spec.buyer_name)
    c.drawString(left_x, y - 27, spec.buyer_address)

    inv_date_text = _format_display_date(g["invoice_date"], spec.date_display_style)
    c.setFont(bold_font, 10)
    c.drawRightString(right_x - 130, y, "Invoice #:")
    c.drawRightString(right_x - 130, y - 15, "Invoice Date:")
    if g["due_date"]:
        c.drawRightString(right_x - 130, y - 30, "Due Date:")
    c.drawRightString(right_x - 130, y - 45, "Currency:")

    c.setFont(body_font, 10)
    c.drawRightString(right_x, y, g["invoice_number"])
    c.drawRightString(right_x, y - 15, inv_date_text)
    if g["due_date"]:
        c.drawRightString(right_x, y - 30, _format_display_date(g["due_date"], spec.date_display_style))
    c.drawRightString(right_x, y - 45, g["currency"])

    table_y = y - 75
    c.setFillColor(accent)
    c.rect(left_x, table_y - 4, right_x - left_x, 20, fill=1, stroke=0)
    c.setFillColor(colors.white)
    c.setFont(bold_font, 9.5)
    c.drawString(left_x + 6, table_y + 2, "Description")
    c.drawRightString(right_x - 245, table_y + 2, "Qty")
    c.drawRightString(right_x - 165, table_y + 2, "Unit Price")
    c.drawRightString(right_x - 90, table_y + 2, "Discount")
    c.drawRightString(right_x - 6, table_y + 2, "Line Total")

    c.setFillColor(colors.black)
    row_y = table_y - 22
    row_step = 20 if layout == "compact" else 24

    for idx, item in enumerate(g["line_items"]):
        if layout == "banded" and idx % 2 == 1:
            c.setFillColor(colors.HexColor("#f1f5f9"))
            c.rect(left_x, row_y - 6, right_x - left_x, row_step - 2, fill=1, stroke=0)
            c.setFillColor(colors.black)
        c.setFont(body_font, 9.5)
        c.drawString(left_x + 6, row_y, item["description"][:42])
        c.drawRightString(right_x - 245, row_y, item["quantity"])
        c.drawRightString(right_x - 165, row_y, f"${item['unit_price']}")
        disc_txt = f"${item['line_discount']}" if item["line_discount"] is not None else "-"
        c.drawRightString(right_x - 90, row_y, disc_txt)
        c.drawRightString(right_x - 6, row_y, f"${item['line_total']}")
        row_y -= row_step

    c.setStrokeColor(colors.HexColor("#cbd5e1"))
    c.line(left_x, row_y + 6, right_x, row_y + 6)

    totals_y = row_y - 16
    c.setFont(body_font, 10)
    c.drawRightString(right_x - 110, totals_y, "Subtotal:")
    c.drawRightString(right_x - 6, totals_y, f"USD {g['subtotal']}")
    totals_y -= 17

    if g["tax_total"] is not None:
        c.drawRightString(right_x - 110, totals_y, "Tax:")
        c.drawRightString(right_x - 6, totals_y, f"USD {g['tax_total']}")
        totals_y -= 17

    if g["shipping_total"] is not None:
        c.drawRightString(right_x - 110, totals_y, "Shipping:")
        c.drawRightString(right_x - 6, totals_y, f"USD {g['shipping_total']}")
        totals_y -= 17

    c.setFont(bold_font, 12)
    c.drawRightString(right_x - 110, totals_y - 4, "Total:")
    c.drawRightString(right_x - 6, totals_y - 4, f"Total USD {g['total']}")

    c.setFont(body_font, 8.5)
    c.setFillColor(colors.HexColor("#64748b"))
    c.drawString(left_x, 76, "Synthetic test invoice generated for AI Invoice Intake & Review.")
    c.showPage()
    c.save()


def _render_png_invoice(spec: InvoiceSpec, out_path: Path) -> None:
    g = spec.gold
    width, height = 1240, 1680
    img = Image.new("RGB", (width, height), color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    f_reg, f_bold, f_title, f_mono = _load_pil_fonts()

    accent = {
        "classic": (30, 58, 138),
        "banded": (15, 118, 110),
        "compact": (51, 65, 85),
        "receipt": (17, 24, 39),
    }.get(spec.layout_id, (30, 58, 138))

    if spec.layout_id == "banded":
        draw.rectangle([0, 0, width, 185], fill=accent)
        draw.text((64, 40), g["supplier_name"], fill=(255, 255, 255), font=f_title)
        draw.text((64, 92), spec.supplier_address, fill=(226, 232, 240), font=f_reg)
        if g["supplier_tax_id"]:
            draw.text((64, 126), f"Tax ID: {g['supplier_tax_id']}", fill=(226, 232, 240), font=f_reg)
        draw.text((880, 55), "INVOICE", fill=(255, 255, 255), font=f_title)
        y = 225
    else:
        if spec.layout_id == "receipt":
            draw.rectangle([48, 48, width - 48, height - 48], outline=accent, width=4)
        draw.text((64, 56), g["supplier_name"], fill=accent, font=f_title)
        draw.text((64, 108), spec.supplier_address, fill=(51, 65, 85), font=f_reg)
        if g["supplier_tax_id"]:
            draw.text((64, 140), f"Supplier Tax ID: {g['supplier_tax_id']}", fill=(51, 65, 85), font=f_reg)
        draw.text((920, 56), "INVOICE", fill=accent, font=f_title)
        draw.line([64, 190, width - 64, 190], fill=accent, width=3)
        y = 220

    draw.text((64, y), "Bill To (Buyer):", fill=(15, 23, 42), font=f_bold)
    draw.text((64, y + 34), spec.buyer_name, fill=(30, 41, 59), font=f_reg)
    draw.text((64, y + 66), spec.buyer_address, fill=(71, 85, 105), font=f_reg)

    meta_x_lbl = 700
    meta_x_val = 920
    draw.text((meta_x_lbl, y), "Invoice #:", fill=(15, 23, 42), font=f_bold)
    draw.text((meta_x_val, y), g["invoice_number"], fill=(15, 23, 42), font=f_mono)

    draw.text((meta_x_lbl, y + 36), "Invoice Date:", fill=(15, 23, 42), font=f_bold)
    draw.text(
        (meta_x_val, y + 36),
        _format_display_date(g["invoice_date"], spec.date_display_style),
        fill=(15, 23, 42),
        font=f_mono,
    )

    if g["due_date"]:
        draw.text((meta_x_lbl, y + 72), "Due Date:", fill=(15, 23, 42), font=f_bold)
        draw.text(
            (meta_x_val, y + 72),
            _format_display_date(g["due_date"], spec.date_display_style),
            fill=(15, 23, 42),
            font=f_mono,
        )

    draw.text((meta_x_lbl, y + 108), "Currency:", fill=(15, 23, 42), font=f_bold)
    draw.text((meta_x_val, y + 108), g["currency"], fill=(15, 23, 42), font=f_mono)

    ty = y + 175
    draw.rectangle([64, ty, width - 64, ty + 48], fill=accent)
    draw.text((80, ty + 10), "Description", fill=(255, 255, 255), font=f_bold)
    draw.text((620, ty + 10), "Qty", fill=(255, 255, 255), font=f_bold)
    draw.text((735, ty + 10), "Unit Price", fill=(255, 255, 255), font=f_bold)
    draw.text((905, ty + 10), "Discount", fill=(255, 255, 255), font=f_bold)
    draw.text((1045, ty + 10), "Total", fill=(255, 255, 255), font=f_bold)

    ry = ty + 68
    for idx, item in enumerate(g["line_items"]):
        if spec.layout_id == "banded" and idx % 2 == 1:
            draw.rectangle([64, ry - 8, width - 64, ry + 36], fill=(241, 245, 249))
        draw.text((80, ry), item["description"][:38], fill=(15, 23, 42), font=f_reg)
        draw.text((620, ry), item["quantity"], fill=(15, 23, 42), font=f_mono)
        draw.text((735, ry), f"${item['unit_price']}", fill=(15, 23, 42), font=f_mono)
        disc_txt = f"${item['line_discount']}" if item["line_discount"] is not None else "-"
        draw.text((905, ry), disc_txt, fill=(15, 23, 42), font=f_mono)
        draw.text((1045, ry), f"${item['line_total']}", fill=(15, 23, 42), font=f_mono)
        ry += 52

    draw.line([64, ry + 10, width - 64, ry + 10], fill=(203, 213, 225), width=2)
    sy = ry + 36

    draw.text((820, sy), "Subtotal:", fill=(51, 65, 85), font=f_bold)
    draw.text((1015, sy), f"USD {g['subtotal']}", fill=(15, 23, 42), font=f_mono)
    sy += 40

    if g["tax_total"] is not None:
        draw.text((820, sy), "Tax:", fill=(51, 65, 85), font=f_bold)
        draw.text((1015, sy), f"USD {g['tax_total']}", fill=(15, 23, 42), font=f_mono)
        sy += 40

    if g["shipping_total"] is not None:
        draw.text((820, sy), "Shipping:", fill=(51, 65, 85), font=f_bold)
        draw.text((1015, sy), f"USD {g['shipping_total']}", fill=(15, 23, 42), font=f_mono)
        sy += 40

    draw.line([810, sy + 4, width - 64, sy + 4], fill=accent, width=3)
    draw.text((820, sy + 18), "Total:", fill=accent, font=f_title)
    draw.text((965, sy + 24), f"Total USD {g['total']}", fill=accent, font=f_bold)

    draw.text(
        (64, height - 100),
        "Synthetic invoice image for AI Invoice Intake & Review.",
        fill=(100, 116, 139),
        font=f_reg,
    )
    img.save(out_path, format="PNG")


def _build_invoice_spec(
    *,
    rng: random.Random,
    doc_id: str,
    split: str,
    layout_id: str,
    fmt: str,
    supplier_pool: list[tuple[str, str | None, str]],
    index: int,
) -> InvoiceSpec:
    supplier_name, supplier_tax_id, supplier_addr = supplier_pool[index % len(supplier_pool)]
    buyer_name, buyer_addr = BUYERS[index % len(BUYERS)]

    inv_year = 2026
    base_dt = date(inv_year, 10, 1) + timedelta(days=(index * 3) % 55)
    has_due_date = (index % 7) != 4
    due_dt = (base_dt + timedelta(days=30)) if has_due_date else None

    prefix = "INV" if split == "dev" else "RC"
    inv_num = f"{prefix}-00{100 + index}"
    if index % 5 == 0:
        inv_num = f"00{100 + index}-A"

    line_count = (index % 3) + 2  # 2 to 4 items
    chosen_items = rng.sample(CATALOG_ITEMS, k=line_count)
    line_items: list[dict[str, Any]] = []
    subtotal_dec = Decimal("0.00")

    for li_idx, (desc, qty_choices) in enumerate(chosen_items):
        qty_str = qty_choices[(index + li_idx) % len(qty_choices)]
        unit_str = UNIT_PRICES[(index * 3 + li_idx) % len(UNIT_PRICES)]

        # Intentionally include half-cent ROUND_HALF_UP case periodically
        if index % 6 == 2 and li_idx == 0:
            qty_str = "1.5"
            unit_str = "10.03"

        qty_dec = Decimal(qty_str)
        unit_dec = Decimal(unit_str)
        gross = qty_dec * unit_dec

        if (index + li_idx) % 4 == 1:
            disc_dec = Decimal("5.00") if gross > Decimal("20.00") else Decimal("0.00")
            disc_str: str | None = _fmt_money(disc_dec)
        elif (index + li_idx) % 4 == 2:
            disc_dec = Decimal("0.00")
            disc_str = "0.00"
        else:
            disc_dec = Decimal("0.00")
            disc_str = None

        line_total_dec = (gross - disc_dec).quantize(CENT, rounding=ROUND_HALF_UP)
        subtotal_dec += line_total_dec
        line_items.append(
            {
                "description": desc,
                "quantity": qty_str,
                "unit_price": unit_str,
                "line_discount": disc_str,
                "line_total": _fmt_money(line_total_dec),
            }
        )

    tax_dec = (subtotal_dec * Decimal("0.08")).quantize(CENT, rounding=ROUND_HALF_UP)
    tax_str: str | None = _fmt_money(tax_dec) if index % 9 != 8 else None
    if tax_str is None:
        tax_dec = Decimal("0.00")

    if index % 3 == 0:
        ship_dec = Decimal("12.50")
        ship_str: str | None = "12.50"
    elif index % 3 == 1:
        ship_dec = Decimal("0.00")
        ship_str = "0.00"
    else:
        ship_dec = Decimal("0.00")
        ship_str = None

    total_dec = subtotal_dec + tax_dec + ship_dec
    total_str = _fmt_money(total_dec)
    subtotal_str = _fmt_money(subtotal_dec)

    gold = {
        "document_type": "invoice",
        "supplier_name": supplier_name,
        "supplier_tax_id": supplier_tax_id,
        "invoice_number": inv_num,
        "invoice_date": base_dt.isoformat(),
        "due_date": due_dt.isoformat() if due_dt else None,
        "currency": "USD",
        "subtotal": subtotal_str,
        "tax_total": tax_str,
        "shipping_total": ship_str,
        "total": total_str,
        "line_items": line_items,
        "evidence": [
            {"field": "invoice_number", "page": 1, "quote": inv_num},
            {"field": "total", "page": 1, "quote": f"Total USD {total_str}"},
        ],
    }

    # Verify gold conforms strictly to InvoiceExtraction + business rules
    parsed = InvoiceExtraction.model_validate(gold)
    val = validate_invoice(parsed, page_count=1)
    assert val.is_valid, f"Gold record {doc_id} failed validation: {val.issues_as_dicts()}"

    return InvoiceSpec(
        doc_id=doc_id,
        split=split,
        layout_id=layout_id,
        fmt=fmt,
        filename=f"{doc_id}.{fmt}",
        buyer_name=buyer_name,
        buyer_address=buyer_addr,
        supplier_address=supplier_addr,
        date_display_style="month_name" if index % 2 == 1 else "iso",
        gold=gold,
    )


def _make_dev_fixture_entry(doc_id: str, idx: int, gold: dict[str, Any]) -> dict[str, Any]:
    pred = json.loads(json.dumps(gold))

    # Intentional defects across dev fixtures to exercise workflow, schema check, and evaluator:
    if idx == 4:
        # Schema failure: JSON number instead of string
        pred["total"] = float(pred["total"])
        return {"model": "fixture-sim-v1", "prediction": pred}
    if idx == 19:
        # Schema failure: extra unexpected field
        pred["extra_note"] = "unexpected field"
        return {"model": "fixture-sim-v1", "prediction": pred}
    if idx == 8:
        # 0.01 USD off on total
        pred["total"] = _fmt_money(Decimal(pred["total"]) + Decimal("0.01"))
    elif idx == 14:
        # Null hallucination on due_date (gold has due_date=None at index%7==4)
        pred["due_date"] = "2026-12-15"
    elif idx == 23:
        # Wrong supplier name while totals stay balanced
        pred["supplier_name"] = "Wrong Supplier Alias Inc."
    elif idx == 30:
        # Dropped leading zero on invoice_number
        pred["invoice_number"] = pred["invoice_number"].lstrip("0")
        if pred["invoice_number"] == gold["invoice_number"]:
            pred["invoice_number"] = pred["invoice_number"].replace("-00", "-")
    elif idx == 37:
        # Line item unit_price off
        pred["line_items"][0]["unit_price"] = _fmt_money(
            Decimal(pred["line_items"][0]["unit_price"]) + Decimal("1.00")
        )
    elif idx == 41:
        # Null hallucination on supplier_tax_id when gold is None (index%9==4 -> idx 4 or 31 or 40)
        if pred["supplier_tax_id"] is None:
            pred["supplier_tax_id"] = "TAX-HALLUCINATED"
        else:
            pred["shipping_total"] = "9.99"

    return {"model": "fixture-sim-v1", "prediction": pred}


def _make_test_fixture_entry(test_num: int, gold: dict[str, Any]) -> dict[str, Any]:
    """Build test fixture predictions yielding exact 10/15 critical-header & 7/15 all-scored."""
    pred = json.loads(json.dumps(gold))

    # test-001 .. test-007: 7 completely exact matches -> critical +7, all_scored +7
    # test-008 .. test-010: 3 critical-header exact, non-critical/line errors -> critical +3 (10/15), all_scored +0 (7/15)
    if test_num == 8:
        # Line total mismatch (0.01 off) while critical header total & header fields match
        pred["line_items"][0]["line_total"] = _fmt_money(
            Decimal(pred["line_items"][0]["line_total"]) + Decimal("0.01")
        )
    elif test_num == 9:
        # Null hallucination (or non-critical field mismatch): test-009 has index=8 so tax_total is None!
        if pred["tax_total"] is None:
            pred["tax_total"] = "5.00"
        else:
            pred["due_date"] = "2026-12-31"
    elif test_num == 10:
        # Line item description OCR typo
        pred["line_items"][0]["description"] = pred["line_items"][0]["description"] + " (typo)"

    # test-011 .. test-015: 5 critical header errors -> critical +0 (10/15), all_scored +0 (7/15)
    elif test_num == 11:
        pred["total"] = _fmt_money(Decimal(pred["total"]) + Decimal("0.01"))
    elif test_num == 12:
        pred["supplier_name"] = "Mismatched Vendor Name LLC"
    elif test_num == 13:
        pred["invoice_number"] = pred["invoice_number"].replace("-00", "-")
        if pred["invoice_number"] == gold["invoice_number"]:
            pred["invoice_number"] = pred["invoice_number"].lstrip("0")
    elif test_num == 14:
        inv_dt = date.fromisoformat(pred["invoice_date"]) + timedelta(days=1)
        pred["invoice_date"] = inv_dt.isoformat()
    elif test_num == 15:
        pred["currency"] = "EUR"

    return {"model": "fixture-sim-v1", "prediction": pred}


def generate_dataset_and_demo(root_dir: Path | str | None = None) -> dict[str, Any]:
    """Generate 60 synthetic dataset files + gold + fixtures + 3 demo documents."""
    root = Path(root_dir) if root_dir else Path(__file__).resolve().parent.parent
    dataset_dir = root / "dataset"
    dev_dir = dataset_dir / "dev"
    test_dir = dataset_dir / "test"
    gold_dir = dataset_dir / "gold"
    demo_dir = root / "demo"
    demo_gold_dir = demo_dir / "gold"

    for d in (dev_dir, test_dir, gold_dir, demo_dir, demo_gold_dir):
        d.mkdir(parents=True, exist_ok=True)

    rng = random.Random(20261213)
    manifest_docs: list[dict[str, Any]] = []
    fixture_entries: list[dict[str, Any]] = []

    # Dev: 45 files = 3 layouts x 15 files (13 PDF + 2 PNG each -> 39 PDF + 6 PNG)
    dev_layouts = ["classic", "banded", "compact"]
    dev_idx = 0
    for layout in dev_layouts:
        for slot in range(15):
            dev_idx += 1
            fmt = "png" if slot in (0, 7) else "pdf"
            doc_id = f"dev-{dev_idx:03d}"
            spec = _build_invoice_spec(
                rng=rng,
                doc_id=doc_id,
                split="dev",
                layout_id=layout,
                fmt=fmt,
                supplier_pool=DEV_SUPPLIERS,
                index=dev_idx - 1,
            )
            out_file = dev_dir / spec.filename
            if fmt == "pdf":
                _render_pdf_invoice(spec, out_file)
            else:
                _render_png_invoice(spec, out_file)

            file_bytes = out_file.read_bytes()
            sha = hashlib.sha256(file_bytes).hexdigest()
            gold_path = gold_dir / f"{doc_id}.json"
            gold_path.write_text(json.dumps(spec.gold, indent=2, ensure_ascii=False), encoding="utf-8")

            manifest_docs.append(
                {
                    "doc_id": doc_id,
                    "filename": spec.filename,
                    "file_path": f"dataset/dev/{spec.filename}",
                    "gold_path": f"dataset/gold/{doc_id}.json",
                    "sha256": sha,
                    "mime_type": "application/pdf" if fmt == "pdf" else "image/png",
                    "page_count": 1,
                    "split": "dev",
                    "layout_id": layout,
                    "supplier_name": spec.gold["supplier_name"],
                }
            )
            fix_entry = _make_dev_fixture_entry(doc_id, dev_idx - 1, spec.gold)
            fix_entry.update({"doc_id": doc_id, "filename": spec.filename, "sha256": sha})
            fixture_entries.append(fix_entry)

    # Test: 15 files = held-out layout 'receipt' (13 PDF + 2 PNG)
    for test_idx in range(1, 16):
        fmt = "png" if test_idx in (1, 8) else "pdf"
        doc_id = f"test-{test_idx:03d}"
        spec = _build_invoice_spec(
            rng=rng,
            doc_id=doc_id,
            split="test",
            layout_id="receipt",
            fmt=fmt,
            supplier_pool=TEST_SUPPLIERS,
            index=test_idx - 1,
        )
        out_file = test_dir / spec.filename
        if fmt == "pdf":
            _render_pdf_invoice(spec, out_file)
        else:
            _render_png_invoice(spec, out_file)

        file_bytes = out_file.read_bytes()
        sha = hashlib.sha256(file_bytes).hexdigest()
        gold_path = gold_dir / f"{doc_id}.json"
        gold_path.write_text(json.dumps(spec.gold, indent=2, ensure_ascii=False), encoding="utf-8")

        manifest_docs.append(
            {
                "doc_id": doc_id,
                "filename": spec.filename,
                "file_path": f"dataset/test/{spec.filename}",
                "gold_path": f"dataset/gold/{doc_id}.json",
                "sha256": sha,
                "mime_type": "application/pdf" if fmt == "pdf" else "image/png",
                "page_count": 1,
                "split": "test",
                "layout_id": "receipt",
                "supplier_name": spec.gold["supplier_name"],
            }
        )
        fix_entry = _make_test_fixture_entry(test_idx, spec.gold)
        fix_entry.update({"doc_id": doc_id, "filename": spec.filename, "sha256": sha})
        fixture_entries.append(fix_entry)

    manifest = {
        "dataset_version": DATASET_VERSION,
        "counts": {
            "total": len(manifest_docs),
            "pdf": sum(1 for d in manifest_docs if d["mime_type"] == "application/pdf"),
            "png": sum(1 for d in manifest_docs if d["mime_type"] == "image/png"),
            "dev": sum(1 for d in manifest_docs if d["split"] == "dev"),
            "test": sum(1 for d in manifest_docs if d["split"] == "test"),
        },
        "documents": manifest_docs,
    }
    (dataset_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    (dataset_dir / "fixture_predictions.json").write_text(
        json.dumps({"dataset_version": DATASET_VERSION, "entries": fixture_entries}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    # Demo documents per Section 13 script
    demo_specs = [
        (
            InvoiceSpec(
                doc_id="demo-001",
                split="demo",
                layout_id="classic",
                fmt="png",
                filename="demo-001.png",
                buyer_name="Horizon Retail Operations LLC",
                buyer_address="500 Commerce Plaza, Chicago, IL 60606",
                supplier_address="100 Demo Ave, Austin, TX 78701",
                date_display_style="iso",
                gold={
                    "document_type": "invoice",
                    "supplier_name": "Demo Supply Studio",
                    "supplier_tax_id": "DEMO-TAX-001",
                    "invoice_number": "DEMO-2026-001",
                    "invoice_date": "2026-11-01",
                    "due_date": "2026-11-30",
                    "currency": "USD",
                    "subtotal": "240.00",
                    "tax_total": "24.00",
                    "shipping_total": "10.00",
                    "total": "274.00",
                    "line_items": [
                        {
                            "description": "Demo service A",
                            "quantity": "2",
                            "unit_price": "75.00",
                            "line_discount": "0.00",
                            "line_total": "150.00",
                        },
                        {
                            "description": "Demo service B",
                            "quantity": "3",
                            "unit_price": "35.00",
                            "line_discount": "15.00",
                            "line_total": "90.00",
                        },
                    ],
                    "evidence": [
                        {"field": "total", "page": 1, "quote": "Total USD 274.00"},
                    ],
                },
            ),
            "exact",
            "Clean extraction — awaiting human review and approval.",
        ),
        (
            InvoiceSpec(
                doc_id="demo-007",
                split="demo",
                layout_id="banded",
                fmt="pdf",
                filename="demo-007.pdf",
                buyer_name="Horizon Retail Operations LLC",
                buyer_address="500 Commerce Plaza, Chicago, IL 60606",
                supplier_address="450 Meridian Blvd, Seattle, WA 98101",
                date_display_style="iso",
                gold={
                    "document_type": "invoice",
                    "supplier_name": "Meridian Equipment LLC",
                    "supplier_tax_id": "TAX-DEMO-007",
                    "invoice_number": "INV-00707",
                    "invoice_date": "2026-11-07",
                    "due_date": "2026-12-07",
                    "currency": "USD",
                    "subtotal": "415.00",
                    "tax_total": "33.75",
                    "shipping_total": "10.00",
                    "total": "458.75",
                    "line_items": [
                        {
                            "description": "Warehouse Scanner Pro",
                            "quantity": "2",
                            "unit_price": "150.00",
                            "line_discount": "10.00",
                            "line_total": "290.00",
                        },
                        {
                            "description": "Thermal Printer Ribbon Pack",
                            "quantity": "5",
                            "unit_price": "25.00",
                            "line_discount": "0.00",
                            "line_total": "125.00",
                        },
                    ],
                    "evidence": [
                        {"field": "total", "page": 1, "quote": "Total USD 458.75"},
                    ],
                },
            ),
            "off_by_one_cent",
            "Source shows 458.75, fixture returns 458.76 — approval blocked by validation.",
        ),
        (
            InvoiceSpec(
                doc_id="demo-011",
                split="demo",
                layout_id="compact",
                fmt="pdf",
                filename="demo-011.pdf",
                buyer_name="Metro Works Procurement",
                buyer_address="1200 Union Square, Dallas, TX 75201",
                supplier_address="77 Northbridge Way, Denver, CO 80202",
                date_display_style="month_name",
                gold={
                    "document_type": "invoice",
                    "supplier_name": "Northbridge Supply Corp.",
                    "supplier_tax_id": "TAX-DEMO-011",
                    "invoice_number": "INV-00111",
                    "invoice_date": "2026-11-11",
                    "due_date": "2026-12-11",
                    "currency": "USD",
                    "subtotal": "290.00",
                    "tax_total": "29.00",
                    "shipping_total": "0.00",
                    "total": "319.00",
                    "line_items": [
                        {
                            "description": "Heavy Duty Pallet Wrap",
                            "quantity": "4",
                            "unit_price": "45.00",
                            "line_discount": "0.00",
                            "line_total": "180.00",
                        },
                        {
                            "description": "Reinforced Kraft Tape",
                            "quantity": "5",
                            "unit_price": "22.00",
                            "line_discount": "0.00",
                            "line_total": "110.00",
                        },
                    ],
                    "evidence": [
                        {"field": "total", "page": 1, "quote": "Total USD 319.00"},
                    ],
                },
            ),
            "wrong_supplier",
            "Totals match, but supplier name is wrong — demonstrates why source review is still required.",
        ),
    ]

    demo_manifest_docs: list[dict[str, Any]] = []
    demo_fixture_entries: list[dict[str, Any]] = []

    for spec, mode, note in demo_specs:
        InvoiceExtraction.model_validate(spec.gold)
        assert validate_invoice(InvoiceExtraction.model_validate(spec.gold), page_count=1).is_valid
        out_file = demo_dir / spec.filename
        if spec.fmt == "pdf":
            _render_pdf_invoice(spec, out_file)
        else:
            _render_png_invoice(spec, out_file)
        sha = hashlib.sha256(out_file.read_bytes()).hexdigest()
        (demo_gold_dir / f"{spec.doc_id}.json").write_text(
            json.dumps(spec.gold, indent=2, ensure_ascii=False), encoding="utf-8"
        )

        pred = json.loads(json.dumps(spec.gold))
        if mode == "off_by_one_cent":
            pred["total"] = "458.76"
        elif mode == "wrong_supplier":
            pred["supplier_name"] = "Northbridge Office Co."

        demo_manifest_docs.append(
            {
                "doc_id": spec.doc_id,
                "filename": spec.filename,
                "file_path": f"demo/{spec.filename}",
                "sha256": sha,
                "mime_type": "application/pdf" if spec.fmt == "pdf" else "image/png",
                "demo_note": note,
            }
        )
        demo_fixture_entries.append(
            {
                "doc_id": spec.doc_id,
                "filename": spec.filename,
                "sha256": sha,
                "model": "fixture-sim-v1",
                "prediction": pred,
            }
        )

    (demo_dir / "manifest.json").write_text(
        json.dumps({"documents": demo_manifest_docs}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )
    (demo_dir / "fixture_predictions.json").write_text(
        json.dumps({"entries": demo_fixture_entries}, indent=2, ensure_ascii=False),
        encoding="utf-8",
    )

    return manifest


if __name__ == "__main__":
    info = generate_dataset_and_demo()
    print(json.dumps(info["counts"], indent=2))
