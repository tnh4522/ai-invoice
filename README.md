# AI Invoice Intake & Review — Pure-AI Local Document KIE (v2.0)

[![CI](https://github.com/tnh4522/ai-invoice/actions/workflows/ci.yml/badge.svg)](https://github.com/tnh4522/ai-invoice/actions/workflows/ci.yml)

An end-to-end, **100% offline Pure-AI Document Intelligence** application for purchase invoice intake (PDF, PNG, JPEG), structured Key Information Extraction (KIE) powered by **self-trained local ONNX models (zero cloud LLM API calls)**, exact `Decimal` accounting validation, interactive bounding-box human-in-the-loop review with optimistic concurrency and audit trails, two-layer deduplication, and idempotent ERP draft export.

> **v1.0 → v2.0 Rebuild:** All Gemini cloud REST API runtime code has been removed (`git tag v1.0-gemini-baseline` preserves the v1.0 baseline). Historical Gemini dev evaluation JSONs are archived read-only in [reports/archived/](reports/archived/) for transparent apples-to-apples benchmarking against our self-trained local models.

---

## 1. Project Objectives (Why Pure-AI Offline?)

Most modern invoice demos wrap a third-party cloud LLM API. While quick to prototype, cloud-LLM wrappers struggle in real finance workflows due to data privacy restrictions, unstable latency/quotas (`HTTP 429`/`503`/timeouts), non-deterministic hallucinations, and lack of visual field coordinates.

This project was rebuilt around **five clear engineering objectives**:

1. **Zero Cloud Dependency & Full Data Sovereignty:** Every stage — PDF/image parsing, OCR, neural extraction, validation, and storage — runs **100% locally on CPU** with `$0` per-invoice API cost and zero external data egress.
2. **Grounded, Calibrated Predictions (Explainable AI):** Every extracted header field and line-item cell is tied to an exact `[x0, y0, x1, y1]` bounding box on its source page and a **temperature-calibrated confidence score** (`ECE = 0.0077` on `dev`, `0.0083` on held-out `test`), enabling visual verification and confidence-based human review routing.
3. **Strict Accounting Safety (No Hallucination / No Back-Calculation):** Neural perception is strictly decoupled from accounting math. Missing values stay `null`; totals (`subtotal`, `tax_total`, `shipping_total`, `total`) are **never** fabricated or back-calculated, and `Decimal` (`ROUND_HALF_UP`) validation blocks approval on even a `$0.01` mismatch.
4. **Commercial-Safe, Reproducible ML Ladder:** Build and benchmark a clean ladder of models — from a **100% from-scratch PyTorch baseline (`Layout-BiLSTM-CRF`, MIT)** up to a **commercial-safe pretrained 2D Layout Transformer (`LiLT-RoBERTa-en-base`, MIT)** — trained on a **leak-free** synthetic + public dataset pipeline.
5. **Scientific Evaluation & Production Auditability:** Measure every model on full-denominator splits (including unseen held-out `receipt` layouts and out-of-distribution clean vs. scanned documents), generate visual HTML/Markdown/PNG reports, and ship a tested web application with optimistic locking, audit trails, and active-learning feedback export.

---

## 2. What the System Does (End-to-End Capabilities)

| Stage | Capability | Key Engineering Details |
|---|---|---|
| **1. Secure Document Intake** | Uploads PDF (`<= 10` pages), PNG, JPEG (`<= 20M` px, `<= 10 MiB`) | Validated via real magic bytes & binary decoding (never trusting extensions/MIME). Layer-1 SHA-256 deduplication prevents duplicate storage. |
| **2. Hybrid Ingestion** | Extracts normalized `[0, 1000]` word tokens & bounding boxes | Uses fast **PyMuPDF** text extraction for digital PDFs (`~8 ms`) and lazy **RapidOCR (PP-OCRv4)** for images/scans, with reading-order clustering and deterministic OCR space-drop / CJK punctuation recovery. |
| **3. Local ONNX KIE Inference** | Predicts 10 header fields, 5 line-item columns, row groupings & doc type | Runs **ONNX Runtime on CPU** (zero PyTorch/Transformers runtime dependency) with 3 multi-task heads: **31-tag BIO2 token classification**, **Biaffine pairwise same-row grouping (`row_head.onnx`)**, and **document-type classification** (`invoice` / `credit_note` / `other`). |
| **4. Calibration & Normalization** | Produces strict Pydantic v2 JSON with calibrated confidences | Applies validation-fitted temperature scaling (`calibration.json`) and strict deterministic parsers for ISO dates, currency codes, quantities, and monetary amounts — never guessing ambiguous dates or missing totals. |
| **5. Business & Math Validation** | Blocks erroneous invoices before ERP posting | Exact `Decimal` (`ROUND_HALF_UP`) line-item and document total verification, Layer-2 `business_key` duplicate reservation (`supplier + invoice_number + date`), and advisory `low_confidence_field` warnings. |
| **6. Interactive Review UI** | Visual human-in-the-loop verification & editing | Renders document pages with a bidirectional **SVG bounding-box overlay** (click/hover sync between boxes and form fields), per-field confidence badges, dirty-edit approval lock, two-tab optimistic-concurrency conflict dialog (`expected_revision`), and immutable before/after audit log. |
| **7. ERP Export & Active Learning** | Idempotent ERP draft creation + dataset feedback loop | Exports approved invoices to `erp_drafts` with idempotent replay protection, and exports human-verified/corrected records as JSONL (`POST /api/feedback/export`) for iterative model retraining. |
| **8. Evaluation & Reporting Suite** | Automated ML benchmarking & visual diagnostics | Exact Hungarian line-item matching, per-entity PRF, header confusion matrix, error taxonomy, reliability/coverage calibration curves, slicing (layout / PDF vs OCR / clean vs scan / page count), and live side-by-side report diffing (`GET /api/reports/compare`). |

---

## 3. Where It Applies (Real-World Use Cases)

This system and architecture directly fit the following production and enterprise scenarios:

- **SME & Mid-Market Accounts Payable (AP) Automation:** Automates purchase invoice data entry for finance teams, automatically catching `$0.01` vendor rounding discrepancies, missing required fields, and duplicate bills before approval and payout.
- **Accounting, Bookkeeping & Audit Firms (BPO):** Processes multi-vendor invoices with mandatory visual verification — reviewers click any form field to jump straight to the highlighted source bounding box on the invoice, with full before/after edit reasons logged for compliance audits.
- **On-Premise, Privacy-Strict & Air-Gapped Environments:** Ideal for **banking, healthcare, legal, government, and manufacturing** organizations where uploading supplier invoices (pricing, tax IDs, bank accounts, SKUs) to external cloud LLM APIs is prohibited by GDPR, SOC 2, HIPAA, or internal data-residency policies.
- **Pre-Accounting Middleware for ERP Platforms:** Acts as a modular intake, validation, and human-review gateway sitting in front of **Odoo, SAP, NetSuite, QuickBooks, Xero, or MISA** — replace the local mock `erp_drafts` writer with an ERP API adapter while keeping idempotency, deduplication, and audit controls intact.
- **Procurement & Supply-Chain Three-Way Matching:** Extracts structured line items (`description`, `quantity`, `unit_price`, `line_discount`, `line_total`) ready to match against Purchase Orders (POs) and Goods Receipts.
- **Document AI / MLOps Portfolio & Engineering Blueprint:** Serves as an open, reproducible reference for building commercial-safe (MIT) Document KIE models on modest hardware (4 GB VRAM laptop GPU or free Colab T4) and deploying them in lightweight CPU-only Docker containers.

---

## 4. System Architecture & Model Ladder

```mermaid
flowchart LR
    A["PDF / PNG / JPEG\n(magic-byte validated)"] --> B["Hybrid Ingestion\nPyMuPDF digital words\nor RapidOCR (PP-OCRv4)"]
    B --> C["Local ONNX KIE Model\nBiLSTM-CRF (3.3M) or\nLiLT-RoBERTa-en-base (131.8M)"]
    C --> D["3 Multi-Task Heads\n1. 31-tag BIO2 Entities\n2. Biaffine Row Grouping\n3. Document Type"]
    D --> E["Temperature Calibration\n& Strict Normalizer\n(NO back-calculation)"]
    E --> F["Decimal ROUND_HALF_UP\nValidation, Review UI &\nIdempotent ERP Export"]
```

### Model Ladder & Licensing

| Model ID | Architecture | Backbone / Pretraining | License | Commercial Safe | Parameters | ONNX FP32 / INT8 | Role |
|---|---|---|---|---|---:|---|---|
| `bilstm-crf-v1` | `LayoutBiLstmCrf` (Word + CharCNN + 2D BBox + BiLSTM + Linear-Chain CRF + Pairwise Row Head) | None — **trained 100% from scratch** | MIT | Yes | 3.29M | 11.56 MB / 2.94 MB | Fast CPU baseline & from-scratch reference |
| **`lilt-roberta-en-v1`** | `LiLTMultiHead` (2D Language-Independent Layout Transformer + BIO2 + Biaffine Row + DocType heads) | `SCUT-DLVCLab/lilt-roberta-en-base` | MIT | Yes | 131.80M | 496.43 MB / 125.26 MB | **Primary production model** |
| `layoutlmv3-base-bench-nc` | `LayoutLMv3MultiHead` (optional Colab benchmark config) | `microsoft/layoutlmv3-base` | `CC BY-NC-SA 4.0` | **No** (research only) | ~133M | — | Optional non-commercial upper-bound reference |
| `gemini-4-hydrogen` *(archived)* | Legacy external cloud REST API (removed in v2.0) | Proprietary API | Proprietary | Cloud API | — | — | Historical v1.0 comparison baseline |

---

## 5. Extraction Evaluation Report & Ablation Study

All evaluations strictly score the **entire split denominator** (never excluding failed or unattempted documents). The frozen `synthetic-v1.0` benchmark (`45 dev` + `15 held-out test` unseen `receipt` layout & unseen suppliers) was never modified or leaked into training; held-out `test` and `synth_v2 ood_test` were evaluated **once** after locking all code and weights.

### Executive Highlights (`lilt-roberta-en-v1` Offline CPU ONNX)

- **Held-out unseen `receipt` test split (`synthetic-v1.0/test`, n=15):** **`99.31%` Macro-F1**, **`99.11%` Line-Cell Accuracy**, **`100%` Schema Pass & Business Valid (`15/15`)**, **`93.3%` Critical Header (`14/15`)**, **`86.7%` All-Scored Exact (`13/15`, including `13/13 = 100%` on digital PDFs)**, **`0/33` Null Hallucinations**, and **`ECE = 0.0083`**.
- **Unseen `dev` split (`synthetic-v1.0/dev`, n=45):** **`73.3%` All-Scored Exact (`33/45`)** and **`99.70%` Line-Cell Accuracy**, outperforming both our from-scratch `bilstm-crf-v1` baseline (`28/45`, `62.2%`) and the archived v1.0 Gemini API run (`30/45`, `66.7%` full denominator) while running **27.8× faster** (`293 ms` vs `8,160 ms` p50) at **`$0` offline cost**.
- **Full Report Index:**
  - Multi-Model Comparison Table: [reports/model-comparison.md](reports/model-comparison.md)
  - Primary Model — Held-out `test` (`auto`): [Report MD](reports/lilt-v1-test-auto-evaluation/report.md) · [Interactive HTML](reports/lilt-v1-test-auto-evaluation/report.html) · [Raw JSON](reports/lilt-v1-test-auto-evaluation.json)
  - Primary Model — Held-out `test` (`force-ocr`): [Report MD](reports/lilt-v1-test-ocr-evaluation/report.md) · [Interactive HTML](reports/lilt-v1-test-ocr-evaluation/report.html)
  - Primary Model — `dev` (`auto` / `force-ocr`): [Dev Auto MD](reports/lilt-v1-dev-auto-evaluation/report.md) · [Dev OCR MD](reports/lilt-v1-dev-ocr-evaluation/report.md)
  - Baseline From-Scratch `bilstm-crf-v1`: [Dev Auto MD](reports/bilstm-v1-dev-auto-evaluation/report.md) · [Test Auto MD](reports/bilstm-v1-test-auto-evaluation/report.md)
  - OOD 5 Unseen Layouts Clean vs. Scan (`ood_test`, n=99): [LiLT OOD MD](reports/lilt-v1-ood-test-evaluation/report.md) · [BiLSTM OOD MD](reports/bilstm-v1-ood-test-evaluation/report.md)

### 5.1 Frozen `synthetic-v1.0` Benchmark (`dev`: 45 docs, `test`: 15 held-out unseen `receipt` docs)

| Model / Run | Provider | Split | OCR | Schema Pass | Business Valid | Critical Header | All Scored Exact | Macro-F1 | Line-Cell Acc | Exact Row F1 | Null Halluc. | ECE | CPU Latency p50 | Notes |
|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `gemini-4-hydrogen` *(archived)* | `gemini` | `dev` | — | 68.9% (31/45) | 66.7% | 68.9% (31/45) | 66.7% (30/45) | — | 67.3% | — | 0/82 | — | 8,160 ms | Partial (`38/45` attempted; `timeout=4, 503=2, 429=1`); on 31 received outputs: `30/31` exact |
| `bilstm-crf-v1` (FP32, 11.6 MB) | `local_ai` | `dev` | `auto` | **100%** (45/45) | 80.0% | 82.2% (37/45) | 62.2% (28/45) | 98.80% | 98.37% | 92.59% | **0/104** | 0.0459 | **41 ms** | Trained 100% from scratch, offline `$0` |
| `bilstm-crf-v1` (INT8, 2.9 MB) | `local_ai` | `dev` | `auto` | **100%** (45/45) | 80.0% | 82.2% (37/45) | 62.2% (28/45) | 98.80% | 98.37% | 92.59% | **0/104** | 0.0458 | 68 ms | Lossless 3.9× compression |
| `bilstm-crf-v1` (`--disable-row-head`) | `local_ai` | `dev` | `auto` | **100%** (45/45) | 80.0% | 82.2% (37/45) | 62.2% (28/45) | 98.01% | 95.29% | 92.25% | 1/104 | 0.0487 | 40 ms | Geometric clustering (`-3.1 pp` line-cell vs Biaffine) |
| `bilstm-crf-v1` (`force-ocr`) | `local_ai` | `dev` | `force` | **100%** (45/45) | 64.4% | **86.7%** (39/45) | 40.0% (18/45) | 98.14% | 95.26% | 77.78% | **0/104** | 0.0462 | 4,346 ms | 45/45 pages OCR'd with RapidOCR |
| **`lilt-roberta-en-v1` (FP32, default)** | `local_ai` | `dev` | `auto` | **100%** (45/45) | **86.7%** | 73.3% (33/45) | **73.3% (33/45)** | 98.55% | **99.70%** | **99.26%** | **0/104** | **0.0077** | 293 ms | **27.8× faster than Gemini, offline `$0`** |
| `lilt-roberta-en-v1` (INT8, 125 MB) | `local_ai` | `dev` | `auto` | **100%** (45/45) | 88.9% | 51.1% (23/45) | 48.9% (22/45) | 91.79% | 84.74% | 88.89% | 7/104 | 0.1042 | 247 ms | Naive dynamic INT8 degrades Transformer calibration → FP32 kept default |
| `lilt-roberta-en-v1` (`force-ocr`) | `local_ai` | `dev` | `force` | **100%** (45/45) | 62.2% | 71.1% (32/45) | 40.0% (18/45) | 97.54% | 96.15% | 82.22% | **0/104** | 0.0193 | 4,392 ms | 45/45 pages OCR'd |
| `bilstm-crf-v1` *(held-out, once)* | `local_ai` | **`test`** | `auto` | **100%** (15/15) | 40.0% | 60.0% (9/15) | 33.3% (5/15) | 88.66% | 64.00% | 88.42% | 2/33 | 0.1167 | 39 ms | Unseen `receipt` layout + unseen suppliers |
| **`lilt-roberta-en-v1`** *(held-out, once)* | `local_ai` | **`test`** | `auto` | **100%** (15/15) | **100%** | **93.3% (14/15)** | **86.7% (13/15)** | **99.31%** | **99.11%** | **95.56%** | **0/33** | **0.0083** | 303 ms | **`13/13` (100%) exact on digital PDFs; 14/16 entities at 100% F1** |
| `lilt-roberta-en-v1` *(held-out, once)* | `local_ai` | **`test`** | `force` | **100%** (15/15) | 93.3% | **93.3% (14/15)** | 46.7% (7/15) | 98.40% | 96.00% | 80.00% | **0/33** | 0.0256 | 6,639 ms | 15/15 unseen receipts under full OCR |

### 5.2 Out-of-Distribution (`synth_v2 ood_test`: 5 Unseen Layouts `L24..L28`, Clean PDF vs. Scan-Augmented PNG)

| Model | Overall (99 docs) | Clean Digital PDF (50 docs) | Clean PDF excl. `L26` (40 docs) | Scan Mild (17) | Scan Medium (17) | Scan Heavy (15) | Macro-F1 | Null Halluc. |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| `bilstm-crf-v1` | `37/99` exact (`51/99` crit.) | `34/50` exact (`40/50` crit.) | `34/40` (85.0%) | `2/17` | `1/17` | `0/15` | 85.20% | 7/363 |
| **`lilt-roberta-en-v1`** | **`46/99` exact (`59/99` crit.)** | **`38/50` exact (`40/50` crit.)** | **`38/40` (95.0% exact, 100% crit.)** | **`4/17`** | **`3/17`** | **`1/15`** | **87.32%** | **3/363** |

### 5.3 Visual Evaluation Diagnostics

#### Per-Entity Strict F1 on Held-Out Unseen `receipt` Test Set (`lilt-roberta-en-v1`, 14/16 entities at 100.0%)
![Per-Entity Strict F1 on Held-Out Test](reports/lilt-v1-test-auto-evaluation/plots/entity_f1.png)

#### Confidence Calibration & Selective Auto-Approve Curve (`lilt-roberta-en-v1`, `ECE = 0.0077`)
![Calibration Reliability Diagram and Accuracy vs Coverage](reports/lilt-v1-dev-auto-evaluation/plots/calibration_curve.png)

#### From-Scratch `Layout-BiLSTM-CRF` Learning Curve (11 Epochs on GTX 1650 Ti) & OOD Layout Slicing (`L24..L28`)
![BiLSTM-CRF Learning Curve](reports/bilstm-v1-dev-auto-evaluation/plots/learning_curve.png)
![LiLT OOD Layout Slicing](reports/lilt-v1-ood-test-evaluation/plots/layout_slicing.png)

### 5.4 Key Engineering Findings & Honest Error Analysis

1. **Generalization Leap (Pretrained 2D Transformer vs. From-Scratch Baseline):** On the completely unseen held-out `receipt` layout (`synthetic-v1.0/test`), `lilt-roberta-en-v1` improves exact-document accuracy by **`+53.3 pp`** (`33.3% → 86.7%`), Macro-F1 by **`+10.65 pp`** (`88.66% → 99.31%`), and calibration error by **`14×`** (`ECE 0.1167 → 0.0083`) compared to the from-scratch `bilstm-crf-v1`.
2. **Quantization Trade-off:** Dynamic INT8 is lossless on `bilstm-crf-v1` (`11.56 MB → 2.94 MB`, identical `98.80%` Macro-F1), whereas uncalibrated post-training dynamic INT8 degrades Transformer attention calibration on `lilt-roberta-en-v1` (`98.55% → 91.79%`, `ECE 0.0077 → 0.1042`). FP32 is therefore retained as the default runtime artifact for `LiLT` (static INT8 / QAT is planned future work).
3. **RapidOCR Space-Drop Recovery:** Deterministic OCR boundary splitting for PP-OCRv4 English space drops (e.g., `Total:TotalUSD233.15`, `SupplierTaxID:TAX-DEV-102`) and full-width CJK punctuation (`22，2026`), scoped strictly to `source == "ocr"`, lifted `bilstm-crf-v1` `dev` `force-ocr` Critical Header exactness from `4/45` to `39/45` (`+77.8 pp`).
4. **Honest Current Limitations & Next Steps:**
   - **4 GB VRAM Partial Fine-Tuning:** Local `lilt-roberta-en-v1` froze embeddings + bottom 8 layers (31.18M trainable params on 2,400 `synth_v2` docs) to fit a `GTX 1650 Ti 4 GB`. On `dev`, 13/16 entities reached `100%` F1, with misses concentrated on two OOV supplier names containing product nouns (`Granite Office Furnishings`, `Ironworks Safety Gear Inc.`). Full unfrozen 12-layer fine-tuning on 8,000+ docs + `CORD-v2` is provided via [ml/notebooks/train_colab.ipynb](ml/notebooks/train_colab.ipynb).
   - **Strict No-Guessing Currency Policy (`L26`):** Layout `L26` displays bare `$` symbols without an explicit `USD` code; both models strictly return `currency = null` rather than guessing between USD/CAD/AUD, accounting for all `10/10` clean misses on `L26`.
   - **Heavy Scan Noise:** Skewed/blurred/JPEG-compressed scans (`scan_medium`/`scan_heavy`) remain OCR-bound; adding deskew preprocessing and training on real OCR token streams + `CORD-v2` / `DocILE` is the primary next iteration.
   - **MVP Scope:** Positive `USD` purchase invoices (`document_type = "invoice"`). Credit notes, multi-currency (e.g. VND/EUR), invoice-level discounts, per-line multi-tax rates, external ERP webhooks, RBAC, and async worker queues are cleanly separated as future extensions.

---

## 6. Directory Structure

- `invoice_intake/` — Lightweight runtime package (zero PyTorch/Transformers dependency at inference time):
  - `labels.py` — Single source of truth for the 31 BIO2 entity tags, 3 document types, and partial-label masks.
  - `config.py` — `.env` / environment loader, model directory discovery, and automatic default model selection.
  - `ingestion.py` — Hybrid PyMuPDF digital word extractor + lazy `rapidocr-onnxruntime` (PP-OCRv4), reading-order sorting, OCR space-drop recovery, and PNG page rendering.
  - `features.py` — Pure-Python lexical/shape/2D geometry features, exact Viterbi CRF decoder, and constrained average-linkage row clustering.
  - `inference_runtime.py` — CPU `onnxruntime` runners (`BiLstmCrfOnnxRunner`, `LayoutTransformerOnnxRunner`) with sliding-window merging, temperature scaling, and `row_head.onnx`.
  - `normalizer.py` — Strict deterministic field normalizers and `InvoiceExtraction` assembly with bounding-box & confidence grounding.
  - `provider.py` — `FixtureProvider` and offline `LocalAIProvider` (no silent fallback).
  - `schema.py`, `validation.py`, `store.py`, `api.py` — Strict Pydantic v2 (`extra="forbid"`), `Decimal` validation + low-confidence warnings, SQLite WAL/optimistic-concurrency workflow, and REST API.
  - `run_batch.py`, `evaluate.py` — Offline batch runner and scientific evaluation engine.
- `ml/` — Training, leak-free data engine (`ml/data/`), custom PyTorch models (`ml/models/`), calibration (`ml/calibrate.py`), ONNX export (`ml/export_onnx.py`), visual report generator (`ml/report.py`), YAML configs (`ml/config/`), and Colab T4 notebook (`ml/notebooks/train_colab.ipynb`).
- `static/` — Web UI (`index.html`, `styles.css`, `app.js`) with SVG bounding-box overlays, confidence badges, report comparator, and feedback export.
- `dataset/` — **Frozen `synthetic-v1.0` benchmark** (60 docs: 45 `dev` + 15 held-out `test` — untouched from v1.0).
- `artifacts/models/` — Tracked model cards, configs, calibration files, and training histories (heavy `.pt`/`.onnx`/tokenizer binaries are gitignored and generated via training or downloaded via [scripts/download_model.py](scripts/download_model.py)).
- `reports/` — Evaluation JSONs, Markdown/HTML/PNG report bundles, [model-comparison.md](reports/model-comparison.md), [verification.json](reports/verification.json), and [archived/](reports/archived/) v1.0 Gemini baselines.
- `tests/` — **87** Python unit/integration tests (`unittest`) and **8** Playwright Chromium E2E specs (`tests/e2e/`).

---

## 7. Quickstart: Setup, Running, Training & Testing

Reference environment: **Python 3.12** (tested on 3.12.10), Node.js 24+ (for Playwright E2E).

### Install Core App + Lightweight CPU ONNX Runtime

```powershell
# Windows PowerShell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -c constraints.txt
.\.venv\Scripts\python.exe -m pip install -r requirements-inference.txt
```

```bash
# macOS / Linux
python3.12 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -c constraints.txt
.venv/bin/python -m pip install -r requirements-inference.txt
```

### Start the Web Application

```powershell
# Fixture demo mode (default, zero model weights required)
.\.venv\Scripts\python.exe -m invoice_intake

# Pure-AI local ONNX mode (auto-selects highest-priority ready model under artifacts/models/)
$env:INVOICE_INTAKE_PROVIDER = "local_ai"
.\.venv\Scripts\python.exe -m invoice_intake
```

Open `http://127.0.0.1:8000` (interactive OpenAPI docs at `http://127.0.0.1:8000/docs`).

### Docker (CPU-Only Production Container)

```bash
docker build -t ai-invoice-kie:v2 .
docker run --rm -p 8000:8000 -v "$PWD/artifacts/models:/app/artifacts/models" ai-invoice-kie:v2
```

### Reproduce Data Generation, Training, Calibration, ONNX Export & Reports

```powershell
# Optional ML training stack (install CUDA PyTorch wheel first if using an NVIDIA GPU)
.\.venv\Scripts\python.exe -m pip install -r requirements-train.txt

# 1. Build leak-free Synth v2 dataset (+ optional --include-cord for CORD-v2 CC-BY-4.0)
.\.venv\Scripts\python.exe -m ml.data.build_dataset --output-dir data/ml_datasets/v2 --train-count 6000 --val-count 800 --ood-count 500 --eval-render-val 50 --eval-render-ood 50

# 2. Train, calibrate, and export from-scratch Layout-BiLSTM-CRF baseline
.\.venv\Scripts\python.exe -m ml.train --config ml/config/bilstm_v1.yaml
.\.venv\Scripts\python.exe -m ml.calibrate --model-dir artifacts/models/bilstm-crf-v1 --data-dir data/ml_datasets/v2
.\.venv\Scripts\python.exe -m ml.export_onnx --model-dir artifacts/models/bilstm-crf-v1 --quantize-int8

# 3. Train, calibrate, and export primary LiLT-RoBERTa-en-base (MIT)
# Full unfrozen 12-layer recipe (16 GB GPU / Colab T4):
.\.venv\Scripts\python.exe -m ml.train --config ml/config/lilt_v1.yaml --batch-size 8 --grad-accum 2 --epochs 6
# 4 GB laptop GPU recipe (freeze embeddings + bottom 8 layers):
.\.venv\Scripts\python.exe -m ml.train --config ml/config/lilt_v1.yaml --freeze-backbone-layers 8 --no-grad-checkpointing --batch-size 4 --grad-accum 2 --max-length 320 --max-train-docs 2400 --max-val-docs 400 --epochs 4 --lr 1e-4

.\.venv\Scripts\python.exe -m ml.calibrate --model-dir artifacts/models/lilt-roberta-en-v1 --data-dir data/ml_datasets/v2
.\.venv\Scripts\python.exe -m ml.export_onnx --model-dir artifacts/models/lilt-roberta-en-v1 --quantize-int8

# 4. Run offline batch evaluation and generate Markdown/HTML/PNG report bundle
.\.venv\Scripts\python.exe -m invoice_intake.run_batch --provider local_ai --model-dir artifacts/models/lilt-roberta-en-v1 --split dev --ocr-mode auto --output data/benchmark/lilt-v1-dev-auto.json
.\.venv\Scripts\python.exe -m invoice_intake.evaluate --predictions data/benchmark/lilt-v1-dev-auto.json --split dev --output reports/lilt-v1-dev-auto-evaluation.json
.\.venv\Scripts\python.exe -m ml.report --evaluation reports/lilt-v1-dev-auto-evaluation.json --history artifacts/models/lilt-roberta-en-v1/history.json
```

See [scripts/prepare_external_datasets.md](scripts/prepare_external_datasets.md) for optional `FATURA` / `DocILE` dataset setup and [ml/notebooks/train_colab.ipynb](ml/notebooks/train_colab.ipynb) for one-click Colab T4 GPU training.

### Run Full Verification Suite

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node --check static/app.js
npm ci
npx playwright install chromium
.\.venv\Scripts\python.exe tests/run_e2e.py
```

[GitHub Actions](.github/workflows/ci.yml) runs all 87 offline Python unit/integration tests, JavaScript syntax validation, and all 8 Playwright Chromium browser workflows on Python 3.12 on every push and pull request.
