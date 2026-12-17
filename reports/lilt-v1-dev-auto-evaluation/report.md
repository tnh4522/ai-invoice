# Extraction Evaluation Report — lilt-roberta-en-v1 (dev)

- **Generated:** 2026-12-16T14:05:58+00:00
- **Provider / Model:** `local_ai` / `lilt-roberta-en-v1`
- **Dataset / Split:** `synthetic-v1.0` / `dev` (n=45)
- **OCR Mode:** `auto`
- **Pipeline / Schema SHA-256:** `pure-ai-kie-v2.0` / `123a498b4d71`
- **Git Commit:** `2baff5859725`
- **Note:** Raw output evaluation. Denominator includes the entire split, including unattempted files and errors.

## Model Card

| Property | Value |
|---|---|
| Architecture | `lilt_multihead` |
| Backbone | `SCUT-DLVCLab/lilt-roberta-en-base` |
| License | MIT (SCUT-DLVCLab/lilt-roberta-en-base + custom heads) |
| Commercial Safe | `True` |
| Parameters | 131,803,108 |
| ONNX FP32 Size | 496.43 MB (max diff `8.11e-06`) |
| ONNX INT8 Size | 125.26 MB |
| Training Hardware | NVIDIA GeForce GTX 1650 Ti (4107.80 s) |

## Headline Metrics

| Metric | Value |
|---|---:|
| Schema Pass | 45/45 (100.00%) |
| Business Valid (`Decimal` math) | 39/45 (86.67%) |
| Critical Header All Exact | 33/45 (73.33%) |
| All Scored Fields Exact | 33/45 (73.33%) |
| Entity Micro-F1 / Macro-F1 | 98.97% / 98.55% |
| Header Macro-F1 | 98.00% |
| Line-Cell Accuracy (indexed) | 673/675 (99.70%) |
| Line-Item Exact Row F1 (Hungarian) | 99.26% |
| Row Count Exact Docs | 45/45 (100.00%) |
| Null Hallucinations | 0/104 (0.00%) |
| Calibration ECE / Brier | 0.01 / 0.01 |
| Latency p50 / p95 | 293.00 ms / 5367.00 ms |
| Throughput | 0.96 docs/s |
| Silent Errors (valid math, wrong label) | 6 |

### Learning Curve

![Learning Curve](plots/learning_curve.png)

### Per-Entity F1

![Per-Entity F1](plots/entity_f1.png)

### Layout Slicing

![Layout Slicing](plots/layout_slicing.png)

### Calibration & Coverage

![Calibration & Coverage](plots/calibration_curve.png)

### Header Confusion Matrix

![Header Confusion Matrix](plots/confusion_matrix.png)

## Error Slicing

### By Layout

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `banded` | 15 | 15/15 (100.0%) | 10/15 (66.7%) | 10/15 (66.7%) |
| `classic` | 15 | 15/15 (100.0%) | 13/15 (86.7%) | 13/15 (86.7%) |
| `compact` | 15 | 15/15 (100.0%) | 10/15 (66.7%) | 10/15 (66.7%) |

### By Input Source (PDF Text vs OCR)

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `ocr` | 6 | 6/6 (100.0%) | 4/6 (66.7%) | 4/6 (66.7%) |
| `pdf_text` | 39 | 39/39 (100.0%) | 29/39 (74.4%) | 29/39 (74.4%) |

### By Noise Tag (Clean vs Scan)

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `clean` | 45 | 45/45 (100.0%) | 33/45 (73.3%) | 33/45 (73.3%) |

### By Page Count

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `1` | 45 | 45/45 (100.0%) | 33/45 (73.3%) | 33/45 (73.3%) |

## Error Taxonomy

| Error Type | Count |
|---|---:|
| `wrong_value` | 7 |
| `missing_entity` | 5 |

## Per-Field Accuracy & PRF

| Field | Exact | Precision | Recall | F1 |
|---|---:|---:|---:|---:|
| `document_type` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |
| `supplier_name` | 34/45 (75.56%) | 82.93% | 75.56% | 79.07% |
| `supplier_tax_id` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |
| `invoice_number` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |
| `invoice_date` | 44/45 (97.78%) | 100.00% | 97.78% | 98.88% |
| `due_date` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |
| `currency` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |
| `subtotal` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |
| `tax_total` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |
| `shipping_total` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |
| `total` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |

## Failed Documents (12/45)

| Doc ID | Layout | Source | Error Code | Header Diffs (gold → pred) | Line Missing/Extra |
|---|---|---|---|---|---|
| `dev-007` | `classic` | `pdf_text` | `—` | `supplier_name`: `Granite Office Furnishings` → `None` (missing_entity) | -0 / +0 |
| `dev-009` | `classic` | `pdf_text` | `—` | `supplier_name`: `Ironworks Safety Gear Inc.` → `Ironworks` (wrong_value) | -0 / +0 |
| `dev-016` | `banded` | `ocr` | `—` | `supplier_name`: `Granite Office Furnishings` → `Granite` (wrong_value) | -0 / +0 |
| `dev-018` | `banded` | `pdf_text` | `—` | `supplier_name`: `Ironworks Safety Gear Inc.` → `Ironworks` (wrong_value) | -0 / +0 |
| `dev-022` | `banded` | `pdf_text` | `—` | `supplier_name`: `Delta Precision Hardware` → `Delta Precision` (wrong_value) | -0 / +0 |
| `dev-025` | `banded` | `pdf_text` | `—` | `supplier_name`: `Granite Office Furnishings` → `None` (missing_entity) | -0 / +0 |
| `dev-027` | `banded` | `pdf_text` | `—` | `supplier_name`: `Ironworks Safety Gear Inc.` → `Ironworks` (wrong_value) | -0 / +0 |
| `dev-034` | `compact` | `pdf_text` | `—` | `supplier_name`: `Granite Office Furnishings` → `None` (missing_entity) | -0 / +0 |
| `dev-036` | `compact` | `pdf_text` | `—` | `supplier_name`: `Ironworks Safety Gear Inc.` → `Ironworks` (wrong_value) | -0 / +0 |
| `dev-038` | `compact` | `ocr` | `—` | `invoice_date`: `2026-10-02` → `None` (missing_entity) | -0 / +0 |
| `dev-043` | `compact` | `pdf_text` | `—` | `supplier_name`: `Granite Office Furnishings` → `None` (missing_entity) | -0 / +0 |
| `dev-045` | `compact` | `pdf_text` | `—` | `supplier_name`: `Ironworks Safety Gear Inc.` → `Ironworks` (wrong_value) | -0 / +0 |
