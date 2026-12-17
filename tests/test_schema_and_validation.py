"""Unit tests for strict Pydantic schemas, Decimal monetary math, business rules, and keys."""

from __future__ import annotations

import copy
import unittest

from pydantic import ValidationError

from invoice_intake.schema import EvidenceItem, InvoiceExtraction, LineItem, contract_json_schema
from invoice_intake.validation import (
    compute_business_key,
    parse_strict_iso_date,
    parse_strict_money,
    parse_strict_quantity,
    validate_invoice,
)


def valid_payload() -> dict:
    return {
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
        "evidence": [{"field": "total", "page": 1, "quote": "Total USD 274.00"}],
    }


class TestSchemaAndValidation(unittest.TestCase):
    def test_valid_contract_passes_schema_and_validation(self) -> None:
        model = InvoiceExtraction.model_validate(valid_payload())
        result = validate_invoice(model, page_count=1)
        self.assertTrue(result.is_valid)
        self.assertEqual(result.issues, [])
        self.assertEqual(result.business_key, "tax:DEMO-TAX-001|DEMO-2026-001|2026|USD")

    def test_schema_rejects_json_numbers_for_money_and_quantity(self) -> None:
        bad_total = valid_payload()
        bad_total["total"] = 274.00
        with self.assertRaises(ValidationError):
            InvoiceExtraction.model_validate(bad_total)

        bad_qty = valid_payload()
        bad_qty["line_items"][0]["quantity"] = 2
        with self.assertRaises(ValidationError):
            InvoiceExtraction.model_validate(bad_qty)

    def test_schema_rejects_extra_fields_and_missing_keys(self) -> None:
        extra = valid_payload()
        extra["confidence"] = "0.99"
        with self.assertRaises(ValidationError):
            InvoiceExtraction.model_validate(extra)

        missing = valid_payload()
        del missing["shipping_total"]
        with self.assertRaises(ValidationError):
            InvoiceExtraction.model_validate(missing)

    def test_schema_rejects_bool_for_evidence_page(self) -> None:
        with self.assertRaises(ValidationError):
            EvidenceItem.model_validate({"field": "total", "page": True, "quote": "Total"})

    def test_contract_json_schema_and_evidence_grounding_validation(self) -> None:
        schema = contract_json_schema()
        self.assertIn("properties", schema)
        self.assertIn("total", schema["required"])
        self.assertFalse(schema.get("additionalProperties", True))

        valid_ev = EvidenceItem.model_validate(
            {
                "field": "total",
                "page": 1,
                "quote": "Total USD 274.00",
                "bbox": [100, 200, 300, 240],
                "confidence": 1,  # JS JSON.stringify(1.0) round-trip
                "source": "pdf_text",
            }
        )
        self.assertEqual(valid_ev.confidence, 1.0)
        self.assertEqual(valid_ev.bbox, [100, 200, 300, 240])

        for bad in (
            {"field": "total", "page": 1, "quote": "x", "bbox": [10, 20, 5, 30]},
            {"field": "total", "page": 1, "quote": "x", "bbox": [0, 0, 1001, 10]},
            {"field": "total", "page": 1, "quote": "x", "bbox": [0, 0, 10]},
            {"field": "total", "page": 1, "quote": "x", "confidence": 1.5},
            {"field": "total", "page": 1, "quote": "x", "confidence": True},
            {"field": "total", "page": 1, "quote": "x", "confidence": "0.9"},
            {"field": "total", "page": 1, "quote": "x", "source": "gemini"},
        ):
            with self.subTest(bad=bad), self.assertRaises(ValidationError):
                EvidenceItem.model_validate(bad)

    def test_money_and_quantity_format_limits(self) -> None:
        for ok_money in ("0", "0.0", "0.00", "274.00", "123456789012.99"):
            self.assertIsNotNone(parse_strict_money(ok_money), ok_money)

        for bad_money in (
            "-1.00",
            "+1.00",
            "$10.00",
            "1,000.00",
            "00.50",
            "010.00",
            "NaN",
            "Infinity",
            "1e2",
            "10.123",
            "1234567890123.00",
            ".50",
            "10.",
            "",
        ):
            self.assertIsNone(parse_strict_money(bad_money), bad_money)

        for ok_qty in ("0", "1", "2.5", "123456789.1234"):
            self.assertIsNotNone(parse_strict_quantity(ok_qty), ok_qty)

        for bad_qty in ("-1", "01", "1.12345", "1234567890", "1,000"):
            self.assertIsNone(parse_strict_quantity(bad_qty), bad_qty)

    def test_invoice_number_preserves_leading_zeros_and_punctuation(self) -> None:
        payload = valid_payload()
        payload["invoice_number"] = "0042-A/2026"
        model = InvoiceExtraction.model_validate(payload)
        res = validate_invoice(model, page_count=1)
        self.assertTrue(res.is_valid)
        self.assertIn("0042-A/2026", res.business_key or "")

    def test_round_half_up_per_line_and_cent_precision(self) -> None:
        # 1.5 * 10.03 = 15.045 -> ROUND_HALF_UP = 15.05 (ROUND_HALF_EVEN would give 15.04)
        payload = valid_payload()
        payload["line_items"] = [
            {
                "description": "Half-cent rounding item",
                "quantity": "1.5",
                "unit_price": "10.03",
                "line_discount": None,
                "line_total": "15.05",
            }
        ]
        payload["subtotal"] = "15.05"
        payload["tax_total"] = None
        payload["shipping_total"] = None
        payload["total"] = "15.05"
        res = validate_invoice(InvoiceExtraction.model_validate(payload), page_count=1)
        self.assertTrue(res.is_valid)

        # 0.01 off on total MUST fail (no tolerance for 1 cent difference)
        off_by_cent = copy.deepcopy(payload)
        off_by_cent["total"] = "15.06"
        res2 = validate_invoice(InvoiceExtraction.model_validate(off_by_cent), page_count=1)
        self.assertFalse(res2.is_valid)
        self.assertEqual([e.code for e in res2.blocking_errors], ["total_mismatch"])

    def test_non_invoice_and_non_usd_are_blocked(self) -> None:
        payload = valid_payload()
        payload["document_type"] = "credit_note"
        payload["currency"] = "EUR"
        res = validate_invoice(InvoiceExtraction.model_validate(payload), page_count=1)
        codes = {e.code for e in res.blocking_errors}
        self.assertIn("unsupported_document_type", codes)
        self.assertIn("unsupported_currency", codes)

    def test_missing_required_fields_and_empty_lines_blocked(self) -> None:
        payload = valid_payload()
        payload["supplier_name"] = "   "
        payload["invoice_number"] = None
        payload["invoice_date"] = None
        payload["subtotal"] = None
        payload["total"] = None
        payload["line_items"] = []
        res = validate_invoice(InvoiceExtraction.model_validate(payload), page_count=1)
        codes = {e.code for e in res.blocking_errors}
        self.assertTrue(
            {
                "missing_supplier_name",
                "missing_invoice_number",
                "missing_invoice_date",
                "missing_subtotal",
                "missing_total",
                "missing_line_items",
            }.issubset(codes)
        )

    def test_invalid_dates_blocked_and_due_before_invoice_warns(self) -> None:
        self.assertIsNone(parse_strict_iso_date("2026-02-29"))
        self.assertIsNone(parse_strict_iso_date("2026/11/01"))

        payload = valid_payload()
        payload["due_date"] = "2026-02-29"
        res_bad = validate_invoice(InvoiceExtraction.model_validate(payload), page_count=1)
        self.assertFalse(res_bad.is_valid)
        self.assertIn("invalid_due_date", {e.code for e in res_bad.blocking_errors})

        payload["due_date"] = "2026-10-15"
        res_warn = validate_invoice(InvoiceExtraction.model_validate(payload), page_count=1)
        self.assertTrue(res_warn.is_valid)
        self.assertIn("due_date_before_invoice_date", {w.code for w in res_warn.warnings})

    def test_non_positive_total_and_subtotal_mismatch_blocked(self) -> None:
        payload = valid_payload()
        payload["line_items"] = [
            {
                "description": "Free item",
                "quantity": "1",
                "unit_price": "0.00",
                "line_discount": "0.00",
                "line_total": "0.00",
            }
        ]
        payload["subtotal"] = "0.00"
        payload["tax_total"] = "0.00"
        payload["shipping_total"] = "0.00"
        payload["total"] = "0.00"
        res = validate_invoice(InvoiceExtraction.model_validate(payload), page_count=1)
        self.assertFalse(res.is_valid)
        self.assertIn("non_positive_total", {e.code for e in res.blocking_errors})

        payload2 = valid_payload()
        payload2["subtotal"] = "241.00"
        payload2["total"] = "275.00"
        res2 = validate_invoice(InvoiceExtraction.model_validate(payload2), page_count=1)
        self.assertIn("subtotal_mismatch", {e.code for e in res2.blocking_errors})

    def test_warnings_for_missing_tax_id_and_evidence_and_page_bounds(self) -> None:
        payload = valid_payload()
        payload["supplier_tax_id"] = None
        payload["evidence"] = []
        res_warn = validate_invoice(InvoiceExtraction.model_validate(payload), page_count=1)
        self.assertTrue(res_warn.is_valid)
        self.assertEqual(
            {w.code for w in res_warn.warnings},
            {"missing_supplier_tax_id", "missing_evidence"},
        )

        payload["evidence"] = [{"field": "total", "page": 2, "quote": "Total USD 274.00"}]
        res_oob = validate_invoice(InvoiceExtraction.model_validate(payload), page_count=1)
        self.assertFalse(res_oob.is_valid)
        self.assertIn("evidence_page_out_of_bounds", {e.code for e in res_oob.blocking_errors})

    def test_business_key_falls_back_to_supplier_name_and_ignores_total(self) -> None:
        p1 = valid_payload()
        p1["supplier_tax_id"] = None
        p2 = copy.deepcopy(p1)
        p2["total"] = "999.99"
        k1 = compute_business_key(InvoiceExtraction.model_validate(p1))
        k2 = compute_business_key(InvoiceExtraction.model_validate(p2))
        self.assertEqual(k1, "name:demo supply studio|DEMO-2026-001|2026|USD")
        self.assertEqual(k1, k2)

    def test_line_item_missing_fields_and_negative_discount(self) -> None:
        payload = valid_payload()
        payload["line_items"] = [
            {
                "description": "",
                "quantity": "1",
                "unit_price": "10.00",
                "line_discount": "25.00",
                "line_total": "0.00",
            }
        ]
        res = validate_invoice(InvoiceExtraction.model_validate(payload), page_count=1)
        codes = {e.code for e in res.blocking_errors}
        self.assertIn("missing_line_description", codes)
        self.assertIn("negative_line_math", codes)


if __name__ == "__main__":
    unittest.main()
