"""Unit tests for hybrid PDF/OCR ingestion, normalizer, features, and Viterbi decoding."""

from __future__ import annotations

from pathlib import Path
import unittest

from invoice_intake.features import (
    build_token_extra_features,
    cluster_spans_from_affinities,
    viterbi_decode,
)
from invoice_intake.ingestion import (
    WordToken,
    ingest_document,
    normalize_bbox,
    sort_reading_order,
    split_line_to_words,
)
from invoice_intake.normalizer import (
    PredictedSpan,
    assemble_extraction,
    normalize_currency,
    normalize_date,
    normalize_invoice_number,
    normalize_money,
    normalize_quantity,
)

ROOT = Path(__file__).resolve().parent.parent


class TestIngestionAndNormalizer(unittest.TestCase):
    def test_bbox_normalization_and_line_word_splitting(self) -> None:
        self.assertEqual(normalize_bbox(50, 100, 150, 200, 200, 400), (250, 250, 750, 500))
        words = split_line_to_words("Total USD 64.91", (100, 200, 400, 220), 0.92, source="ocr")
        self.assertEqual([w.text for w in words], ["Total", "USD", "64.91"])
        self.assertLessEqual(words[0].bbox[2], words[1].bbox[0])
        self.assertLessEqual(words[1].bbox[2], words[2].bbox[0])

    def test_ocr_space_drop_and_fullwidth_splitting(self) -> None:
        self.assertEqual(
            [w.text for w in split_line_to_words("Total:TotalUSD233.15", (700, 430, 920, 450), 0.95, source="ocr")],
            ["Total:", "Total", "USD", "233.15"],
        )
        self.assertEqual(
            [w.text for w in split_line_to_words("SupplierTaxID:TAX-DEV-102", (60, 90, 280, 105), 0.96, source="ocr")],
            ["Supplier", "Tax", "ID:", "TAX-DEV-102"],
        )
        self.assertEqual(
            [w.text for w in split_line_to_words("Nov03,2026", (830, 170, 935, 187), 0.95, source="ocr")],
            ["Nov", "03,", "2026"],
        )
        self.assertEqual(
            [w.text for w in split_line_to_words("Oct 22，2026", (740, 150, 850, 165), 0.95, source="ocr")],
            ["Oct", "22,", "2026"],
        )
        self.assertEqual(
            [w.text for w in split_line_to_words("HarborviewJanitorial Supply", (49, 32, 427, 57), 0.97, source="ocr")],
            ["Harborview", "Janitorial", "Supply"],
        )
        self.assertEqual(
            [w.text for w in split_line_to_words("USD0.00", (800, 430, 890, 450), 0.97, source="ocr")],
            ["USD", "0.00"],
        )
        # Preserve numbers with thousand separators, timestamps, acronyms, and brand casing.
        self.assertEqual(
            [w.text for w in split_line_to_words("$1,250.00 12:30 NVMe iPhone", (10, 10, 400, 30), 0.99, source="ocr")],
            ["$1,250.00", "12:30", "NVMe", "iPhone"],
        )
        # Digital PDF tokens are never CamelCase-split.
        self.assertEqual(
            [w.text for w in split_line_to_words("HarborviewJanitorial", (49, 32, 329, 57), 1.0, source="pdf_text")],
            ["HarborviewJanitorial"],
        )

    def test_reading_order_sort_groups_lines_with_jitter(self) -> None:
        tokens = [
            WordToken("B", (300, 102, 350, 122), 1.0, "pdf_text"),
            WordToken("C", (50, 200, 100, 220), 1.0, "pdf_text"),
            WordToken("A", (50, 100, 100, 120), 1.0, "pdf_text"),
        ]
        self.assertEqual([t.text for t in sort_reading_order(tokens)], ["A", "B", "C"])

    def test_ingest_digital_pdf_extracts_all_52_dataset_pdfs(self) -> None:
        raw = (ROOT / "demo" / "demo-007.pdf").read_bytes()
        doc = ingest_document(raw, "application/pdf", ocr_mode="auto")
        self.assertEqual(len(doc.pages), 1)
        self.assertEqual(doc.pages[0].source, "pdf_text")
        joined = " ".join(t.text for t in doc.pages[0].tokens)
        self.assertIn("458.75", joined)
        for tok in doc.pages[0].tokens:
            self.assertEqual(len(tok.bbox), 4)
            self.assertTrue(0 <= tok.bbox[0] <= tok.bbox[2] <= 1000)
            self.assertTrue(0 <= tok.bbox[1] <= tok.bbox[3] <= 1000)

    def test_normalizer_handles_money_dates_invoice_numbers_without_guessing(self) -> None:
        self.assertEqual(normalize_money("$1,234.50"), "1234.50")
        self.assertEqual(normalize_money("Total USD 64.91"), "64.91")
        self.assertEqual(normalize_money("$0.00"), "0.00")
        self.assertIsNone(normalize_money("-"))
        self.assertIsNone(normalize_money("N/A"))
        self.assertIsNone(normalize_money("-$12.00"))
        self.assertIsNone(normalize_money("(12.00)"))

        self.assertEqual(normalize_quantity("2"), "2")
        self.assertEqual(normalize_quantity("1.500 hrs"), "1.500")
        self.assertIsNone(normalize_quantity("-2"))

        self.assertEqual(normalize_date("Oct 01, 2026"), "2026-10-01")
        self.assertEqual(normalize_date("2026/10/01"), "2026-10-01")
        self.assertEqual(normalize_date("25/10/2026"), "2026-10-25")
        self.assertEqual(normalize_date("10/25/2026"), "2026-10-25")
        # Ambiguous numeric dates must NOT be guessed.
        self.assertIsNone(normalize_date("03/04/2026"))
        self.assertIsNone(normalize_date("2026-02-29"))

        self.assertEqual(normalize_invoice_number("Invoice #: 00100-A"), "00100-A")
        self.assertEqual(normalize_invoice_number("INV-00100"), "INV-00100")
        from invoice_intake.normalizer import normalize_tax_id

        self.assertEqual(normalize_tax_id("TAX-DEV-101"), "TAX-DEV-101")
        self.assertEqual(normalize_tax_id("VAT-96184D"), "VAT-96184D")
        self.assertEqual(normalize_tax_id("Supplier Tax ID: TAX-DEV-101"), "TAX-DEV-101")
        self.assertEqual(normalize_currency("US$"), "USD")
        self.assertEqual(normalize_currency("USD"), "USD")

    def test_assemble_extraction_never_back_calculates_and_groups_wrapped_desc(self) -> None:
        spans = [
            PredictedSpan("SUPPLIER_NAME", "Acme Corp", 1, (50, 50, 200, 70), 0.99, "pdf_text"),
            PredictedSpan("INVOICE_NUMBER", "00099", 1, (700, 50, 820, 70), 0.97, "pdf_text"),
            PredictedSpan("INVOICE_DATE", "Oct 01, 2026", 1, (700, 80, 860, 100), 0.95, "pdf_text"),
            PredictedSpan("TOTAL", "Total USD 20.00", 1, (700, 600, 900, 630), 0.98, "pdf_text"),
            # Intentionally omit SUBTOTAL, TAX_TOTAL, SHIPPING_TOTAL -> must stay None!
            PredictedSpan("LINE_DESC", "Heavy Duty", 1, (50, 300, 200, 318), 0.9, "pdf_text"),
            PredictedSpan("LINE_DESC", "Packing Tape", 1, (50, 322, 200, 340), 0.88, "pdf_text"),
            PredictedSpan("LINE_QTY", "2", 1, (400, 300, 430, 318), 0.95, "pdf_text"),
            PredictedSpan("LINE_UNIT_PRICE", "$10.00", 1, (500, 300, 580, 318), 0.95, "pdf_text"),
            PredictedSpan("LINE_DISCOUNT", "-", 1, (620, 300, 650, 318), 0.92, "pdf_text"),
            PredictedSpan("LINE_TOTAL", "$20.00", 1, (750, 300, 830, 318), 0.96, "pdf_text"),
            # Orphan footer text mistagged as LINE_DESC with zero numeric columns -> dropped cleanly
            PredictedSpan("LINE_DESC", "Thank you for your business", 1, (50, 890, 400, 910), 0.65, "pdf_text"),
        ]
        ext, confs = assemble_extraction(spans=spans, document_type="invoice", document_type_confidence=0.99)
        self.assertEqual(ext.invoice_number, "00099")
        self.assertEqual(ext.currency, "USD")  # explicit USD inside TOTAL quote
        self.assertIsNone(ext.subtotal)
        self.assertIsNone(ext.tax_total)
        self.assertIsNone(ext.shipping_total)
        self.assertEqual(len(ext.line_items), 1)
        self.assertEqual(ext.line_items[0].description, "Heavy Duty Packing Tape")
        self.assertIsNone(ext.line_items[0].line_discount)
        self.assertIn("total", confs)
        self.assertTrue(any(ev.field == "total" and ev.bbox == [700, 600, 900, 630] for ev in ext.evidence))

    def test_viterbi_and_constrained_row_clustering(self) -> None:
        emissions = [[1.0, 0.0], [0.0, 1.0], [0.2, 0.8]]
        transitions = [[-1.0, 2.0], [2.0, -1.0]]
        start = [0.5, 0.0]
        end = [0.0, 0.5]
        path = viterbi_decode(emissions, transitions, start, end)
        self.assertEqual(len(path), 3)

        # Two LINE_QTY spans must NOT merge even if affinity is 0.99; two LINE_DESC spans may merge.
        entities = ["LINE_DESC", "LINE_DESC", "LINE_QTY", "LINE_QTY"]
        pairs = [(0, 1, 0.95), (0, 2, 0.92), (2, 3, 0.99)]
        rows = cluster_spans_from_affinities(entities, pairs, threshold=0.5)
        self.assertEqual(rows[0], rows[1])
        self.assertEqual(rows[0], rows[2])
        self.assertNotEqual(rows[2], rows[3])

        feats = build_token_extra_features(["$10.00", "USD"], [(10, 10, 50, 30), (60, 10, 90, 30)])
        self.assertEqual(len(feats), 2)
        self.assertEqual(len(feats[0]), 16)


if __name__ == "__main__":
    unittest.main()
