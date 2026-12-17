"""Pairwise Biaffine/MLP same-row grouping head for invoice line-item reconstruction."""

from __future__ import annotations

import random
from typing import Sequence

import torch
import torch.nn as nn
import torch.nn.functional as F

from invoice_intake.features import PAIR_GEOM_FEAT_DIM, span_pair_geom_features
from invoice_intake.labels import ID2LABEL, LINE_ENTITIES


class PairwiseRowHead(nn.Module):
    """Binary classifier predicting P(same_row | span_i, span_j).

    Accepts a single concatenated tensor [P, 4 * hidden_dim + PAIR_GEOM_FEAT_DIM]
    so it exports cleanly to standalone row_head.onnx with dynamic batch axis P.
    """

    def __init__(self, hidden_dim: int, *, mlp_dim: int = 256, dropout: float = 0.15) -> None:
        super().__init__()
        self.hidden_dim = hidden_dim
        self.input_dim = 4 * hidden_dim + PAIR_GEOM_FEAT_DIM
        self.net = nn.Sequential(
            nn.Linear(self.input_dim, mlp_dim),
            nn.LayerNorm(mlp_dim),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(mlp_dim, mlp_dim // 2),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(mlp_dim // 2, 1),
        )

    def forward(self, pair_feats: torch.Tensor) -> torch.Tensor:
        return self.net(pair_feats)  # [P, 1]


def extract_gold_line_spans(
    tag_ids: Sequence[int],
    bboxes: Sequence[Sequence[int]],
    row_ids: Sequence[int | None],
) -> list[tuple[str, list[int], int, list[int]]]:
    """Return list of (entity, union_bbox, row_id, word_indices) for contiguous gold LINE_* spans."""
    spans: list[tuple[str, list[int], int, list[int]]] = []
    cur_ent: str | None = None
    cur_rid: int | None = None
    cur_idxs: list[int] = []

    def flush() -> None:
        nonlocal cur_ent, cur_rid, cur_idxs
        if cur_ent is not None and cur_rid is not None and cur_idxs:
            boxes = [bboxes[i] for i in cur_idxs]
            ubox = [
                min(b[0] for b in boxes),
                min(b[1] for b in boxes),
                max(b[2] for b in boxes),
                max(b[3] for b in boxes),
            ]
            spans.append((cur_ent, ubox, int(cur_rid), list(cur_idxs)))
        cur_ent = None
        cur_rid = None
        cur_idxs = []

    for idx, (tid, rid) in enumerate(zip(tag_ids, row_ids)):
        if tid < 0:
            flush()
            continue
        tag = ID2LABEL.get(int(tid), "O")
        if tag == "O" or "-" not in tag:
            flush()
            continue
        prefix, ent = tag.split("-", 1)
        if ent not in LINE_ENTITIES or rid is None:
            flush()
            continue
        if prefix == "B" or ent != cur_ent or int(rid) != cur_rid:
            flush()
            cur_ent = ent
            cur_rid = int(rid)
            cur_idxs = [idx]
        else:
            cur_idxs.append(idx)
    flush()
    return spans


def compute_row_grouping_loss(
    row_head: PairwiseRowHead,
    batch_word_hidden: list[torch.Tensor],
    batch_tag_ids: list[list[int]],
    batch_bboxes: list[list[list[int]]],
    batch_row_ids: list[list[int | None]],
    batch_has_row_ids: list[bool],
    *,
    max_neg_ratio: float = 4.0,
    max_pairs_total: int = 2048,
    rng: random.Random | None = None,
) -> tuple[torch.Tensor, int, int, int]:
    """Compute BCEWithLogitsLoss across gold line-item span pairs in a batch.

    Returns (loss, tp, fp, fn) at threshold 0.5 for live metric tracking.
    """
    device = next(row_head.parameters()).device
    feat_chunks: list[torch.Tensor] = []
    targets: list[float] = []
    local_rng = rng or random.Random(42)

    for hidden, tids, boxes, rids, has_rids in zip(
        batch_word_hidden, batch_tag_ids, batch_bboxes, batch_row_ids, batch_has_row_ids
    ):
        if not has_rids or hidden.size(0) == 0:
            continue
        spans = extract_gold_line_spans(tids, boxes, rids)
        if len(spans) <= 1:
            continue

        span_vecs = torch.stack([hidden[idxs].mean(dim=0) for _, _, _, idxs in spans], dim=0)
        pos_pairs: list[tuple[int, int]] = []
        neg_pairs: list[tuple[int, int]] = []
        m = len(spans)
        for i in range(m):
            for j in range(i + 1, m):
                if spans[i][2] == spans[j][2]:
                    pos_pairs.append((i, j))
                else:
                    neg_pairs.append((i, j))
        if not pos_pairs and not neg_pairs:
            continue

        if len(neg_pairs) > int(max(8, len(pos_pairs) * max_neg_ratio)):
            # Keep hard negatives (nearby rows) plus random negatives.
            neg_pairs.sort(key=lambda p: abs(spans[p[0]][1][1] - spans[p[1]][1][1]))
            keep_hard = min(len(neg_pairs), int(max(4, len(pos_pairs) * max_neg_ratio * 0.6)))
            keep_rand = min(len(neg_pairs) - keep_hard, int(max(4, len(pos_pairs) * max_neg_ratio * 0.4)))
            chosen_neg = neg_pairs[:keep_hard] + local_rng.sample(neg_pairs[keep_hard:], k=keep_rand)
        else:
            chosen_neg = neg_pairs

        selected = [(i, j, 1.0) for i, j in pos_pairs] + [(i, j, 0.0) for i, j in chosen_neg]
        if len(targets) + len(selected) > max_pairs_total:
            selected = selected[: max(0, max_pairs_total - len(targets))]
        if not selected:
            break

        idx_i = torch.tensor([p[0] for p in selected], dtype=torch.long, device=device)
        idx_j = torch.tensor([p[1] for p in selected], dtype=torch.long, device=device)
        hi = span_vecs[idx_i]
        hj = span_vecs[idx_j]
        geom = torch.tensor(
            [span_pair_geom_features(spans[i][0], spans[i][1], spans[j][0], spans[j][1]) for i, j, _ in selected],
            dtype=hi.dtype,
            device=device,
        )
        feat_chunks.append(torch.cat([hi, hj, hi * hj, torch.abs(hi - hj), geom], dim=-1))
        targets.extend(p[2] for p in selected)

    if not feat_chunks:
        zero = sum((p.sum() for p in row_head.parameters()), torch.tensor(0.0, device=device)) * 0.0
        return zero, 0, 0, 0

    pair_feats = torch.cat(feat_chunks, dim=0)
    y = torch.tensor(targets, dtype=torch.float32, device=device)
    logits = row_head(pair_feats).squeeze(-1).float()
    pos_count = float(y.sum().item())
    neg_count = float(len(y) - pos_count)
    pos_weight = torch.tensor(min(5.0, neg_count / max(1.0, pos_count)), device=device)
    loss = F.binary_cross_entropy_with_logits(logits, y, pos_weight=pos_weight)

    with torch.no_grad():
        preds = (torch.sigmoid(logits) >= 0.5).float()
        tp = int(((preds == 1) & (y == 1)).sum().item())
        fp = int(((preds == 1) & (y == 0)).sum().item())
        fn = int(((preds == 0) & (y == 1)).sum().item())
    return loss, tp, fp, fn
