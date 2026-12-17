"""Export trained PyTorch KIE checkpoint to ONNX (FP32 + optional dynamic INT8) and verify."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import sys
from typing import Any

import numpy as np
import onnxruntime as ort
import torch

from invoice_intake.features import PAIR_GEOM_FEAT_DIM, TOKEN_EXTRA_FEAT_DIM
from ml.models.bilstm_crf import LayoutBiLstmCrf
from ml.models.lilt_multihead import LiLTMultiHead


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _export_torch(model: torch.nn.Module, dummy_args: tuple, out_path: Path, **kwargs: Any) -> None:
    try:
        torch.onnx.export(model, dummy_args, str(out_path), dynamo=False, **kwargs)
    except TypeError:
        torch.onnx.export(model, dummy_args, str(out_path), **kwargs)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export trained model checkpoint to ONNX.")
    parser.add_argument("--model-dir", type=str, required=True)
    parser.add_argument("--quantize-int8", action="store_true", help="Also produce dynamic INT8 model_int8.onnx.")
    parser.add_argument("--opset", type=int, default=17)
    args = parser.parse_args(argv)

    model_dir = Path(args.model_dir)
    ckpt = torch.load(model_dir / "best.pt", map_location="cpu", weights_only=False)
    arch = ckpt["arch"]
    kwargs = dict(ckpt["model_kwargs"])
    onnx_path = model_dir / "model.onnx"

    if arch == "bilstm_crf":
        model = LayoutBiLstmCrf(**kwargs)
        model.load_state_dict(ckpt["state_dict"])
        model.eval()
        vocab = json.loads((model_dir / "vocab.json").read_text(encoding="utf-8"))
        max_char = int(vocab.get("max_char_len", 20))
        seq_len = 24
        dummy = (
            torch.randint(1, min(10, kwargs["vocab_size"]), (1, seq_len), dtype=torch.long),
            torch.randint(0, min(10, kwargs["char_vocab_size"]), (1, seq_len, max_char), dtype=torch.long),
            torch.tensor([[[10, 10, 80, 30]] * seq_len], dtype=torch.long),
            torch.randn((1, seq_len, TOKEN_EXTRA_FEAT_DIM), dtype=torch.float32),
            torch.ones((1, seq_len), dtype=torch.long),
        )
        input_names = ["word_ids", "char_ids", "bboxes", "extra_feats", "attention_mask"]
        dynamic_axes = {
            "word_ids": {0: "batch", 1: "seq"},
            "char_ids": {0: "batch", 1: "seq", 2: "char"},
            "bboxes": {0: "batch", 1: "seq"},
            "extra_feats": {0: "batch", 1: "seq"},
            "attention_mask": {0: "batch", 1: "seq"},
            "bio_logits": {0: "batch", 1: "seq"},
            "doctype_logits": {0: "batch"},
            "hidden": {0: "batch", 1: "seq"},
        }
        if model.crf is not None:
            (model_dir / "crf_transitions.json").write_text(
                json.dumps(model.crf.export_params()), encoding="utf-8"
            )
    elif arch == "lilt_multihead":
        model = LiLTMultiHead(**kwargs, pretrained=False)
        model.load_state_dict(ckpt["state_dict"])
        model.eval()
        seq_len = 32
        dummy = (
            torch.randint(0, 100, (1, seq_len), dtype=torch.long),
            torch.tensor([[[0, 0, 0, 0]] + [[20, 20, 120, 40]] * (seq_len - 2) + [[1000, 1000, 1000, 1000]]], dtype=torch.long),
            torch.ones((1, seq_len), dtype=torch.long),
        )
        input_names = ["input_ids", "bbox", "attention_mask"]
        dynamic_axes = {
            "input_ids": {0: "batch", 1: "seq"},
            "bbox": {0: "batch", 1: "seq"},
            "attention_mask": {0: "batch", 1: "seq"},
            "bio_logits": {0: "batch", 1: "seq"},
            "doctype_logits": {0: "batch"},
            "hidden": {0: "batch", 1: "seq"},
        }
    else:
        print(f"Unsupported architecture for export: {arch}", file=sys.stderr)
        return 1

    output_names = ["bio_logits", "doctype_logits", "hidden"]
    print(f"Exporting {arch} -> {onnx_path} (opset={args.opset})...", file=sys.stderr)
    _export_torch(
        model,
        dummy,
        onnx_path,
        input_names=input_names,
        output_names=output_names,
        dynamic_axes=dynamic_axes,
        opset_version=args.opset,
        do_constant_folding=True,
    )

    with torch.no_grad():
        pt_bio, pt_dt, _ = model(*dummy)
    sess = ort.InferenceSession(str(onnx_path), providers=["CPUExecutionProvider"])
    feed = {name: tensor.numpy() for name, tensor in zip(input_names, dummy)}
    ort_bio, ort_dt, _ = sess.run(None, feed)
    max_bio_diff = float(np.max(np.abs(pt_bio.numpy() - ort_bio)))
    max_dt_diff = float(np.max(np.abs(pt_dt.numpy() - ort_dt)))
    print(f"Verified ONNX FP32: max_bio_diff={max_bio_diff:.2e}, max_dt_diff={max_dt_diff:.2e}", file=sys.stderr)

    export_info: dict[str, Any] = {
        "onnx_fp32_file": onnx_path.name,
        "onnx_fp32_mb": round(onnx_path.stat().st_size / (1024 * 1024), 2),
        "onnx_fp32_sha256": _sha256(onnx_path),
        "max_bio_logit_diff": round(max_bio_diff, 8),
        "max_doctype_logit_diff": round(max_dt_diff, 8),
        "opset": args.opset,
    }

    if getattr(model, "row_head", None) is not None:
        row_path = model_dir / "row_head.onnx"
        in_dim = 4 * model.hidden_dim + PAIR_GEOM_FEAT_DIM
        dummy_pair = (torch.randn((6, in_dim), dtype=torch.float32),)
        _export_torch(
            model.row_head,
            dummy_pair,
            row_path,
            input_names=["pair_feats"],
            output_names=["same_row_logits"],
            dynamic_axes={"pair_feats": {0: "num_pairs"}, "same_row_logits": {0: "num_pairs"}},
            opset_version=args.opset,
            do_constant_folding=True,
        )
        export_info["row_head_onnx_file"] = row_path.name
        export_info["row_head_mb"] = round(row_path.stat().st_size / (1024 * 1024), 2)
        export_info["row_head_sha256"] = _sha256(row_path)

    if args.quantize_int8:
        from onnxruntime.quantization import QuantType, quantize_dynamic

        int8_path = model_dir / "model_int8.onnx"
        print(f"Quantizing dynamic INT8 -> {int8_path}...", file=sys.stderr)
        quantize_dynamic(
            model_input=str(onnx_path),
            model_output=str(int8_path),
            weight_type=QuantType.QUInt8,
        )
        export_info["onnx_int8_file"] = int8_path.name
        export_info["onnx_int8_mb"] = round(int8_path.stat().st_size / (1024 * 1024), 2)
        export_info["onnx_int8_sha256"] = _sha256(int8_path)

    card_path = model_dir / "model_card.json"
    if card_path.is_file():
        card = json.loads(card_path.read_text(encoding="utf-8"))
        card["export"] = export_info
        card_path.write_text(json.dumps(card, indent=2), encoding="utf-8")

    print(json.dumps(export_info, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
