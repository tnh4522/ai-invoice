"""Post-hoc temperature scaling calibration on validation logits (BIO2 + DocType + Row)."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import random
import sys
from typing import Any

import numpy as np
from scipy.optimize import minimize_scalar
import torch
from torch.utils.data import DataLoader

from invoice_intake.features import span_pair_geom_features
from ml.data.schema import read_jsonl
from ml.models.bilstm_crf import LayoutBiLstmCrf
from ml.models.lilt_multihead import LiLTMultiHead
from ml.models.row_grouping import extract_gold_line_spans
from ml.train import (
    BiLstmPageDataset,
    TransformerPageDataset,
    _collate_bilstm,
    _collate_transformer,
    _flatten_pages,
)


def _nll_multiclass(logits: np.ndarray, targets: np.ndarray, temp: float) -> float:
    t = max(0.05, min(10.0, float(temp)))
    scaled = logits.astype(np.float64, copy=False) / t
    scaled = scaled - np.max(scaled, axis=-1, keepdims=True)
    log_probs = scaled - np.log(np.sum(np.exp(scaled), axis=-1, keepdims=True))
    return float(-np.mean(log_probs[np.arange(len(targets)), targets]))


def _ece_multiclass(logits: np.ndarray, targets: np.ndarray, temp: float, bins: int = 10) -> float:
    t = max(0.05, min(10.0, float(temp)))
    scaled = logits / t
    scaled -= np.max(scaled, axis=-1, keepdims=True)
    probs = np.exp(scaled) / np.sum(np.exp(scaled), axis=-1, keepdims=True)
    confs = np.max(probs, axis=-1)
    preds = np.argmax(probs, axis=-1)
    correct = (preds == targets).astype(np.float64)
    ece = 0.0
    n = len(targets)
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        mask = (confs >= lo) & (confs < hi if b < bins - 1 else confs <= hi)
        if np.any(mask):
            ece += (np.sum(mask) / n) * abs(np.mean(correct[mask]) - np.mean(confs[mask]))
    return float(ece)


def _nll_binary(logits: np.ndarray, targets: np.ndarray, temp: float) -> float:
    t = max(0.05, min(10.0, float(temp)))
    z = logits.astype(np.float64, copy=False) / t
    loss = np.maximum(z, 0.0) - z * targets.astype(np.float64, copy=False) + np.log1p(np.exp(-np.abs(z)))
    return float(np.mean(loss))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fit temperature scaling on the validation split.")
    parser.add_argument("--model-dir", type=str, required=True)
    parser.add_argument("--data-dir", type=str, default="data/ml_datasets/v2")
    parser.add_argument("--max-val-docs", type=int, default=800)
    args = parser.parse_args(argv)

    model_dir = Path(args.model_dir)
    ckpt = torch.load(model_dir / "best.pt", map_location="cpu", weights_only=False)
    arch = ckpt["arch"]
    kwargs = dict(ckpt["model_kwargs"])
    device = torch.device("cuda" if torch.cuda.is_available() else "cpu")

    val_docs = read_jsonl(Path(args.data_dir) / "val.jsonl")[: args.max_val_docs]
    val_items = [(d, p) for d, p in _flatten_pages(val_docs) if d.dataset == "synth_v2"]

    if arch == "bilstm_crf":
        vocab = json.loads((model_dir / "vocab.json").read_text(encoding="utf-8"))
        model = LayoutBiLstmCrf(**kwargs).to(device)
        ds = BiLstmPageDataset(val_items, vocab, augment=False)
        loader = DataLoader(ds, batch_size=32, shuffle=False, collate_fn=_collate_bilstm)
    else:
        from transformers import AutoTokenizer

        tok_src = model_dir / "tokenizer" if (model_dir / "tokenizer").is_dir() else kwargs["backbone_name"]
        tokenizer = AutoTokenizer.from_pretrained(str(tok_src), add_prefix_space=True, use_fast=True)
        model = LiLTMultiHead(**kwargs, pretrained=False).to(device)
        ds = TransformerPageDataset(val_items, tokenizer, augment=False)
        loader = DataLoader(ds, batch_size=8, shuffle=False, collate_fn=_collate_transformer)

    model.load_state_dict(ckpt["state_dict"])
    model.eval()

    bio_logits_list: list[np.ndarray] = []
    bio_targets_list: list[np.ndarray] = []
    dt_logits_list: list[np.ndarray] = []
    dt_targets_list: list[np.ndarray] = []
    row_logits_list: list[np.ndarray] = []
    row_targets_list: list[np.ndarray] = []
    rng = random.Random(7)

    with torch.no_grad():
        for batch in loader:
            mask = batch["attention_mask"].to(device)
            if arch == "bilstm_crf":
                b_log, d_log, hid = model(
                    batch["word_ids"].to(device),
                    batch["char_ids"].to(device),
                    batch["bboxes"].to(device),
                    batch["extra_feats"].to(device),
                    mask,
                )
            else:
                b_log, d_log, hid = model(
                    batch["input_ids"].to(device),
                    batch["bbox"].to(device),
                    mask,
                )
            labels = batch["labels"]
            b_np = b_log.float().cpu().numpy()
            l_np = labels.numpy()
            valid = l_np != -100
            if np.any(valid):
                # Focus calibration heavily on non-O + random subset of O to avoid O-dominance.
                v_logits = b_np[valid]
                v_targets = l_np[valid]
                keep = v_targets != 0
                o_idxs = np.where(~keep)[0]
                if len(o_idxs) > int(keep.sum() * 1.5) and keep.sum() > 0:
                    chosen_o = rng.sample(o_idxs.tolist(), k=int(keep.sum() * 1.5))
                    keep[chosen_o] = True
                bio_logits_list.append(v_logits[keep])
                bio_targets_list.append(v_targets[keep])

            dt_logits_list.append(d_log.float().cpu().numpy())
            dt_targets_list.append(batch["doctypes"].numpy())

            if getattr(model, "row_head", None) is not None:
                for i in range(hid.size(0)):
                    if not batch["has_row_ids"][i]:
                        continue
                    tids = batch["raw_tag_ids"][i]
                    boxes = batch["raw_bboxes"][i]
                    rids = batch["raw_row_ids"][i]
                    if arch == "bilstm_crf":
                        wh = hid[i, : len(tids)].float()
                    else:
                        pos = torch.tensor(batch["first_sub_pos"][i], dtype=torch.long, device=device)
                        wh = hid[i, pos].float()
                    spans = extract_gold_line_spans(tids, boxes, rids)
                    if len(spans) <= 1 or len(spans) > 80:
                        continue
                    svecs = torch.stack([wh[idxs].mean(dim=0) for _, _, _, idxs in spans], dim=0)
                    pi, pj, ys, geoms = [], [], [], []
                    for a in range(len(spans)):
                        for b in range(a + 1, len(spans)):
                            pi.append(a)
                            pj.append(b)
                            ys.append(1.0 if spans[a][2] == spans[b][2] else 0.0)
                            geoms.append(span_pair_geom_features(spans[a][0], spans[a][1], spans[b][0], spans[b][1]))
                    hi, hj = svecs[pi], svecs[pj]
                    gt = torch.tensor(geoms, dtype=torch.float32, device=device)
                    pf = torch.cat([hi, hj, hi * hj, torch.abs(hi - hj), gt], dim=-1)
                    rl = model.row_head(pf).squeeze(-1).cpu().numpy()
                    row_logits_list.append(rl)
                    row_targets_list.append(np.asarray(ys, dtype=np.float32))

    bio_l = np.concatenate(bio_logits_list, axis=0)
    bio_y = np.concatenate(bio_targets_list, axis=0)
    res_bio = minimize_scalar(lambda x: _nll_multiclass(bio_l, bio_y, x), bounds=(0.1, 8.0), method="bounded")
    t_bio = float(res_bio.x)

    dt_l = np.concatenate(dt_logits_list, axis=0)
    dt_y = np.concatenate(dt_targets_list, axis=0)
    res_dt = minimize_scalar(lambda x: _nll_multiclass(dt_l, dt_y, x), bounds=(0.1, 8.0), method="bounded")
    t_dt = float(res_dt.x)

    t_row = 1.0
    row_threshold = 0.5
    if row_logits_list:
        row_l = np.concatenate(row_logits_list, axis=0)
        row_y = np.concatenate(row_targets_list, axis=0)
        res_row = minimize_scalar(lambda x: _nll_binary(row_l, row_y, x), bounds=(0.1, 8.0), method="bounded")
        t_row = float(res_row.x)
        probs = 1.0 / (1.0 + np.exp(-np.clip(row_l / t_row, -30, 30)))
        best_f1 = -1.0
        for th in np.linspace(0.25, 0.80, 23):
            p = (probs >= th).astype(np.float32)
            tp = float(np.sum((p == 1) & (row_y == 1)))
            fp = float(np.sum((p == 1) & (row_y == 0)))
            fn = float(np.sum((p == 0) & (row_y == 1)))
            f1 = (2 * tp / (2 * tp + fp + fn)) if (2 * tp + fp + fn) else 0.0
            if f1 > best_f1:
                best_f1 = f1
                row_threshold = round(float(th), 3)

    cal: dict[str, Any] = {
        "bio_temperature": round(t_bio, 4),
        "doctype_temperature": round(t_dt, 4),
        "row_temperature": round(t_row, 4),
        "row_threshold": row_threshold,
        "val_bio_ece_before": round(_ece_multiclass(bio_l, bio_y, 1.0), 4),
        "val_bio_ece_after": round(_ece_multiclass(bio_l, bio_y, t_bio), 4),
        "val_bio_nll_before": round(_nll_multiclass(bio_l, bio_y, 1.0), 4),
        "val_bio_nll_after": round(_nll_multiclass(bio_l, bio_y, t_bio), 4),
    }
    (model_dir / "calibration.json").write_text(json.dumps(cal, indent=2), encoding="utf-8")
    print(json.dumps(cal, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
