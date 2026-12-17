"""From-scratch Layout-BiLSTM-CRF baseline (Char-CNN + Word + 2D BBox + Shape + BiLSTM + CRF)."""

from __future__ import annotations

from collections import Counter
from typing import Any, Iterable

import torch
import torch.nn as nn

from invoice_intake.features import TOKEN_EXTRA_FEAT_DIM
from invoice_intake.labels import NUM_BIO_LABELS, NUM_DOCUMENT_TYPES

from .losses import LinearChainCRF
from .row_grouping import PairwiseRowHead

PAD_TOKEN = "<PAD>"
UNK_TOKEN = "<UNK>"


def build_bilstm_vocab(
    docs: Iterable[Any],
    *,
    max_words: int = 20000,
    min_freq: int = 2,
    max_char_len: int = 20,
) -> dict[str, Any]:
    """Build word and character vocabularies strictly from the training split."""
    word_counts: Counter[str] = Counter()
    char_counts: Counter[str] = Counter()
    for doc in docs:
        for page in doc.pages:
            for w in page.words:
                word_counts[w.lower()] += 1
                for ch in w:
                    char_counts[ch] += 1

    word2id = {PAD_TOKEN: 0, UNK_TOKEN: 1}
    for word, cnt in word_counts.most_common(max_words):
        if cnt < min_freq:
            break
        if word not in word2id:
            word2id[word] = len(word2id)

    char2id = {PAD_TOKEN: 0, UNK_TOKEN: 1}
    for ch, cnt in char_counts.most_common(256):
        if cnt < 1:
            break
        if ch not in char2id:
            char2id[ch] = len(char2id)

    return {
        "word2id": word2id,
        "char2id": char2id,
        "max_char_len": max_char_len,
        "pad_word_id": 0,
        "unk_word_id": 1,
        "pad_char_id": 0,
        "unk_char_id": 1,
    }


class CharCNN(nn.Module):
    """Multi-kernel character CNN (k=3, k=5) implemented via padded n-gram GEMM.

    Mathematically identical to Conv1d(padding=k//2) + max-pool, while avoiding cuDNN 9.x's
    multi-GB backward workspace bug on large flattened (B*L) batches and exporting cleanly to ONNX.
    """

    def __init__(self, char_vocab_size: int, char_emb_dim: int = 32, out_dim: int = 64) -> None:
        super().__init__()
        self.emb = nn.Embedding(char_vocab_size, char_emb_dim, padding_idx=0)
        half = out_dim // 2
        self.proj3 = nn.Linear(char_emb_dim * 3, half)
        self.proj5 = nn.Linear(char_emb_dim * 5, out_dim - half)

    def forward(self, char_ids: torch.Tensor) -> torch.Tensor:
        # char_ids: [B, L, C]
        bsz, seq_len, char_len = char_ids.shape
        x = self.emb(char_ids.reshape(bsz * seq_len, char_len))  # [B*L, C, E]
        pad1 = torch.zeros_like(x[:, :1, :])
        xp3 = torch.cat([pad1, x, pad1], dim=1)
        g3 = torch.cat([xp3[:, 0:char_len, :], xp3[:, 1 : char_len + 1, :], xp3[:, 2 : char_len + 2, :]], dim=-1)
        c3 = torch.relu(self.proj3(g3)).max(dim=1).values

        pad2 = torch.zeros_like(x[:, :2, :])
        xp5 = torch.cat([pad2, x, pad2], dim=1)
        g5 = torch.cat(
            [
                xp5[:, 0:char_len, :],
                xp5[:, 1 : char_len + 1, :],
                xp5[:, 2 : char_len + 2, :],
                xp5[:, 3 : char_len + 3, :],
                xp5[:, 4 : char_len + 4, :],
            ],
            dim=-1,
        )
        c5 = torch.relu(self.proj5(g5)).max(dim=1).values
        return torch.cat([c3, c5], dim=-1).reshape(bsz, seq_len, -1)


class LayoutBiLstmCrf(nn.Module):
    """Self-authored from-scratch KIE model (zero pretrained weights, MIT-safe)."""

    def __init__(
        self,
        *,
        vocab_size: int,
        char_vocab_size: int,
        num_labels: int = NUM_BIO_LABELS,
        num_doctypes: int = NUM_DOCUMENT_TYPES,
        word_emb_dim: int = 128,
        char_emb_dim: int = 32,
        char_out_dim: int = 64,
        spatial_dim: int = 16,
        extra_proj_dim: int = 32,
        lstm_hidden: int = 160,
        lstm_layers: int = 2,
        dropout: float = 0.25,
        use_crf: bool = True,
        use_row_head: bool = True,
    ) -> None:
        super().__init__()
        self.hidden_dim = lstm_hidden * 2
        self.use_crf = use_crf

        self.word_emb = nn.Embedding(vocab_size, word_emb_dim, padding_idx=0)
        self.char_cnn = CharCNN(char_vocab_size, char_emb_dim=char_emb_dim, out_dim=char_out_dim)
        self.x_emb = nn.Embedding(1001, spatial_dim)
        self.y_emb = nn.Embedding(1001, spatial_dim)
        self.w_emb = nn.Embedding(1001, spatial_dim)
        self.h_emb = nn.Embedding(1001, spatial_dim)
        self.extra_proj = nn.Sequential(
            nn.Linear(TOKEN_EXTRA_FEAT_DIM, extra_proj_dim),
            nn.LayerNorm(extra_proj_dim),
            nn.GELU(),
        )

        in_dim = word_emb_dim + char_out_dim + spatial_dim * 6 + extra_proj_dim
        self.in_drop = nn.Dropout(dropout)
        self.lstm = nn.LSTM(
            input_size=in_dim,
            hidden_size=lstm_hidden,
            num_layers=lstm_layers,
            batch_first=True,
            bidirectional=True,
            dropout=dropout if lstm_layers > 1 else 0.0,
        )
        self.out_norm = nn.LayerNorm(self.hidden_dim)
        self.out_drop = nn.Dropout(dropout)
        self.bio_head = nn.Linear(self.hidden_dim, num_labels)
        self.doctype_head = nn.Sequential(
            nn.Linear(self.hidden_dim, 128),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(128, num_doctypes),
        )
        self.crf = LinearChainCRF(num_labels) if use_crf else None
        self.row_head = PairwiseRowHead(self.hidden_dim, mlp_dim=192, dropout=dropout) if use_row_head else None

    def forward(
        self,
        word_ids: torch.Tensor,
        char_ids: torch.Tensor,
        bboxes: torch.Tensor,
        extra_feats: torch.Tensor,
        attention_mask: torch.Tensor,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        b = bboxes.clamp(0, 1000)
        x0, y0, x1, y1 = b[..., 0], b[..., 1], b[..., 2], b[..., 3]
        bw = (x1 - x0).clamp(0, 1000)
        bh = (y1 - y0).clamp(0, 1000)
        spatial = torch.cat(
            [
                self.x_emb(x0),
                self.y_emb(y0),
                self.x_emb(x1),
                self.y_emb(y1),
                self.w_emb(bw),
                self.h_emb(bh),
            ],
            dim=-1,
        )
        x = torch.cat(
            [self.word_emb(word_ids), self.char_cnn(char_ids), spatial, self.extra_proj(extra_feats)],
            dim=-1,
        )
        x = self.in_drop(x)

        if not torch.onnx.is_in_onnx_export() and word_ids.size(0) > 1:
            lengths = attention_mask.long().sum(dim=1).clamp(min=1).cpu()
            packed = nn.utils.rnn.pack_padded_sequence(x, lengths, batch_first=True, enforce_sorted=False)
            packed_out, _ = self.lstm(packed)
            h, _ = nn.utils.rnn.pad_packed_sequence(packed_out, batch_first=True, total_length=word_ids.size(1))
        else:
            h, _ = self.lstm(x)

        h = self.out_drop(self.out_norm(h))
        bio_emissions = self.bio_head(h)

        mask_f = attention_mask.unsqueeze(-1).to(h.dtype)
        pooled = (h * mask_f).sum(dim=1) / mask_f.sum(dim=1).clamp(min=1.0)
        doctype_logits = self.doctype_head(pooled)
        return bio_emissions, doctype_logits, h
