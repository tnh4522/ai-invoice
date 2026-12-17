"""Primary commercial-safe model: LiLT-RoBERTa-en-base (MIT) + 3 custom KIE heads."""

from __future__ import annotations

import torch
import torch.nn as nn
from transformers import AutoConfig, AutoModel

from invoice_intake.labels import NUM_BIO_LABELS, NUM_DOCUMENT_TYPES

from .row_grouping import PairwiseRowHead

DEFAULT_LILT_BACKBONE = "SCUT-DLVCLab/lilt-roberta-en-base"


class LiLTMultiHead(nn.Module):
    """Language-Independent Layout Transformer with BIO2, DocType, and Pairwise Row heads."""

    def __init__(
        self,
        *,
        backbone_name: str = DEFAULT_LILT_BACKBONE,
        num_labels: int = NUM_BIO_LABELS,
        num_doctypes: int = NUM_DOCUMENT_TYPES,
        dropout: float = 0.15,
        gradient_checkpointing: bool = False,
        use_row_head: bool = True,
        pretrained: bool = True,
    ) -> None:
        super().__init__()
        self.backbone_name = backbone_name
        if pretrained:
            self.backbone = AutoModel.from_pretrained(backbone_name)
            self.backbone_config = self.backbone.config
        else:
            self.backbone_config = AutoConfig.from_pretrained(backbone_name)
            self.backbone = AutoModel.from_config(self.backbone_config)

        if gradient_checkpointing and hasattr(self.backbone, "gradient_checkpointing_enable"):
            try:
                self.backbone.gradient_checkpointing_enable(gradient_checkpointing_kwargs={"use_reentrant": False})
            except TypeError:
                self.backbone.gradient_checkpointing_enable()

        self.hidden_dim = int(self.backbone_config.hidden_size)
        self.drop = nn.Dropout(dropout)
        self.bio_head = nn.Linear(self.hidden_dim, num_labels)
        self.doctype_attn = nn.Linear(self.hidden_dim, 1)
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
    ) -> tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        b = bbox.clamp(0, 1000)
        x0 = b[..., 0]
        y0 = b[..., 1]
        x1 = torch.maximum(x0, b[..., 2])
        y1 = torch.maximum(y0, b[..., 3])
        safe_bbox = torch.stack([x0, y0, x1, y1], dim=-1)
        outputs = self.backbone(
            input_ids=input_ids,
            bbox=safe_bbox,
            attention_mask=attention_mask,
            return_dict=True,
        )
        seq_out = outputs.last_hidden_state  # [B, S, H]
        h = self.drop(seq_out)
        bio_logits = self.bio_head(h)

        # Masked attention pooling for document-type classification.
        attn_scores = self.doctype_attn(h).squeeze(-1)  # [B, S]
        attn_scores = attn_scores.masked_fill(attention_mask == 0, -1e4)
        attn_weights = torch.softmax(attn_scores.float(), dim=-1).to(h.dtype).unsqueeze(-1)
        pooled = (h * attn_weights).sum(dim=1)
        doctype_logits = self.doctype_head(pooled)
        return bio_logits, doctype_logits, seq_out
