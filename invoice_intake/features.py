"""Shared pure-Python feature extractors, Viterbi decoder, and span row clustering.

Kept free of PyTorch/Transformers imports so training (ml/) and lightweight
ONNX runtime inference (invoice_intake/) share identical feature definitions.
"""

from __future__ import annotations

import math
import re
from typing import Any, Sequence

from .labels import ENTITY2ID, LINE_ENTITIES

TOKEN_EXTRA_FEAT_DIM = 16  # 12 lexical/shape flags + 4 relative geometry features
PAIR_GEOM_FEAT_DIM = 12 + len(LINE_ENTITIES) * 2  # 22 dims

_MONEY_LIKE_RE = re.compile(r"^[$€£¥]?\d{1,3}(?:,\d{3})*(?:\.\d{1,2})?$")
_DATE_LIKE_RE = re.compile(r"^\d{1,4}[-/.]\d{1,2}[-/.]\d{1,4}$")
_MONTH_WORDS = frozenset(
    {
        "jan", "january", "feb", "february", "mar", "march", "apr", "april",
        "may", "jun", "june", "jul", "july", "aug", "august",
        "sep", "sept", "september", "oct", "october", "nov", "november",
        "dec", "december",
    }
)
_CURRENCY_WORDS = frozenset({"usd", "eur", "gbp", "cad", "aud", "vnd", "jpy", "chf", "us$", "$", "€", "£"})
_LINE_ENTITY_INDEX = {name: i for i, name in enumerate(LINE_ENTITIES)}


def token_shape_features(text: str) -> list[float]:
    """Return 12 deterministic lexical/orthographic indicators for a word token."""
    raw = text.strip()
    lower = raw.lower().strip(".,:;()[]")
    has_digit = any(ch.isdigit() for ch in raw)
    has_alpha = any(ch.isalpha() for ch in raw)
    is_digit = raw.isdigit()
    is_upper = has_alpha and raw.isupper()
    is_title = has_alpha and raw[:1].isupper() and not raw.isupper()
    has_currency_sym = any(ch in "$€£¥₫" for ch in raw) or lower in _CURRENCY_WORDS
    is_money_like = bool(_MONEY_LIKE_RE.fullmatch(raw))
    is_date_like = bool(_DATE_LIKE_RE.fullmatch(raw)) or lower in _MONTH_WORDS
    has_hyphen_or_slash = ("-" in raw) or ("/" in raw)
    has_colon_or_hash = (":" in raw) or ("#" in raw)
    is_dash_null = raw in ("-", "–", "—", "--")
    len_norm = min(len(raw), 24) / 24.0
    return [
        float(has_digit),
        float(has_alpha),
        float(is_digit),
        float(is_upper),
        float(is_title),
        float(has_currency_sym),
        float(is_money_like),
        float(is_date_like),
        float(has_hyphen_or_slash),
        float(has_colon_or_hash),
        float(is_dash_null),
        float(len_norm),
    ]


def build_token_extra_features(
    words: Sequence[str], bboxes: Sequence[Sequence[int]]
) -> list[list[float]]:
    """Build [L, 16] float features (12 lexical + dx_prev, dy_prev, dx_next, dy_next)."""
    n = len(words)
    feats: list[list[float]] = []
    for i in range(n):
        shape = token_shape_features(words[i])
        x0, y0, x1, y1 = bboxes[i]
        xc = (x0 + x1) * 0.5
        yc = (y0 + y1) * 0.5
        if i > 0:
            px0, py0, px1, py1 = bboxes[i - 1]
            dx_prev = max(-1.0, min(1.0, (x0 - px1) / 500.0))
            dy_prev = max(-1.0, min(1.0, (yc - (py0 + py1) * 0.5) / 200.0))
        else:
            dx_prev, dy_prev = 0.0, 0.0
        if i + 1 < n:
            nx0, ny0, nx1, ny1 = bboxes[i + 1]
            dx_next = max(-1.0, min(1.0, (nx0 - x1) / 500.0))
            dy_next = max(-1.0, min(1.0, ((ny0 + ny1) * 0.5 - yc) / 200.0))
        else:
            dx_next, dy_next = 0.0, 0.0
        _ = xc
        feats.append(shape + [dx_prev, dy_prev, dx_next, dy_next])
    return feats


def span_pair_geom_features(
    entity_i: str,
    bbox_i: Sequence[int],
    entity_j: str,
    bbox_j: Sequence[int],
) -> list[float]:
    """Build symmetric-aware geometric + entity-type features for pairwise row grouping."""
    ax0, ay0, ax1, ay1 = bbox_i
    bx0, by0, bx1, by1 = bbox_j
    ah = max(1.0, float(ay1 - ay0))
    bh = max(1.0, float(by1 - by0))
    aw = max(1.0, float(ax1 - ax0))
    bw = max(1.0, float(bx1 - bx0))
    ayc = (ay0 + ay1) * 0.5
    byc = (by0 + by1) * 0.5
    axc = (ax0 + ax1) * 0.5
    bxc = (bx0 + bx1) * 0.5

    inter_y = max(0.0, min(ay1, by1) - max(ay0, by0))
    union_y = max(1.0, max(ay1, by1) - min(ay0, by0))
    iou_y = inter_y / union_y

    inter_x = max(0.0, min(ax1, bx1) - max(ax0, bx0))
    union_x = max(1.0, max(ax1, bx1) - min(ax0, bx0))
    iou_x = inter_x / union_x

    mean_h = max(1.0, 0.5 * (ah + bh))
    dx = (bxc - axc) / 1000.0
    dy = (byc - ayc) / 1000.0
    abs_dy_norm_h = min(10.0, abs(byc - ayc) / mean_h) / 10.0
    v_gap_norm_h = max(-2.0, min(10.0, (max(ay0, by0) - min(ay1, by1)) / mean_h)) / 10.0
    same_entity = float(entity_i == entity_j)
    left_align = 1.0 - min(1.0, abs(ax0 - bx0) / 100.0)
    right_align = 1.0 - min(1.0, abs(ax1 - bx1) / 100.0)
    h_ratio = min(ah, bh) / max(ah, bh)
    w_ratio = min(aw, bw) / max(aw, bw)

    # Order-invariant multi-hot over the 5 line entity types + explicit ordered one-hot.
    one_hot_i = [0.0] * len(LINE_ENTITIES)
    one_hot_j = [0.0] * len(LINE_ENTITIES)
    if entity_i in _LINE_ENTITY_INDEX:
        one_hot_i[_LINE_ENTITY_INDEX[entity_i]] = 1.0
    if entity_j in _LINE_ENTITY_INDEX:
        one_hot_j[_LINE_ENTITY_INDEX[entity_j]] = 1.0

    geom = [
        dx,
        dy,
        abs(dx),
        abs(dy),
        abs_dy_norm_h,
        v_gap_norm_h,
        iou_y,
        iou_x,
        same_entity,
        left_align,
        right_align,
        0.5 * (h_ratio + w_ratio),
    ]
    return geom + one_hot_i + one_hot_j


def viterbi_decode(
    emissions: Sequence[Sequence[float]],
    transitions: Sequence[Sequence[float]],
    start_transitions: Sequence[float],
    end_transitions: Sequence[float],
) -> list[int]:
    """Exact Viterbi decoding for a single sequence of CRF emissions [L, C].

    Convention: transitions[i][j] is the score of transitioning from tag i -> tag j.
    """
    seq_len = len(emissions)
    if seq_len == 0:
        return []
    num_tags = len(emissions[0])
    score = [float(start_transitions[j]) + float(emissions[0][j]) for j in range(num_tags)]
    backpointers: list[list[int]] = []

    for t in range(1, seq_len):
        emit_t = emissions[t]
        next_score = [0.0] * num_tags
        bp_t = [0] * num_tags
        for j in range(num_tags):
            best_val = -math.inf
            best_i = 0
            for i in range(num_tags):
                val = score[i] + float(transitions[i][j])
                if val > best_val:
                    best_val = val
                    best_i = i
            next_score[j] = best_val + float(emit_t[j])
            bp_t[j] = best_i
        score = next_score
        backpointers.append(bp_t)

    end_scores = [score[i] + float(end_transitions[i]) for i in range(num_tags)]
    best_last = max(range(num_tags), key=lambda i: end_scores[i])
    path = [best_last]
    for bp_t in reversed(backpointers):
        path.append(bp_t[path[-1]])
    path.reverse()
    return path


def cluster_spans_from_affinities(
    entities: Sequence[str],
    pair_scores: Sequence[tuple[int, int, float]],
    *,
    threshold: float = 0.5,
) -> list[int]:
    """Constrained average-linkage agglomerative clustering turning pairwise same-row scores into row IDs.

    Allows multiple LINE_DESC spans (wrapped descriptions) in one row, while preventing
    two distinct spans of any numeric/scalar column from merging into the same row and
    requiring cross-cluster average affinity to stay consistent (avoiding single-linkage drift).
    """
    n = len(entities)
    parent = list(range(n))
    members: list[list[int]] = [[i] for i in range(n)]
    score_lookup: dict[tuple[int, int], float] = {}
    for i, j, prob in pair_scores:
        a, b = (i, j) if i < j else (j, i)
        score_lookup[(a, b)] = float(prob)

    def find(x: int) -> int:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def can_merge(root_a: int, root_b: int) -> bool:
        if root_a == root_b:
            return False
        seen = {entities[idx] for idx in members[root_a] if entities[idx] != "LINE_DESC"}
        for idx in members[root_b]:
            ent = entities[idx]
            if ent != "LINE_DESC" and ent in seen:
                return False
        # Average-linkage check across all cross-cluster pairs to prevent noisy single-edge merges.
        cross_sum = 0.0
        cross_cnt = 0
        for u in members[root_a]:
            for v in members[root_b]:
                a, b = (u, v) if u < v else (v, u)
                cross_sum += score_lookup.get((a, b), 0.0)
                cross_cnt += 1
        if cross_cnt > 0 and (cross_sum / cross_cnt) < threshold * 0.75:
            return False
        return True

    for i, j, prob in sorted(pair_scores, key=lambda item: item[2], reverse=True):
        if prob < threshold:
            break
        ra, rb = find(i), find(j)
        if can_merge(ra, rb):
            if len(members[ra]) < len(members[rb]):
                ra, rb = rb, ra
            parent[rb] = ra
            members[ra].extend(members[rb])
            members[rb] = []

    root_to_row: dict[int, int] = {}
    row_ids: list[int] = []
    for i in range(n):
        r = find(i)
        if r not in root_to_row:
            root_to_row[r] = len(root_to_row)
        row_ids.append(root_to_row[r])
    return row_ids


def entity_index(entity: str) -> int:
    return ENTITY2ID.get(entity, -1)


def sanitize_word_ids_and_chars(
    words: Sequence[str],
    word2id: dict[str, int],
    char2id: dict[str, int],
    max_char_len: int,
    unk_word_id: int,
    unk_char_id: int,
    pad_char_id: int,
) -> tuple[list[int], list[list[int]]]:
    """Map word strings to word IDs and padded character ID arrays."""
    w_ids: list[int] = []
    c_ids: list[list[int]] = []
    for word in words:
        w_ids.append(word2id.get(word.lower(), unk_word_id))
        chars = [char2id.get(ch, unk_char_id) for ch in word[:max_char_len]]
        if len(chars) < max_char_len:
            chars.extend([pad_char_id] * (max_char_len - len(chars)))
        c_ids.append(chars)
    return w_ids, c_ids


def decode_any_spans_with_conf(
    logits_per_word: Any,
    temperature: float = 1.0,
) -> tuple[list[int], list[float], list[list[float]]]:
    """Compute temperature-scaled softmax probabilities, argmax tags, and top confidences."""
    temp = max(1e-3, float(temperature))
    probs_all: list[list[float]] = []
    tags: list[int] = []
    confs: list[float] = []
    for row in logits_per_word:
        scaled = [float(v) / temp for v in row]
        m = max(scaled)
        exps = [math.exp(v - m) for v in scaled]
        denom = sum(exps) or 1.0
        probs = [e / denom for e in exps]
        best_idx = max(range(len(probs)), key=lambda i: probs[i])
        probs_all.append(probs)
        tags.append(best_idx)
        confs.append(probs[best_idx])
    return tags, confs, probs_all
