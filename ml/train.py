"""Unified trainer for Layout-BiLSTM-CRF (from scratch) and LiLT-RoBERTa-en-base (MIT)."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import math
from pathlib import Path
import random
import subprocess
import sys
import time
from typing import Any

import numpy as np
from seqeval.metrics import classification_report, f1_score, precision_score, recall_score
import torch
import torch.nn as nn
import torch.nn.functional as F
from torch.utils.data import DataLoader, Dataset
import yaml

from invoice_intake.features import build_token_extra_features, sanitize_word_ids_and_chars
from invoice_intake.labels import (
    ALL_ENTITIES,
    BIO_LABELS,
    DOCTYPE2ID,
    ID2DOCTYPE,
    ID2LABEL,
    LABEL2ID,
    NUM_BIO_LABELS,
    NUM_DOCUMENT_TYPES,
    build_label_mask,
)
from ml.data.augment import inject_light_token_ocr_noise
from ml.data.schema import UnifiedDocument, UnifiedPage, read_jsonl
from ml.models.bilstm_crf import LayoutBiLstmCrf, build_bilstm_vocab
from ml.models.lilt_multihead import DEFAULT_LILT_BACKBONE, LiLTMultiHead
from ml.models.losses import masked_bio_cross_entropy
from ml.models.row_grouping import compute_row_grouping_loss


def _seed_everything(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    if torch.cuda.is_available():
        torch.cuda.manual_seed_all(seed)


def _git_commit() -> str | None:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], stderr=subprocess.DEVNULL, text=True).strip()
    except (OSError, subprocess.SubprocessError):
        return None


def _flatten_pages(docs: list[UnifiedDocument]) -> list[tuple[UnifiedDocument, UnifiedPage]]:
    return [(doc, page) for doc in docs for page in doc.pages if len(page.words) > 0]


class BiLstmPageDataset(Dataset):
    def __init__(
        self,
        items: list[tuple[UnifiedDocument, UnifiedPage]],
        vocab: dict[str, Any],
        *,
        augment: bool = False,
        aug_prob: float = 0.5,
        seed: int = 42,
    ) -> None:
        self.items = items
        self.vocab = vocab
        self.augment = augment
        self.aug_prob = aug_prob
        self.rng = random.Random(seed)

    def __len__(self) -> int:
        return len(self.items)

    def __getitem__(self, idx: int) -> dict[str, Any]:
        doc, page = self.items[idx]
        words = list(page.words)
        bboxes = [list(b) for b in page.bboxes]
        if self.augment and self.rng.random() < self.aug_prob:
            words, bboxes = inject_light_token_ocr_noise(words, bboxes, self.rng)
        w_ids, c_ids = sanitize_word_ids_and_chars(
            words,
            self.vocab["word2id"],
            self.vocab["char2id"],
            self.vocab["max_char_len"],
            self.vocab["unk_word_id"],
            self.vocab["unk_char_id"],
            self.vocab["pad_char_id"],
        )
        extra = build_token_extra_features(words, bboxes)
        tag_ids = [LABEL2ID[lbl] for lbl in page.labels]
        lmask = build_label_mask(doc.annotated_entities)
        return {
            "word_ids": w_ids,
            "char_ids": c_ids,
            "bboxes": bboxes,
            "extra_feats": extra,
            "tag_ids": tag_ids,
            "row_ids": list(page.row_ids),
            "label_mask": lmask,
            "full_ann": all(lmask),
            "doctype_id": DOCTYPE2ID[doc.document_type],
            "has_row_ids": doc.has_row_ids,
            "dataset": doc.dataset,
        }


def _collate_bilstm(batch: list[dict[str, Any]]) -> dict[str, Any]:
    max_len = max(len(x["word_ids"]) for x in batch)
    char_len = len(batch[0]["char_ids"][0])
    bsz = len(batch)
    word_ids = torch.zeros((bsz, max_len), dtype=torch.long)
    char_ids = torch.zeros((bsz, max_len, char_len), dtype=torch.long)
    bboxes = torch.zeros((bsz, max_len, 4), dtype=torch.long)
    extra_feats = torch.zeros((bsz, max_len, 16), dtype=torch.float32)
    mask = torch.zeros((bsz, max_len), dtype=torch.long)
    labels = torch.full((bsz, max_len), -100, dtype=torch.long)
    label_masks = torch.zeros((bsz, NUM_BIO_LABELS), dtype=torch.bool)
    doctypes = torch.zeros((bsz,), dtype=torch.long)

    for i, item in enumerate(batch):
        n = len(item["word_ids"])
        word_ids[i, :n] = torch.tensor(item["word_ids"], dtype=torch.long)
        char_ids[i, :n] = torch.tensor(item["char_ids"], dtype=torch.long)
        bboxes[i, :n] = torch.tensor(item["bboxes"], dtype=torch.long)
        extra_feats[i, :n] = torch.tensor(item["extra_feats"], dtype=torch.float32)
        mask[i, :n] = 1
        labels[i, :n] = torch.tensor(item["tag_ids"], dtype=torch.long)
        label_masks[i] = torch.tensor(item["label_mask"], dtype=torch.bool)
        doctypes[i] = item["doctype_id"]

    return {
        "word_ids": word_ids,
        "char_ids": char_ids,
        "bboxes": bboxes,
        "extra_feats": extra_feats,
        "attention_mask": mask,
        "labels": labels,
        "label_mask": label_masks,
        "full_ann": [x["full_ann"] for x in batch],
        "doctypes": doctypes,
        "raw_tag_ids": [x["tag_ids"] for x in batch],
        "raw_bboxes": [x["bboxes"] for x in batch],
        "raw_row_ids": [x["row_ids"] for x in batch],
        "has_row_ids": [x["has_row_ids"] for x in batch],
        "datasets": [x["dataset"] for x in batch],
    }


class TransformerPageDataset(Dataset):
    """Encodes pages using a HuggingFace Rust tokenizer aligned with inference_runtime.py."""

    def __init__(
        self,
        items: list[tuple[UnifiedDocument, UnifiedPage]],
        tokenizer: Any,
        *,
        max_length: int = 512,
        augment: bool = False,
        aug_prob: float = 0.5,
        seed: int = 42,
    ) -> None:
        self.items = items
        self.backend_tok = tokenizer.backend_tokenizer
        self.cls_id = int(tokenizer.cls_token_id)
        self.sep_id = int(tokenizer.sep_token_id)
        self.pad_id = int(tokenizer.pad_token_id)
        self.max_length = max_length
        self.augment = augment
        self.aug_prob = aug_prob
        self.rng = random.Random(seed)

    def __len__(self) -> int:
        return len(self.items)

    def __getitem__(self, idx: int) -> dict[str, Any]:
        doc, page = self.items[idx]
        words = list(page.words)
        bboxes = [list(b) for b in page.bboxes]
        if self.augment and self.rng.random() < self.aug_prob:
            words, bboxes = inject_light_token_ocr_noise(words, bboxes, self.rng)

        enc = self.backend_tok.encode(words, is_pretokenized=True, add_special_tokens=False)
        budget = self.max_length - 2
        sub_ids = list(enc.ids)[:budget]
        sub_wids = [int(w) for w in enc.word_ids[:budget] if w is not None]
        if len(sub_wids) != len(sub_ids):
            pairs = [(tid, wid) for tid, wid in zip(enc.ids, enc.word_ids) if wid is not None][:budget]
            sub_ids = [p[0] for p in pairs]
            sub_wids = [int(p[1]) for p in pairs]

        input_ids = [self.cls_id] + sub_ids + [self.sep_id]
        seq_boxes = [[0, 0, 0, 0]] + [bboxes[w] for w in sub_wids] + [[1000, 1000, 1000, 1000]]
        seq_labels = [-100]
        first_sub_pos: list[int] = []
        kept_word_tags: list[int] = []
        kept_word_boxes: list[list[int]] = []
        kept_word_rows: list[int | None] = []
        seen: set[int] = set()
        for pos, wid in enumerate(sub_wids):
            if wid not in seen:
                seen.add(wid)
                tid = LABEL2ID[page.labels[wid]]
                seq_labels.append(tid)
                first_sub_pos.append(pos + 1)
                kept_word_tags.append(tid)
                kept_word_boxes.append(bboxes[wid])
                kept_word_rows.append(page.row_ids[wid])
            else:
                seq_labels.append(-100)
        seq_labels.append(-100)

        lmask = build_label_mask(doc.annotated_entities)
        return {
            "input_ids": input_ids,
            "bbox": seq_boxes,
            "labels": seq_labels,
            "first_sub_pos": first_sub_pos,
            "kept_word_tags": kept_word_tags,
            "kept_word_boxes": kept_word_boxes,
            "kept_word_rows": kept_word_rows,
            "label_mask": lmask,
            "full_ann": all(lmask),
            "doctype_id": DOCTYPE2ID[doc.document_type],
            "has_row_ids": doc.has_row_ids,
            "dataset": doc.dataset,
            "pad_id": self.pad_id,
        }


def _collate_transformer(batch: list[dict[str, Any]]) -> dict[str, Any]:
    max_len = max(len(x["input_ids"]) for x in batch)
    pad_id = batch[0]["pad_id"]
    bsz = len(batch)
    input_ids = torch.full((bsz, max_len), pad_id, dtype=torch.long)
    bbox = torch.zeros((bsz, max_len, 4), dtype=torch.long)
    mask = torch.zeros((bsz, max_len), dtype=torch.long)
    labels = torch.full((bsz, max_len), -100, dtype=torch.long)
    label_masks = torch.zeros((bsz, NUM_BIO_LABELS), dtype=torch.bool)
    doctypes = torch.zeros((bsz,), dtype=torch.long)

    for i, item in enumerate(batch):
        n = len(item["input_ids"])
        input_ids[i, :n] = torch.tensor(item["input_ids"], dtype=torch.long)
        bbox[i, :n] = torch.tensor(item["bbox"], dtype=torch.long)
        mask[i, :n] = 1
        labels[i, :n] = torch.tensor(item["labels"], dtype=torch.long)
        label_masks[i] = torch.tensor(item["label_mask"], dtype=torch.bool)
        doctypes[i] = item["doctype_id"]

    return {
        "input_ids": input_ids,
        "bbox": bbox,
        "attention_mask": mask,
        "labels": labels,
        "label_mask": label_masks,
        "full_ann": [x["full_ann"] for x in batch],
        "doctypes": doctypes,
        "first_sub_pos": [x["first_sub_pos"] for x in batch],
        "raw_tag_ids": [x["kept_word_tags"] for x in batch],
        "raw_bboxes": [x["kept_word_boxes"] for x in batch],
        "raw_row_ids": [x["kept_word_rows"] for x in batch],
        "has_row_ids": [x["has_row_ids"] for x in batch],
        "datasets": [x["dataset"] for x in batch],
    }


def _forward_and_loss(
    arch: str,
    model: nn.Module,
    batch: dict[str, Any],
    device: torch.device,
    *,
    doctype_weight: float,
    row_weight: float,
    rng: random.Random,
) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor, list[torch.Tensor], tuple[int, int, int]]:
    mask = batch["attention_mask"].to(device)
    labels = batch["labels"].to(device)
    label_mask = batch["label_mask"].to(device)
    doctypes = batch["doctypes"].to(device)

    if arch == "bilstm_crf":
        bio_logits, dt_logits, hidden = model(
            batch["word_ids"].to(device),
            batch["char_ids"].to(device),
            batch["bboxes"].to(device),
            batch["extra_feats"].to(device),
            mask,
        )
        full_ann = batch["full_ann"]
        if getattr(model, "crf", None) is not None and all(full_ann):
            bio_loss = model.crf.neg_log_likelihood(bio_logits, labels, mask)
        elif getattr(model, "crf", None) is not None and any(full_ann):
            full_idx = [i for i, ok in enumerate(full_ann) if ok]
            part_idx = [i for i, ok in enumerate(full_ann) if not ok]
            l_full = model.crf.neg_log_likelihood(bio_logits[full_idx], labels[full_idx], mask[full_idx])
            l_part = masked_bio_cross_entropy(bio_logits[part_idx], labels[part_idx], label_mask[part_idx])
            w_full = len(full_idx) / len(full_ann)
            bio_loss = w_full * l_full + (1.0 - w_full) * l_part
        else:
            bio_loss = masked_bio_cross_entropy(bio_logits, labels, label_mask)
        word_hidden = [hidden[i, : len(batch["raw_tag_ids"][i])] for i in range(hidden.size(0))]
    else:
        bio_logits, dt_logits, hidden = model(
            batch["input_ids"].to(device),
            batch["bbox"].to(device),
            mask,
        )
        bio_loss = masked_bio_cross_entropy(bio_logits.float(), labels, label_mask)
        word_hidden = []
        for i, positions in enumerate(batch["first_sub_pos"]):
            if positions:
                pos_t = torch.tensor(positions, dtype=torch.long, device=device)
                word_hidden.append(hidden[i, pos_t])
            else:
                word_hidden.append(hidden.new_zeros((0, hidden.size(-1))))

    dt_loss = F.cross_entropy(dt_logits.float(), doctypes)
    row_stats = (0, 0, 0)
    row_loss = bio_loss.new_tensor(0.0)
    if getattr(model, "row_head", None) is not None and row_weight > 0:
        r_loss, r_tp, r_fp, r_fn = compute_row_grouping_loss(
            model.row_head,
            [h.float() for h in word_hidden],
            batch["raw_tag_ids"],
            batch["raw_bboxes"],
            batch["raw_row_ids"],
            batch["has_row_ids"],
            rng=rng,
        )
        row_loss = r_loss
        row_stats = (r_tp, r_fp, r_fn)

    total_loss = bio_loss + doctype_weight * dt_loss + row_weight * row_loss
    return total_loss, bio_logits, dt_logits, word_hidden, row_stats


@torch.no_grad()
def evaluate_epoch(
    arch: str,
    model: nn.Module,
    loader: DataLoader,
    device: torch.device,
    *,
    doctype_weight: float,
    row_weight: float,
) -> dict[str, Any]:
    model.eval()
    total_loss = 0.0
    steps = 0
    y_true: list[list[str]] = []
    y_pred: list[list[str]] = []
    dt_correct = 0
    dt_total = 0
    r_tp = r_fp = r_fn = 0
    rng = random.Random(1234)

    for batch in loader:
        loss, bio_logits, dt_logits, _, (tp, fp, fn) = _forward_and_loss(
            arch, model, batch, device, doctype_weight=doctype_weight, row_weight=row_weight, rng=rng
        )
        total_loss += float(loss.item())
        steps += 1
        r_tp += tp
        r_fp += fp
        r_fn += fn

        dt_preds = dt_logits.argmax(dim=-1).cpu().tolist()
        dt_gold = batch["doctypes"].tolist()
        for p, g in zip(dt_preds, dt_gold):
            dt_total += 1
            if p == g:
                dt_correct += 1

        if arch == "bilstm_crf" and getattr(model, "crf", None) is not None:
            decoded = model.crf.decode(bio_logits.float(), batch["attention_mask"].to(device))
            for i, (pred_ids, gold_ids, is_full) in enumerate(
                zip(decoded, batch["raw_tag_ids"], batch["full_ann"])
            ):
                if not is_full:
                    continue
                y_true.append([ID2LABEL[t] for t in gold_ids])
                y_pred.append([ID2LABEL[t] for t in pred_ids[: len(gold_ids)]])
        else:
            preds = bio_logits.argmax(dim=-1).cpu().tolist()
            for i, is_full in enumerate(batch["full_ann"]):
                if not is_full:
                    continue
                gold_ids = batch["raw_tag_ids"][i]
                positions = batch["first_sub_pos"][i] if arch != "bilstm_crf" else list(range(len(gold_ids)))
                pred_ids = [preds[i][pos] for pos in positions]
                y_true.append([ID2LABEL[t] for t in gold_ids])
                y_pred.append([ID2LABEL[t] for t in pred_ids])

    micro_f1 = float(f1_score(y_true, y_pred, average="micro", zero_division=0)) if y_true else 0.0
    macro_f1 = float(f1_score(y_true, y_pred, average="macro", zero_division=0)) if y_true else 0.0
    prec = float(precision_score(y_true, y_pred, average="micro", zero_division=0)) if y_true else 0.0
    rec = float(recall_score(y_true, y_pred, average="micro", zero_division=0)) if y_true else 0.0
    per_entity = classification_report(y_true, y_pred, output_dict=True, zero_division=0) if y_true else {}
    row_f1 = (2 * r_tp / (2 * r_tp + r_fp + r_fn)) if (2 * r_tp + r_fp + r_fn) > 0 else 0.0

    return {
        "val_loss": round(total_loss / max(1, steps), 5),
        "val_micro_f1": round(micro_f1, 4),
        "val_macro_f1": round(macro_f1, 4),
        "val_precision": round(prec, 4),
        "val_recall": round(rec, 4),
        "val_doctype_acc": round(dt_correct / max(1, dt_total), 4),
        "val_row_pair_f1": round(row_f1, 4),
        "val_seqeval_pages": len(y_true),
        "val_per_entity": {
            k: {m: round(float(v), 4) if isinstance(v, (int, float, np.floating)) else int(v) for m, v in stats.items()}
            for k, stats in per_entity.items()
            if k in ALL_ENTITIES
        },
    }


def load_config(path: str | None) -> dict[str, Any]:
    if not path:
        return {}
    return yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Train a Pure-AI invoice KIE model.")
    parser.add_argument("--config", type=str, default=None, help="Optional YAML config file.")
    parser.add_argument("--arch", choices=["bilstm_crf", "lilt_multihead", "layoutlmv3_multihead"], default=None)
    parser.add_argument("--backbone", type=str, default=None)
    parser.add_argument("--model-id", type=str, default=None)
    parser.add_argument("--data-dir", type=str, default=None)
    parser.add_argument("--output-dir", type=str, default=None)
    parser.add_argument("--epochs", type=int, default=None)
    parser.add_argument("--batch-size", type=int, default=None)
    parser.add_argument("--grad-accum", type=int, default=None)
    parser.add_argument("--lr", type=float, default=None)
    parser.add_argument("--weight-decay", type=float, default=None)
    parser.add_argument("--warmup-ratio", type=float, default=None)
    parser.add_argument("--max-length", type=int, default=None)
    parser.add_argument("--max-train-docs", type=int, default=None)
    parser.add_argument("--max-val-docs", type=int, default=None)
    parser.add_argument("--doctype-weight", type=float, default=None)
    parser.add_argument("--row-weight", type=float, default=None)
    parser.add_argument("--no-row-head", action="store_true")
    parser.add_argument("--no-crf", action="store_true")
    parser.add_argument("--grad-checkpointing", action="store_true")
    parser.add_argument("--no-grad-checkpointing", action="store_true")
    parser.add_argument("--freeze-backbone-layers", type=int, default=None, help="Freeze embeddings + bottom N transformer layers for fast 4GB-VRAM local fine-tuning.")
    parser.add_argument("--aug-prob", type=float, default=None)
    parser.add_argument("--patience", type=int, default=None)
    parser.add_argument("--seed", type=int, default=None)
    args = parser.parse_args(argv)

    cfg = {
        "arch": "bilstm_crf",
        "backbone": DEFAULT_LILT_BACKBONE,
        "data_dir": "data/ml_datasets/v2",
        "epochs": 12,
        "batch_size": 16,
        "grad_accum": 1,
        "lr": 2e-3,
        "weight_decay": 1e-2,
        "warmup_ratio": 0.1,
        "max_length": 512,
        "doctype_weight": 0.3,
        "row_weight": 0.4,
        "use_row_head": True,
        "use_crf": True,
        "grad_checkpointing": False,
        "freeze_backbone_layers": 0,
        "aug_prob": 0.5,
        "patience": 4,
        "seed": 42,
        "max_train_docs": None,
        "max_val_docs": None,
        **load_config(args.config),
    }
    for key in (
        "arch", "backbone", "model_id", "data_dir", "output_dir", "epochs", "batch_size",
        "grad_accum", "lr", "weight_decay", "warmup_ratio", "max_length", "max_train_docs",
        "max_val_docs", "doctype_weight", "row_weight", "aug_prob", "patience", "seed",
        "freeze_backbone_layers",
    ):
        val = getattr(args, key)
        if val is not None:
            cfg[key] = val
    if args.no_row_head:
        cfg["use_row_head"] = False
    if args.no_crf:
        cfg["use_crf"] = False
    if args.grad_checkpointing:
        cfg["grad_checkpointing"] = True
    if args.no_grad_checkpointing:
        cfg["grad_checkpointing"] = False

    arch = str(cfg["arch"])
    model_id = str(cfg.get("model_id") or f"{arch}-v1")
    out_dir = Path(cfg.get("output_dir") or f"artifacts/models/{model_id}")
    out_dir.mkdir(parents=True, exist_ok=True)
    data_dir = Path(cfg["data_dir"])

    _seed_everything(int(cfg["seed"]))
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")
    use_amp = device.type == "cuda" and arch != "bilstm_crf"
    print(f"Training {model_id} (arch={arch}) on {device} (amp={use_amp})", file=sys.stderr)

    train_docs = read_jsonl(data_dir / "train.jsonl")
    val_docs = read_jsonl(data_dir / "val.jsonl")
    if cfg["max_train_docs"]:
        train_docs = train_docs[: int(cfg["max_train_docs"])]
    if cfg["max_val_docs"]:
        val_docs = val_docs[: int(cfg["max_val_docs"])]

    train_items = _flatten_pages(train_docs)
    val_items = _flatten_pages(val_docs)
    print(f"Loaded {len(train_docs)} train docs ({len(train_items)} pages), {len(val_docs)} val docs ({len(val_items)} pages).", file=sys.stderr)

    tokenizer = None
    vocab = None
    model_kwargs: dict[str, Any] = {}

    if arch == "bilstm_crf":
        vocab = build_bilstm_vocab(train_docs, max_words=20000, min_freq=2, max_char_len=20)
        (out_dir / "vocab.json").write_text(json.dumps(vocab, ensure_ascii=False), encoding="utf-8")
        model_kwargs = {
            "vocab_size": len(vocab["word2id"]),
            "char_vocab_size": len(vocab["char2id"]),
            "num_labels": NUM_BIO_LABELS,
            "num_doctypes": NUM_DOCUMENT_TYPES,
            "use_crf": bool(cfg["use_crf"]),
            "use_row_head": bool(cfg["use_row_head"]),
        }
        model: nn.Module = LayoutBiLstmCrf(**model_kwargs).to(device)
        train_ds: Dataset = BiLstmPageDataset(train_items, vocab, augment=True, aug_prob=float(cfg["aug_prob"]), seed=int(cfg["seed"]))
        val_ds: Dataset = BiLstmPageDataset(val_items, vocab, augment=False)
        collate_fn = _collate_bilstm
        license_str = "MIT (trained from scratch, zero pretrained weights)"
        commercial_safe = True
        backbone_name = None
    else:
        from transformers import AutoTokenizer

        backbone_name = str(cfg["backbone"])
        tokenizer = AutoTokenizer.from_pretrained(backbone_name, add_prefix_space=True, use_fast=True)
        tok_dir = out_dir / "tokenizer"
        tokenizer.save_pretrained(str(tok_dir))
        # Also save tokenizer.json directly at model_dir root for inference_runtime.py
        if (tok_dir / "tokenizer.json").is_file():
            (out_dir / "tokenizer.json").write_bytes((tok_dir / "tokenizer.json").read_bytes())
        else:
            tokenizer.backend_tokenizer.save(str(out_dir / "tokenizer.json"))

        if arch == "layoutlmv3_multihead":
            from ml.models.layoutlmv3_multihead import LAYOUTLMV3_LICENSE, LayoutLMv3MultiHead

            model_kwargs = {
                "backbone_name": backbone_name,
                "num_labels": NUM_BIO_LABELS,
                "num_doctypes": NUM_DOCUMENT_TYPES,
                "gradient_checkpointing": bool(cfg["grad_checkpointing"]),
                "use_row_head": bool(cfg["use_row_head"]),
            }
            model = LayoutLMv3MultiHead(**model_kwargs).to(device)
            license_str = LAYOUTLMV3_LICENSE
            commercial_safe = False
        else:
            model_kwargs = {
                "backbone_name": backbone_name,
                "num_labels": NUM_BIO_LABELS,
                "num_doctypes": NUM_DOCUMENT_TYPES,
                "gradient_checkpointing": bool(cfg["grad_checkpointing"]),
                "use_row_head": bool(cfg["use_row_head"]),
                "pretrained": True,
            }
            model = LiLTMultiHead(**model_kwargs).to(device)
            is_lilt = "lilt" in backbone_name.lower()
            license_str = "MIT (SCUT-DLVCLab/lilt-roberta-en-base)" if is_lilt else "Verify backbone license"
            commercial_safe = is_lilt
        if int(cfg.get("freeze_backbone_layers") or 0) > 0:
            n_freeze = int(cfg["freeze_backbone_layers"])
            for p in model.backbone.parameters():
                p.requires_grad = False
            layers = getattr(getattr(model.backbone, "encoder", None), "layer", None)
            if layers is not None and n_freeze < len(layers):
                for layer in layers[n_freeze:]:
                    for p in layer.parameters():
                        p.requires_grad = True
            print(f"Froze embeddings + bottom {n_freeze} transformer layers (keeping top layers + 3 heads trainable).", file=sys.stderr, flush=True)
        train_ds = TransformerPageDataset(
            train_items, tokenizer, max_length=int(cfg["max_length"]), augment=True, aug_prob=float(cfg["aug_prob"]), seed=int(cfg["seed"])
        )
        val_ds = TransformerPageDataset(val_items, tokenizer, max_length=int(cfg["max_length"]), augment=False)
        collate_fn = _collate_transformer

    total_params = sum(p.numel() for p in model.parameters())
    trainable_params = sum(p.numel() for p in model.parameters() if p.requires_grad)
    print(f"Parameters: {total_params:,} total ({trainable_params:,} trainable).", file=sys.stderr)

    train_loader = DataLoader(train_ds, batch_size=int(cfg["batch_size"]), shuffle=True, collate_fn=collate_fn, num_workers=0)
    val_loader = DataLoader(val_ds, batch_size=max(1, int(cfg["batch_size"]) * 2), shuffle=False, collate_fn=collate_fn, num_workers=0)

    epochs = int(cfg["epochs"])
    grad_accum = max(1, int(cfg["grad_accum"]))
    total_optim_steps = max(1, math.ceil(len(train_loader) / grad_accum) * epochs)
    warmup_steps = int(total_optim_steps * float(cfg["warmup_ratio"]))

    optimizer = torch.optim.AdamW(
        [p for p in model.parameters() if p.requires_grad],
        lr=float(cfg["lr"]),
        weight_decay=float(cfg["weight_decay"]),
    )

    def lr_lambda(step: int) -> float:
        if step < warmup_steps:
            return float(step + 1) / float(max(1, warmup_steps))
        progress = float(step - warmup_steps) / float(max(1, total_optim_steps - warmup_steps))
        return max(0.02, 0.5 * (1.0 + math.cos(math.pi * progress)))

    scheduler = torch.optim.lr_scheduler.LambdaLR(optimizer, lr_lambda)
    scaler = torch.amp.GradScaler("cuda", enabled=use_amp)

    history: list[dict[str, Any]] = []
    best_score = -1.0
    best_epoch = 0
    best_metrics: dict[str, Any] = {}
    no_improve = 0
    started_at = datetime.now(timezone.utc).isoformat(timespec="seconds")
    t0 = time.perf_counter()
    rng = random.Random(int(cfg["seed"]) + 7)

    for epoch in range(1, epochs + 1):
        ep_start = time.perf_counter()
        model.train()
        optimizer.zero_grad(set_to_none=True)
        running_loss = 0.0
        steps = 0

        for step_idx, batch in enumerate(train_loader, start=1):
            with torch.amp.autocast("cuda", dtype=torch.float16, enabled=use_amp):
                loss, _, _, _, _ = _forward_and_loss(
                    arch,
                    model,
                    batch,
                    device,
                    doctype_weight=float(cfg["doctype_weight"]),
                    row_weight=float(cfg["row_weight"]),
                    rng=rng,
                )
                scaled_loss = loss / grad_accum
            scaler.scale(scaled_loss).backward()
            running_loss += float(loss.item())
            steps += 1

            if step_idx % grad_accum == 0 or step_idx == len(train_loader):
                scaler.unscale_(optimizer)
                torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
                scale_before = scaler.get_scale() if use_amp else 1.0
                scaler.step(optimizer)
                scaler.update()
                optimizer.zero_grad(set_to_none=True)
                if not use_amp or scaler.get_scale() >= scale_before:
                    scheduler.step()
            if step_idx % 100 == 0 or step_idx == len(train_loader):
                print(
                    f"  [Epoch {epoch:02d}/{epochs:02d}] step {step_idx}/{len(train_loader)} "
                    f"avg_loss={running_loss / steps:.4f} elapsed={time.perf_counter() - ep_start:.1f}s",
                    file=sys.stderr,
                    flush=True,
                )

        val_metrics = evaluate_epoch(
            arch,
            model,
            val_loader,
            device,
            doctype_weight=float(cfg["doctype_weight"]),
            row_weight=float(cfg["row_weight"]),
        )
        ep_sec = round(time.perf_counter() - ep_start, 2)
        row = {
            "epoch": epoch,
            "train_loss": round(running_loss / max(1, steps), 5),
            "lr": round(optimizer.param_groups[0]["lr"], 8),
            "epoch_seconds": ep_sec,
            **{k: v for k, v in val_metrics.items() if k != "val_per_entity"},
        }
        history.append(row)
        (out_dir / "history.json").write_text(json.dumps(history, indent=2), encoding="utf-8")
        print(
            f"Epoch {epoch:02d}/{epochs:02d} ({ep_sec:.1f}s) | "
            f"train_loss={row['train_loss']:.4f} | val_loss={row['val_loss']:.4f} | "
            f"macro_f1={row['val_macro_f1']:.4f} | micro_f1={row['val_micro_f1']:.4f} | "
            f"row_f1={row['val_row_pair_f1']:.4f} | dt_acc={row['val_doctype_acc']:.4f}",
            file=sys.stderr,
        )

        score = float(val_metrics["val_macro_f1"])
        if score > best_score:
            best_score = score
            best_epoch = epoch
            best_metrics = val_metrics
            no_improve = 0
            torch.save(
                {
                    "arch": arch,
                    "model_id": model_id,
                    "model_kwargs": {k: v for k, v in model_kwargs.items() if k != "pretrained"},
                    "state_dict": model.state_dict(),
                    "best_epoch": best_epoch,
                    "best_macro_f1": best_score,
                },
                out_dir / "best.pt",
            )
            if arch == "bilstm_crf" and getattr(model, "crf", None) is not None:
                (out_dir / "crf_transitions.json").write_text(
                    json.dumps(model.crf.export_params()), encoding="utf-8"
                )
        else:
            no_improve += 1
            if no_improve >= int(cfg["patience"]):
                print(f"Early stopping triggered at epoch {epoch} (best epoch {best_epoch}).", file=sys.stderr)
                break

    total_sec = round(time.perf_counter() - t0, 2)
    runtime_config: dict[str, Any] = {
        "model_id": model_id,
        "architecture": arch,
        "backbone": backbone_name,
        "num_labels": NUM_BIO_LABELS,
        "num_doctypes": NUM_DOCUMENT_TYPES,
        "id2label": {str(k): v for k, v in ID2LABEL.items()},
        "id2doctype": {str(k): v for k, v in ID2DOCTYPE.items()},
        "use_row_head": bool(cfg["use_row_head"]),
        "use_crf": bool(cfg["use_crf"]) if arch == "bilstm_crf" else False,
        "max_length": int(cfg["max_length"]),
        "stride": 128,
        "onnx_file": "model.onnx",
    }
    if tokenizer is not None:
        runtime_config["cls_token_id"] = int(tokenizer.cls_token_id)
        runtime_config["sep_token_id"] = int(tokenizer.sep_token_id)
        runtime_config["pad_token_id"] = int(tokenizer.pad_token_id)

    (out_dir / "config.json").write_text(json.dumps(runtime_config, indent=2), encoding="utf-8")
    (out_dir / "history.json").write_text(json.dumps(history, indent=2), encoding="utf-8")

    ds_stats_path = data_dir / "dataset_stats.json"
    ds_version = None
    if ds_stats_path.is_file():
        ds_version = json.loads(ds_stats_path.read_text(encoding="utf-8")).get("dataset_version")

    model_card = {
        "model_id": model_id,
        "architecture": arch,
        "backbone": backbone_name,
        "license": license_str,
        "commercial_safe": commercial_safe,
        "parameters_total": total_params,
        "parameters_trainable": trainable_params,
        "trained_at": started_at,
        "training_duration_seconds": total_sec,
        "hardware": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "CPU",
        "torch_version": torch.__version__,
        "git_commit": _git_commit(),
        "dataset_version": ds_version or data_dir.name,
        "train_documents": len(train_docs),
        "val_documents": len(val_docs),
        "hyperparameters": {
            k: cfg[k]
            for k in ("epochs", "batch_size", "grad_accum", "lr", "weight_decay", "warmup_ratio", "max_length", "doctype_weight", "row_weight", "aug_prob", "seed", "use_row_head", "use_crf", "freeze_backbone_layers")
        },
        "best_epoch": best_epoch,
        "best_val_metrics": best_metrics,
        "labels": list(BIO_LABELS),
    }
    (out_dir / "model_card.json").write_text(json.dumps(model_card, indent=2), encoding="utf-8")
    print(f"Saved best checkpoint and metadata to {out_dir} (best macro_f1={best_score:.4f} at epoch {best_epoch}, {total_sec}s).", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
