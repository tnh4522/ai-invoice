# Optional External Datasets Setup

The primary `synth_v2` dataset (`ml.data.build_dataset`) runs 100% locally with zero external downloads. To improve generalization on real-world scans and receipts, you can optionally add these public datasets using exact masked partial-label loss (`ml/models/losses.py`):

## 1. CORD-v2 (CC-BY-4.0, 1,000 receipts) — Automatic
```powershell
.\.venv\Scripts\python.exe -m ml.data.build_dataset `
  --output-dir data/ml_datasets/v2_public `
  --include-cord
```

## 2. FATURA (10,000 synthetic invoices, 50 layouts)
1. Download the dataset archive from [Zenodo record 8261508](https://zenodo.org/record/8261508).
2. Extract it under `data/external/fatura/`.
3. Pass `--fatura-dir data/external/fatura` to `ml.data.build_dataset`. Templates are split disjointly between `train` and `val` (never randomly per image).

## 3. DocILE (Real business invoices, KILE + LIR)
1. Request a free secret download token at [docile.rossum.ai](https://docile.rossum.ai/).
2. Follow the official `rossumai/docile` repository to download `annotated-trainval` into `data/external/docile/`.
3. Pass `--docile-dir data/external/docile` to `ml.data.build_dataset`.
