"""Tests for Synth v2 anti-leakage, PyMuPDF alignment, masked loss, CRF, and ONNX export."""

from __future__ import annotations

import importlib.util
import json
from pathlib import Path
import random
import tempfile
import unittest

import pymupdf

from invoice_intake.dataset import BUYERS, CATALOG_ITEMS, DEV_SUPPLIERS, TEST_SUPPLIERS
from invoice_intake.labels import ALL_ENTITIES, LABEL2ID, NUM_BIO_LABELS, build_label_mask
from ml.data.schema import verify_no_leakage

HAS_ML_DATA = (
    importlib.util.find_spec("faker") is not None
    and importlib.util.find_spec("cv2") is not None
    and importlib.util.find_spec("numpy") is not None
)
HAS_TORCH = importlib.util.find_spec("torch") is not None
HAS_ORT = importlib.util.find_spec("onnxruntime") is not None


class TestSynthV2AndLosses(unittest.TestCase):
    @unittest.skipUnless(HAS_ML_DATA, "faker/cv2/numpy not installed in core-only environment")
    def test_synth_v2_disjoint_from_frozen_v1_and_splits(self) -> None:
        from ml.data.synth_v2 import LAYOUT_CATALOG, _sample_invoice_data, render_synth_v2_document
        from ml.data.vocab_disjoint import TRAIN_LAYOUTS, VAL_LAYOUTS, build_disjoint_pools
        pools = build_disjoint_pools(seed=123)
        rng = random.Random(123)
        train_docs = []
        val_docs = []
        for i in range(6):
            l_tr = LAYOUT_CATALOG[TRAIN_LAYOUTS[i]]
            d_tr, _ = render_synth_v2_document(
                doc_id=f"tr-{i}",
                split="train",
                layout=l_tr,
                data=_sample_invoice_data(rng, i, "train", l_tr, pools),
                rng=rng,
                render_pdf=False,
            )
            d_tr.validate()
            train_docs.append(d_tr)

        for i in range(3):
            l_va = LAYOUT_CATALOG[VAL_LAYOUTS[i]]
            d_va, _ = render_synth_v2_document(
                doc_id=f"va-{i}",
                split="val",
                layout=l_va,
                data=_sample_invoice_data(rng, i, "val", l_va, pools),
                rng=rng,
                render_pdf=False,
            )
            d_va.validate()
            val_docs.append(d_va)

        errors = verify_no_leakage(
            train_docs=train_docs,
            val_docs=val_docs,
            ood_docs=[],
            frozen_suppliers={n for n, _, _ in (*DEV_SUPPLIERS, *TEST_SUPPLIERS)} | {n for n, _ in BUYERS},
            frozen_layouts={"classic", "banded", "compact", "receipt"},
            frozen_items={d for d, _ in CATALOG_ITEMS},
        )
        self.assertEqual(errors, [])

    @unittest.skipUnless(HAS_ML_DATA, "faker/cv2/numpy not installed in core-only environment")
    def test_tracked_canvas_words_match_rendered_pdf_text(self) -> None:
        from ml.data.synth_v2 import LAYOUT_CATALOG, _sample_invoice_data, render_synth_v2_document
        from ml.data.vocab_disjoint import build_disjoint_pools
        pools = build_disjoint_pools(seed=7)
        rng = random.Random(7)
        layout = LAYOUT_CATALOG["L01"]
        data = _sample_invoice_data(rng, 0, "train", layout, pools, force_invoice_only=True)
        doc, pdf_bytes = render_synth_v2_document(
            doc_id="pdf-check",
            split="train",
            layout=layout,
            data=data,
            rng=rng,
            render_pdf=True,
        )
        self.assertIsNotNone(pdf_bytes)
        pdf = pymupdf.open(stream=pdf_bytes, filetype="pdf")
        try:
            self.assertEqual(pdf.page_count, len(doc.pages))
            extracted = pdf[0].get_text("text")
            self.assertIn(data["gold"]["invoice_number"], extracted)
            self.assertIn(data["gold"]["invoice_number"], doc.pages[0].words)
        finally:
            pdf.close()

    @unittest.skipUnless(HAS_TORCH, "PyTorch not installed in core-only environment")
    def test_masked_bio_loss_marginalizes_unannotated_entities_into_O(self) -> None:
        import torch
        from ml.models.losses import LinearChainCRF, masked_bio_cross_entropy

        logits = torch.zeros((1, 2, NUM_BIO_LABELS))
        # Give high logit to B-SUPPLIER_NAME on token 0, while token 0 is observed 'O' in a CORD-like mask.
        sup_id = LABEL2ID["B-SUPPLIER_NAME"]
        logits[0, 0, sup_id] = 6.0
        labels = torch.tensor([[0, 0]])
        full_mask = torch.tensor([build_label_mask(ALL_ENTITIES)], dtype=torch.bool)
        partial_mask = torch.tensor([build_label_mask(["TOTAL", "SUBTOTAL"])], dtype=torch.bool)

        loss_full = masked_bio_cross_entropy(logits, labels, full_mask)
        loss_partial = masked_bio_cross_entropy(logits, labels, partial_mask)
        # Under partial mask, predicting B-SUPPLIER_NAME on observed 'O' must NOT be heavily penalized.
        self.assertLess(loss_partial.item(), loss_full.item() * 0.5)

        crf = LinearChainCRF(NUM_BIO_LABELS)
        emit = torch.randn((2, 6, NUM_BIO_LABELS))
        tags = torch.zeros((2, 6), dtype=torch.long)
        mask = torch.tensor([[1, 1, 1, 1, 0, 0], [1, 1, 1, 1, 1, 1]], dtype=torch.long)
        nll = crf.neg_log_likelihood(emit, tags, mask)
        self.assertGreater(nll.item(), 0.0)
        decoded = crf.decode(emit, mask)
        self.assertEqual([len(p) for p in decoded], [4, 6])

    @unittest.skipUnless(HAS_TORCH and HAS_ORT, "PyTorch and onnxruntime required for ONNX export test")
    def test_bilstm_crf_onnx_export_and_runtime_roundtrip(self) -> None:
        import torch
        from invoice_intake.config import inspect_model_dir
        from invoice_intake.inference_runtime import load_onnx_runner
        from invoice_intake.ingestion import IngestedDocument, IngestedPage, WordToken
        from ml.export_onnx import main as export_main
        from ml.models.bilstm_crf import LayoutBiLstmCrf

        with tempfile.TemporaryDirectory() as tmp:
            mdir = Path(tmp) / "tiny-bilstm"
            mdir.mkdir()
            vocab = {
                "word2id": {"<PAD>": 0, "<UNK>": 1, "invoice": 2, "total": 3, "10.00": 4},
                "char2id": {"<PAD>": 0, "<UNK>": 1, "i": 2, "1": 3, "0": 4, ".": 5},
                "max_char_len": 12,
                "unk_word_id": 1,
                "unk_char_id": 1,
                "pad_char_id": 0,
            }
            (mdir / "vocab.json").write_text(json.dumps(vocab), encoding="utf-8")
            kwargs = {
                "vocab_size": len(vocab["word2id"]),
                "char_vocab_size": len(vocab["char2id"]),
                "lstm_hidden": 16,
                "lstm_layers": 1,
                "word_emb_dim": 16,
                "char_emb_dim": 8,
                "char_out_dim": 16,
                "spatial_dim": 4,
                "extra_proj_dim": 8,
                "use_crf": True,
                "use_row_head": True,
            }
            model = LayoutBiLstmCrf(**kwargs)
            torch.save({"arch": "bilstm_crf", "model_id": "tiny-bilstm", "model_kwargs": kwargs, "state_dict": model.state_dict()}, mdir / "best.pt")
            (mdir / "config.json").write_text(json.dumps({"architecture": "bilstm_crf", "model_id": "tiny-bilstm", "use_row_head": True}), encoding="utf-8")
            (mdir / "model_card.json").write_text(json.dumps({"model_id": "tiny-bilstm", "architecture": "bilstm_crf"}), encoding="utf-8")

            rc = export_main(["--model-dir", str(mdir)])
            self.assertEqual(rc, 0)
            info = inspect_model_dir(mdir)
            self.assertTrue(info["ready"])

            runner = load_onnx_runner(mdir)
            doc = IngestedDocument(
                pages=[
                    IngestedPage(
                        page=1,
                        width=600,
                        height=800,
                        source="pdf_text",
                        tokens=[
                            WordToken("INVOICE", (50, 50, 150, 70), 1.0, "pdf_text"),
                            WordToken("Total", (600, 700, 680, 720), 1.0, "pdf_text"),
                            WordToken("10.00", (700, 700, 790, 720), 1.0, "pdf_text"),
                        ],
                    )
                ],
                ocr_mode="auto",
                ocr_engine=None,
                ingestion_ms=1,
                dpi=150,
            )
            pred = runner.predict(doc)
            self.assertEqual(pred.model_id, "tiny-bilstm")
            self.assertEqual(len(pred.page_tag_ids[0]), 3)


if __name__ == "__main__":
    unittest.main()
