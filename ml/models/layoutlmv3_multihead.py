"""Optional NON-COMMERCIAL benchmark model: microsoft/layoutlmv3-base (CC BY-NC-SA 4.0).

Intended strictly for Colab research ablation comparing multimodal (text + 2D bbox + pixels)
against the MIT-licensed primary LiLT-RoBERTa-en-base model. Not default production weights.
"""

from __future__ import annotations

import torch
import torch.nn as nn
from transformers import AutoModel

from invoice_intake.labels import NUM_BIO_LABELS, NUM_DOCUMENT_TYPES

from .row_grouping import PairwiseRowHead

LAYOUTLMV3_BACKBONE = "microsoft/layoutlmv3-base"
LAYOUTLMV3_LICENSE = "CC-BY-NC-SA-4.0 (Non-Commercial benchmark only)"


class LayoutLMv3MultiHead(nn.Module):
    """LayoutLMv3-base multimodal wrapper (text + bbox + optional 224x224 page image patches)."""

    def __init__(
        self,
        *,
        backbone_name: str = LAYOUTLMV3_BACKBONE,
        num_labels: int = NUM_BIO_LABELS,
        num_doctypes: int = NUM_DOCUMENT_TYPES,
        dropout: float = 0.15,
        gradient_checkpointing: bool = True,
        use_row_head: bool = True,
    ) -> None:
        super().__init__()
        self.backbone_name = backbone_name
        self.backbone = AutoModel.from_pretrained(backbone_name)
        if gradient_checkpointing and hasattr(self.backbone, "gradient_checkpointing_enable"):
            try:
                self.backbone.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
            except TypeError:
                self.backbone.gradient_checkpointing_enable()
        self.hidden_dim = int(self.backbone.config.hidden_size)
        self.drop = nn.Dropout(dropout)
        self.bio_head = nn.Linear(self.hidden_dim, num_labels)
        self.doctype_head = nn.Sequential(
            nn.Linear(self.hidden_dim, 256),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(256, num_doctypes),
        )
        self.row_head = PairwiseRowHead(self.hidden_dim, mlp_dim=256, dropout=dropout) if use_row_head else None

    def forward(
        self,
        input_ids: torch.Tensor,
        bbox: torch.Tensor,
        attention_mask: torch.Tensor,
        pixel_values: torch.Tensor | None = None,
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        kwargs = {
            "input_ids": input_ids,
            "bbox": bbox.clamp(0, 1000),
            "attention_mask": attention_mask,
            "return_dict": True,
        }
        if pixel_values is not None:
            kwargs["pixel_values"] = pixel_values
        outputs = self.backbone(**kwargs)
        seq_len = input_ids.size(1)
        # Slice strictly the text tokens (LayoutLMv3 appends visual patch tokens when pixel_values is given).
        text_out = outputs.last_hidden_state[:, :seq_len, :]
        h = self.drop(text_out)
        bio_logits = self.bio_head(h)
        mask_f = attention_mask.unsqueeze(-1).to(h.dtype)
        pooled = (h * mask_f).sum(dim=1) / mask_f.sum(dim=1).clamp(min=1.0)
        doctype_logits = self.doctype_head(pooled)
        return bio_logits, doctype_logits, text_out
