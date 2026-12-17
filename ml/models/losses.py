"""Pure-PyTorch Linear-Chain CRF and exact partial-label (masked) BIO2 cross-entropy."""

from __future__ import annotations

import torch
import torch.nn as nn
import torch.nn.functional as F

from invoice_intake.labels import BIO_LABELS, NUM_BIO_LABELS


def masked_bio_cross_entropy(
    logits: torch.Tensor,
    labels: torch.Tensor,
    label_mask: torch.Tensor | None = None,
    *,
    ignore_index: int = -100,
) -> torch.Tensor:
    """Exact marginal cross-entropy supporting partially annotated datasets (e.g. CORD, FATURA).

    Args:
        logits: [B, L, C] unnormalized token logits.
        labels: [B, L] target tag IDs (0 == 'O', ignore_index for pad/subword tails).
        label_mask: optional [B, C] bool tensor (True = tag is annotated in this document's dataset).
            When a document has unannotated entities U, an observed 'O' token may belong to
            {O} U {unannotated tags}, so we maximize log(sum_{c in {O} union U} softmax(z)_c).
    """
    valid = labels != ignore_index
    if not torch.any(valid):
        return logits.sum() * 0.0

    if label_mask is None or bool(torch.all(label_mask)):
        return F.cross_entropy(
            logits.reshape(-1, logits.size(-1)),
            labels.reshape(-1),
            ignore_index=ignore_index,
            reduction="mean",
        )

    bsz, seq_len, num_classes = logits.shape
    log_z = torch.logsumexp(logits, dim=-1)  # [B, L]
    safe_labels = labels.clamp(min=0)
    target_logit = logits.gather(dim=-1, index=safe_labels.unsqueeze(-1)).squeeze(-1)  # [B, L]

    # For observed 'O' tokens (label == 0), marginalize over 'O' and all unannotated tags (~label_mask).
    unannotated = (~label_mask.bool()).unsqueeze(1).expand(bsz, seq_len, num_classes)  # [B, L, C]
    o_or_unann = unannotated.clone()
    o_or_unann[:, :, 0] = True
    masked_logits = logits.masked_fill(~o_or_unann, -1e4)
    o_marginal_logit = torch.logsumexp(masked_logits, dim=-1)  # [B, L]

    is_o = labels == 0
    numerator = torch.where(is_o, o_marginal_logit, target_logit)
    nll = log_z - numerator
    nll = nll * valid.to(nll.dtype)
    return nll.sum() / valid.sum().clamp(min=1)


class LinearChainCRF(nn.Module):
    """Vectorized batch-first Linear-Chain CRF with BIO2-aware transition initialization."""

    def __init__(self, num_tags: int = NUM_BIO_LABELS, *, init_bio_constraints: bool = True) -> None:
        super().__init__()
        self.num_tags = num_tags
        # transitions[i, j] = score of moving from tag i -> tag j.
        self.transitions = nn.Parameter(torch.empty(num_tags, num_tags))
        self.start_transitions = nn.Parameter(torch.empty(num_tags))
        self.end_transitions = nn.Parameter(torch.empty(num_tags))
        self.reset_parameters(init_bio_constraints=init_bio_constraints)

    def reset_parameters(self, *, init_bio_constraints: bool = True) -> None:
        nn.init.uniform_(self.transitions, -0.1, 0.1)
        nn.init.uniform_(self.start_transitions, -0.1, 0.1)
        nn.init.uniform_(self.end_transitions, -0.1, 0.1)
        if init_bio_constraints and self.num_tags == len(BIO_LABELS):
            with torch.no_grad():
                for j, tag_j in enumerate(BIO_LABELS):
                    if tag_j.startswith("I-"):
                        self.start_transitions[j] = -10.0
                    for i, tag_i in enumerate(BIO_LABELS):
                        if tag_j.startswith("I-"):
                            ent_j = tag_j[2:]
                            if tag_i == "O" or tag_i[2:] != ent_j:
                                self.transitions[i, j] = -10.0

    def _compute_log_partition(self, emissions: torch.Tensor, mask: torch.Tensor) -> torch.Tensor:
        # emissions: [B, L, C], mask: [B, L] bool (first position must be True)
        score = self.start_transitions.unsqueeze(0) + emissions[:, 0]  # [B, C]
        seq_len = emissions.size(1)
        for t in range(1, seq_len):
            emit_t = emissions[:, t].unsqueeze(1)  # [B, 1, C]
            trans = self.transitions.unsqueeze(0)  # [1, C, C]
            next_score = torch.logsumexp(score.unsqueeze(2) + trans + emit_t, dim=1)  # [B, C]
            m = mask[:, t].unsqueeze(1)
            score = torch.where(m, next_score, score)
        score = score + self.end_transitions.unsqueeze(0)
        return torch.logsumexp(score, dim=1)  # [B]

    def _compute_gold_score(
        self, emissions: torch.Tensor, tags: torch.Tensor, mask: torch.Tensor
    ) -> torch.Tensor:
        bsz, seq_len = tags.shape
        batch_idx = torch.arange(bsz, device=tags.device)
        first_tags = tags[:, 0]
        score = self.start_transitions[first_tags] + emissions[batch_idx, 0, first_tags]
        for t in range(1, seq_len):
            prev_t = tags[:, t - 1]
            cur_t = tags[:, t]
            step = self.transitions[prev_t, cur_t] + emissions[batch_idx, t, cur_t]
            score = score + step * mask[:, t].to(score.dtype)
        seq_ends = mask.long().sum(dim=1) - 1
        last_tags = tags[batch_idx, seq_ends]
        score = score + self.end_transitions[last_tags]
        return score  # [B]

    def neg_log_likelihood(
        self, emissions: torch.Tensor, tags: torch.Tensor, mask: torch.Tensor
    ) -> torch.Tensor:
        """Mean token-normalized negative log-likelihood (run in FP32 for numerical stability)."""
        emit_f = emissions.float()
        mask_b = mask.bool()
        safe_tags = tags.clamp(min=0)
        log_z = self._compute_log_partition(emit_f, mask_b)
        gold = self._compute_gold_score(emit_f, safe_tags, mask_b)
        return (log_z - gold).sum() / mask_b.sum().clamp(min=1).float()

    @torch.no_grad()
    def decode(self, emissions: torch.Tensor, mask: torch.Tensor) -> list[list[int]]:
        """Batch Viterbi decoding returning variable-length integer tag lists."""
        mask_b = mask.bool()
        bsz, seq_len, num_tags = emissions.shape
        score = self.start_transitions.unsqueeze(0) + emissions[:, 0]
        history: list[torch.Tensor] = []
        for t in range(1, seq_len):
            broadcast_score = score.unsqueeze(2)  # [B, C, 1]
            broadcast_trans = self.transitions.unsqueeze(0)  # [1, C, C]
            next_score, indices = (broadcast_score + broadcast_trans).max(dim=1)  # [B, C]
            next_score = next_score + emissions[:, t]
            m = mask_b[:, t].unsqueeze(1)
            score = torch.where(m, next_score, score)
            history.append(indices)
        score = score + self.end_transitions.unsqueeze(0)
        seq_ends = mask_b.long().sum(dim=1) - 1
        results: list[list[int]] = []
        for b in range(bsz):
            last_idx = int(seq_ends[b].item())
            best_last = int(score[b].argmax().item())
            best_path = [best_last]
            for hist in reversed(history[:last_idx]):
                best_last = int(hist[b, best_last].item())
                best_path.append(best_last)
            best_path.reverse()
            results.append(best_path)
        return results

    def export_params(self) -> dict[str, list]:
        return {
            "transitions": self.transitions.detach().cpu().float().tolist(),
            "start_transitions": self.start_transitions.detach().cpu().float().tolist(),
            "end_transitions": self.end_transitions.detach().cpu().float().tolist(),
        }
