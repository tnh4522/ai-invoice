"""Lightweight ONNX Runtime inference engine for exported local invoice KIE models.

Requires only numpy + onnxruntime (+ tokenizers for transformer backbones).
Never imports PyTorch or Transformers at inference time.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import math
from pathlib import Path
import time
from typing import Any, Protocol

from .features import (
    build_token_extra_features,
    cluster_spans_from_affinities,
    sanitize_word_ids_and_chars,
    span_pair_geom_features,
    viterbi_decode,
)
from .ingestion import IngestedDocument, IngestedPage
from .labels import ID2DOCTYPE, ID2LABEL, LINE_ENTITIES, NUM_BIO_LABELS
from .normalizer import (
    PredictedSpan,
    assemble_extraction,
    decode_bio_tags_to_spans,
    group_line_spans_geometric,
)
from .schema import InvoiceExtraction


class RuntimeDependencyError(RuntimeError):
    """Raised when onnxruntime/numpy/tokenizers is missing in the current environment."""


class ModelArtifactError(RuntimeError):
    """Raised when a configured model directory is missing or corrupt."""


@dataclass(frozen=True)
class ModelPrediction:
    """Structured output and runtime telemetry from one local model run."""

    model_id: str
    architecture: str
    extraction: InvoiceExtraction
    field_confidences: dict[str, float]
    document_type_probs: dict[str, float]
    page_tag_ids: list[list[int]]
    page_token_confidences: list[list[float]]
    inference_ms: int
    postprocess_ms: int
    model_sha256: str | None
    quantization: str
    row_grouping_mode: str


class LocalInferenceRunner(Protocol):
    """Protocol implemented by ONNX runners (and lightweight mocks in unit tests)."""

    model_id: str
    architecture: str

    def predict(self, document: IngestedDocument) -> ModelPrediction:
        ...


def is_onnx_runtime_available() -> bool:
    try:
        import importlib.util

        return (
            importlib.util.find_spec("onnxruntime") is not None
            and importlib.util.find_spec("numpy") is not None
        )
    except Exception:
        return False


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _softmax_np(logits: Any, temperature: float = 1.0) -> Any:
    import numpy as np

    temp = max(1e-3, float(temperature))
    scaled = np.asarray(logits, dtype=np.float32) / temp
    shifted = scaled - np.max(scaled, axis=-1, keepdims=True)
    exps = np.exp(shifted)
    return exps / np.sum(exps, axis=-1, keepdims=True)


def _sigmoid(x: float) -> float:
    if x >= 0:
        z = math.exp(-x)
        return 1.0 / (1.0 + z)
    z = math.exp(x)
    return z / (1.0 + z)


def _select_onnx_file(model_dir: Path, config: dict[str, Any]) -> tuple[Path, str]:
    configured = config.get("onnx_file")
    if isinstance(configured, str) and configured:
        candidate = model_dir / configured
        if candidate.is_file():
            quant = "int8" if "int8" in configured.lower() else "fp32"
            return candidate, quant
    for name, quant in (("model.onnx", "fp32"), ("model_fp32.onnx", "fp32"), ("model_int8.onnx", "int8")):
        candidate = model_dir / name
        if candidate.is_file():
            return candidate, quant
    onnx_files = sorted(model_dir.glob("*.onnx"))
    onnx_files = [p for p in onnx_files if p.name != "row_head.onnx"]
    if onnx_files:
        chosen = onnx_files[0]
        quant = "int8" if "int8" in chosen.name.lower() else "fp32"
        return chosen, quant
    raise ModelArtifactError(f"No exported ONNX model file found in '{model_dir}'.")


def _load_calibration(model_dir: Path) -> dict[str, float]:
    defaults = {
        "bio_temperature": 1.0,
        "doctype_temperature": 1.0,
        "row_temperature": 1.0,
        "row_threshold": 0.5,
    }
    cal_path = model_dir / "calibration.json"
    if not cal_path.is_file():
        return defaults
    try:
        parsed = json.loads(cal_path.read_text(encoding="utf-8"))
        if isinstance(parsed, dict):
            for key in defaults:
                if isinstance(parsed.get(key), (int, float)) and math.isfinite(float(parsed[key])):
                    defaults[key] = float(parsed[key])
    except (OSError, json.JSONDecodeError):
        pass
    return defaults


def _create_ort_session(onnx_path: Path) -> Any:
    try:
        import onnxruntime as ort
    except ImportError as exc:
        raise RuntimeDependencyError(
            "onnxruntime is not installed. Install with: pip install -r requirements-inference.txt"
        ) from exc
    opts = ort.SessionOptions()
    opts.graph_optimization_level = ort.GraphOptimizationLevel.ORT_ENABLE_ALL
    return ort.InferenceSession(str(onnx_path), sess_options=opts, providers=["CPUExecutionProvider"])


class _BaseOnnxRunner:
    def __init__(self, model_dir: Path, config: dict[str, Any], card: dict[str, Any]) -> None:
        self.model_dir = model_dir
        self.config = config
        self.card = card
        self.architecture = str(config.get("architecture") or card.get("architecture") or "unknown")
        self.model_id = str(card.get("model_id") or config.get("model_id") or model_dir.name)
        self.calibration = _load_calibration(model_dir)
        self.onnx_path, self.quantization = _select_onnx_file(model_dir, config)
        self.model_sha256 = _sha256_file(self.onnx_path)
        self.session = _create_ort_session(self.onnx_path)
        self.row_session = None
        row_path = model_dir / "row_head.onnx"
        if row_path.is_file() and config.get("use_row_head", True):
            self.row_session = _create_ort_session(row_path)
        self.id2label = {
            int(k): str(v) for k, v in (config.get("id2label") or ID2LABEL).items()
        }
        self.id2doctype = {
            int(k): str(v) for k, v in (config.get("id2doctype") or ID2DOCTYPE).items()
        }

    def _assign_rows_with_head(
        self,
        spans: list[PredictedSpan],
        word_hidden: Any,
    ) -> tuple[list[PredictedSpan], str]:
        line_indices = [idx for idx, s in enumerate(spans) if s.entity in LINE_ENTITIES]
        if self.row_session is None or word_hidden is None or len(line_indices) <= 1:
            return spans, "geometric"

        import numpy as np

        span_vecs = []
        for idx in line_indices:
            w_idxs = [w for w in spans[idx].word_indices if 0 <= w < word_hidden.shape[0]]
            if not w_idxs:
                return spans, "geometric"
            span_vecs.append(np.mean(word_hidden[w_idxs], axis=0))
        h = np.stack(span_vecs, axis=0).astype(np.float32)  # [M, H]
        m = h.shape[0]
        if m > 180:
            return spans, "geometric"

        pair_i: list[int] = []
        pair_j: list[int] = []
        geom_rows: list[list[float]] = []
        for a in range(m):
            sa = spans[line_indices[a]]
            for b in range(a + 1, m):
                sb = spans[line_indices[b]]
                mean_h = max(1.0, 0.5 * (sa.height + sb.height))
                if abs(sa.y_center - sb.y_center) > max(110.0, 5.5 * mean_h):
                    continue
                pair_i.append(a)
                pair_j.append(b)
                geom_rows.append(span_pair_geom_features(sa.entity, sa.bbox, sb.entity, sb.bbox))

        if not pair_i:
            return spans, "geometric"

        hi = h[pair_i]
        hj = h[pair_j]
        geom = np.asarray(geom_rows, dtype=np.float32)
        pair_feats = np.concatenate([hi, hj, hi * hj, np.abs(hi - hj), geom], axis=-1)
        input_name = self.row_session.get_inputs()[0].name
        logits = self.row_session.run(None, {input_name: pair_feats})[0].reshape(-1)
        row_temp = max(1e-3, self.calibration["row_temperature"])
        pair_scores = [
            (a, b, _sigmoid(float(logit) / row_temp))
            for a, b, logit in zip(pair_i, pair_j, logits)
        ]
        row_ids = cluster_spans_from_affinities(
            [spans[idx].entity for idx in line_indices],
            pair_scores,
            threshold=self.calibration["row_threshold"],
        )
        updated = list(spans)
        for local_i, span_idx in enumerate(line_indices):
            s = updated[span_idx]
            updated[span_idx] = PredictedSpan(
                entity=s.entity,
                text=s.text,
                page=s.page,
                bbox=s.bbox,
                confidence=s.confidence,
                source=s.source,
                row_id=row_ids[local_i],
                word_indices=s.word_indices,
            )
        return updated, "biaffine"


class BiLstmCrfOnnxRunner(_BaseOnnxRunner):
    """ONNX runner for the from-scratch Layout-BiLSTM-CRF baseline."""

    def __init__(self, model_dir: Path, config: dict[str, Any], card: dict[str, Any]) -> None:
        super().__init__(model_dir, config, card)
        vocab_path = model_dir / "vocab.json"
        if not vocab_path.is_file():
            raise ModelArtifactError(f"Missing vocab.json for BiLSTM-CRF model in '{model_dir}'.")
        vocab = json.loads(vocab_path.read_text(encoding="utf-8"))
        self.word2id: dict[str, int] = vocab["word2id"]
        self.char2id: dict[str, int] = vocab["char2id"]
        self.max_char_len = int(vocab.get("max_char_len", 20))
        self.unk_word_id = int(vocab.get("unk_word_id", 1))
        self.unk_char_id = int(vocab.get("unk_char_id", 1))
        self.pad_char_id = int(vocab.get("pad_char_id", 0))

        self.crf_params: dict[str, Any] | None = None
        crf_path = model_dir / "crf_transitions.json"
        if crf_path.is_file():
            self.crf_params = json.loads(crf_path.read_text(encoding="utf-8"))

    def _predict_page(self, page: IngestedPage) -> tuple[list[int], list[float], Any, Any]:
        import numpy as np

        if not page.tokens:
            return [], [], np.zeros((len(self.id2doctype),), dtype=np.float32), None

        words = [t.text for t in page.tokens]
        bboxes = [t.bbox for t in page.tokens]
        w_ids, c_ids = sanitize_word_ids_and_chars(
            words,
            self.word2id,
            self.char2id,
            self.max_char_len,
            self.unk_word_id,
            self.unk_char_id,
            self.pad_char_id,
        )
        extra = build_token_extra_features(words, bboxes)
        feed = {
            "word_ids": np.asarray([w_ids], dtype=np.int64),
            "char_ids": np.asarray([c_ids], dtype=np.int64),
            "bboxes": np.asarray([bboxes], dtype=np.int64),
            "extra_feats": np.asarray([extra], dtype=np.float32),
            "attention_mask": np.ones((1, len(words)), dtype=np.int64),
        }
        outputs = self.session.run(None, feed)
        emissions = outputs[0][0]  # [L, C]
        doctype_logits = outputs[1][0]  # [3]
        word_hidden = outputs[2][0] if len(outputs) > 2 else None

        probs = _softmax_np(emissions, temperature=self.calibration["bio_temperature"])
        if self.crf_params is not None:
            tag_ids = viterbi_decode(
                emissions.tolist(),
                self.crf_params["transitions"],
                self.crf_params["start_transitions"],
                self.crf_params["end_transitions"],
            )
            confs = [float(probs[i, tag_ids[i]]) for i in range(len(tag_ids))]
        else:
            tag_ids = [int(i) for i in np.argmax(probs, axis=-1)]
            confs = [float(np.max(probs[i])) for i in range(len(tag_ids))]
        return tag_ids, confs, doctype_logits, word_hidden

    def predict(self, document: IngestedDocument) -> ModelPrediction:
        return _run_multipage_prediction(self, document, self._predict_page)


class LayoutTransformerOnnxRunner(_BaseOnnxRunner):
    """ONNX runner for LiLT-RoBERTa-en-base (and compatible text+bbox transformers)."""

    def __init__(self, model_dir: Path, config: dict[str, Any], card: dict[str, Any]) -> None:
        super().__init__(model_dir, config, card)
        try:
            from tokenizers import Tokenizer
        except ImportError as exc:
            raise RuntimeDependencyError(
                "tokenizers is not installed. Install with: pip install -r requirements-inference.txt"
            ) from exc

        tok_path = model_dir / "tokenizer.json"
        if not tok_path.is_file():
            tok_path = model_dir / "tokenizer" / "tokenizer.json"
        if not tok_path.is_file():
            raise ModelArtifactError(f"Missing tokenizer.json in '{model_dir}'.")
        self.tokenizer = Tokenizer.from_file(str(tok_path))
        # Ensure we manage truncation/sliding windows manually at word level.
        self.tokenizer.no_truncation()
        self.tokenizer.no_padding()

        self.max_length = int(config.get("max_length", 512))
        self.stride = int(config.get("stride", 128))
        self.cls_token_id = int(config.get("cls_token_id", 0))
        self.sep_token_id = int(config.get("sep_token_id", 2))
        self.pad_token_id = int(config.get("pad_token_id", 1))
        self.num_labels = int(config.get("num_labels", NUM_BIO_LABELS))

    def _encode_words(self, words: list[str]) -> tuple[list[int], list[int]]:
        """Encode pre-tokenized words into flat subword IDs and aligned 0-based word indices."""
        enc = self.tokenizer.encode(words, is_pretokenized=True, add_special_tokens=False)
        return list(enc.ids), [int(w) for w in enc.word_ids if w is not None]

    def _predict_page(self, page: IngestedPage) -> tuple[list[int], list[float], Any, Any]:
        import numpy as np

        num_words = len(page.tokens)
        if num_words == 0:
            return [], [], np.zeros((len(self.id2doctype),), dtype=np.float32), None

        words = [t.text for t in page.tokens]
        bboxes = [t.bbox for t in page.tokens]
        sub_ids, sub_word_ids = self._encode_words(words)
        if not sub_ids:
            return [0] * num_words, [1.0] * num_words, np.zeros((len(self.id2doctype),), dtype=np.float32), None

        budget = max(16, self.max_length - 2)
        step = max(1, budget - min(self.stride, budget // 2))
        total_sub = len(sub_ids)

        word_logit_sum = np.zeros((num_words, self.num_labels), dtype=np.float32)
        word_weight_sum = np.zeros((num_words,), dtype=np.float32)
        word_hidden_sum: Any = None
        doctype_logits_list: list[Any] = []

        input_names = {inp.name for inp in self.session.get_inputs()}

        for start in range(0, total_sub, step):
            end = min(total_sub, start + budget)
            chunk_ids = sub_ids[start:end]
            chunk_wids = sub_word_ids[start:end]

            seq_ids = [self.cls_token_id] + chunk_ids + [self.sep_token_id]
            seq_boxes = [[0, 0, 0, 0]] + [list(bboxes[w]) for w in chunk_wids] + [[1000, 1000, 1000, 1000]]
            seq_mask = [1] * len(seq_ids)

            feed: dict[str, Any] = {
                "input_ids": np.asarray([seq_ids], dtype=np.int64),
                "bbox": np.asarray([seq_boxes], dtype=np.int64),
                "attention_mask": np.asarray([seq_mask], dtype=np.int64),
            }
            if "token_type_ids" in input_names:
                feed["token_type_ids"] = np.zeros_like(feed["input_ids"])

            outputs = self.session.run(None, feed)
            bio_logits = outputs[0][0]  # [S, C]
            doctype_logits = outputs[1][0]  # [3]
            hidden = outputs[2][0] if len(outputs) > 2 else None
            doctype_logits_list.append(doctype_logits)

            # First subword per word inside this window; weight slightly higher near window center.
            seen_in_window: set[int] = set()
            chunk_len = max(1, len(chunk_wids))
            for local_pos, wid in enumerate(chunk_wids):
                if wid in seen_in_window:
                    continue
                seen_in_window.add(wid)
                if total_sub <= budget:
                    weight = 1.0
                else:
                    center_dist = abs((local_pos / chunk_len) - 0.5) * 2.0
                    weight = 0.5 + 0.5 * (1.0 - center_dist)
                word_logit_sum[wid] += bio_logits[local_pos + 1] * weight
                word_weight_sum[wid] += weight
                if hidden is not None:
                    if word_hidden_sum is None:
                        word_hidden_sum = np.zeros((num_words, hidden.shape[-1]), dtype=np.float32)
                    word_hidden_sum[wid] += hidden[local_pos + 1] * weight

            if end >= total_sub:
                break

        safe_weights = np.where(word_weight_sum > 0, word_weight_sum, 1.0)[:, None]
        avg_logits = word_logit_sum / safe_weights
        avg_hidden = (word_hidden_sum / safe_weights) if word_hidden_sum is not None else None
        avg_doctype = np.mean(np.stack(doctype_logits_list, axis=0), axis=0)

        probs = _softmax_np(avg_logits, temperature=self.calibration["bio_temperature"])
        tag_ids = [int(i) if word_weight_sum[idx] > 0 else 0 for idx, i in enumerate(np.argmax(probs, axis=-1))]
        confs = [float(probs[idx, tag_ids[idx]]) if word_weight_sum[idx] > 0 else 0.0 for idx in range(num_words)]
        return tag_ids, confs, avg_doctype, avg_hidden

    def predict(self, document: IngestedDocument) -> ModelPrediction:
        return _run_multipage_prediction(self, document, self._predict_page)


def _run_multipage_prediction(
    runner: _BaseOnnxRunner,
    document: IngestedDocument,
    predict_page_fn: Any,
) -> ModelPrediction:
    import numpy as np

    infer_start = time.perf_counter_ns()
    page_tag_ids: list[list[int]] = []
    page_confs: list[list[float]] = []
    page_hidden_list: list[Any] = []
    doctype_logits_pages: list[tuple[int, Any]] = []

    for page in document.pages:
        tags, confs, dt_logits, hidden = predict_page_fn(page)
        page_tag_ids.append(tags)
        page_confs.append(confs)
        page_hidden_list.append(hidden)
        if page.tokens:
            doctype_logits_pages.append((len(page.tokens), dt_logits))

    inference_ms = max(0, int((time.perf_counter_ns() - infer_start) / 1_000_000))
    post_start = time.perf_counter_ns()

    if doctype_logits_pages:
        total_w = sum(w for w, _ in doctype_logits_pages) or 1
        weighted_dt = sum((w / total_w) * logits for w, logits in doctype_logits_pages)
        dt_probs_arr = _softmax_np(weighted_dt, temperature=runner.calibration["doctype_temperature"])
    else:
        dt_probs_arr = np.asarray([1.0] + [0.0] * (len(runner.id2doctype) - 1), dtype=np.float32)

    dt_probs = {
        runner.id2doctype[i]: round(float(dt_probs_arr[i]), 4)
        for i in range(len(runner.id2doctype))
    }
    best_dt_idx = int(np.argmax(dt_probs_arr))
    document_type = runner.id2doctype[best_dt_idx]
    document_type_conf = float(dt_probs_arr[best_dt_idx])

    all_spans: list[PredictedSpan] = []
    row_grouping_mode = "geometric"
    row_offset = 0
    for page, tags, confs, hidden in zip(document.pages, page_tag_ids, page_confs, page_hidden_list):
        page_spans = decode_bio_tags_to_spans(
            page.tokens, tags, confs, page=page.page, id2label=runner.id2label
        )
        page_spans, page_mode = runner._assign_rows_with_head(page_spans, hidden)
        if page_mode == "biaffine":
            row_grouping_mode = "biaffine"
            max_rid = -1
            shifted: list[PredictedSpan] = []
            for s in page_spans:
                if s.row_id is not None:
                    max_rid = max(max_rid, s.row_id)
                    shifted.append(
                        PredictedSpan(
                            entity=s.entity,
                            text=s.text,
                            page=s.page,
                            bbox=s.bbox,
                            confidence=s.confidence,
                            source=s.source,
                            row_id=s.row_id + row_offset,
                            word_indices=s.word_indices,
                        )
                    )
                else:
                    shifted.append(s)
            row_offset += max_rid + 1
            page_spans = shifted
        all_spans.extend(page_spans)

    # If mixed pages (some biaffine, some single-span geometric), ensure row IDs stay consistent.
    line_spans = [s for s in all_spans if s.entity in LINE_ENTITIES]
    if any(s.row_id is not None for s in line_spans) and not all(s.row_id is not None for s in line_spans):
        next_rid = max((s.row_id for s in line_spans if s.row_id is not None), default=-1) + 1
        normalized_spans: list[PredictedSpan] = []
        for s in all_spans:
            if s.entity in LINE_ENTITIES and s.row_id is None:
                normalized_spans.append(
                    PredictedSpan(
                        entity=s.entity,
                        text=s.text,
                        page=s.page,
                        bbox=s.bbox,
                        confidence=s.confidence,
                        source=s.source,
                        row_id=next_rid,
                        word_indices=s.word_indices,
                    )
                )
                next_rid += 1
            else:
                normalized_spans.append(s)
        all_spans = normalized_spans
    elif row_grouping_mode == "geometric":
        _ = group_line_spans_geometric  # handled cleanly inside assemble_extraction

    extraction, field_confidences = assemble_extraction(
        spans=all_spans,
        document_type=document_type,
        document_type_confidence=document_type_conf,
        page_count=max(1, len(document.pages)),
    )
    postprocess_ms = max(0, int((time.perf_counter_ns() - post_start) / 1_000_000))

    return ModelPrediction(
        model_id=runner.model_id,
        architecture=runner.architecture,
        extraction=extraction,
        field_confidences=field_confidences,
        document_type_probs=dt_probs,
        page_tag_ids=page_tag_ids,
        page_token_confidences=page_confs,
        inference_ms=inference_ms,
        postprocess_ms=postprocess_ms,
        model_sha256=runner.model_sha256,
        quantization=runner.quantization,
        row_grouping_mode=row_grouping_mode,
    )


def load_onnx_runner(
    model_dir: Path | str,
    *,
    onnx_file_override: str | None = None,
    use_row_head_override: bool | None = None,
) -> LocalInferenceRunner:
    """Load an exported ONNX model runner from model_dir based on its config.json."""
    resolved = Path(model_dir)
    if not resolved.is_dir():
        raise ModelArtifactError(f"Model directory does not exist: '{resolved}'.")
    config_path = resolved / "config.json"
    card_path = resolved / "model_card.json"
    if not config_path.is_file():
        raise ModelArtifactError(f"Missing config.json in model directory '{resolved}'.")
    config = json.loads(config_path.read_text(encoding="utf-8"))
    if onnx_file_override:
        config["onnx_file"] = onnx_file_override
    if use_row_head_override is not None:
        config["use_row_head"] = use_row_head_override
    card = json.loads(card_path.read_text(encoding="utf-8")) if card_path.is_file() else {}
    arch = str(config.get("architecture") or card.get("architecture") or "").lower()
    if arch == "bilstm_crf":
        return BiLstmCrfOnnxRunner(resolved, config, card)
    if arch in ("lilt_multihead", "layoutlm_multihead", "layout_transformer"):
        return LayoutTransformerOnnxRunner(resolved, config, card)
    raise ModelArtifactError(f"Unsupported local model architecture: '{arch}'.")
