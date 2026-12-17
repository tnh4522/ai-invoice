# Extraction Evaluation Report — bilstm-crf-v1 (dev)

- **Generated:** 2026-12-16T14:05:50+00:00
- **Provider / Model:** `local_ai` / `bilstm-crf-v1`
- **Dataset / Split:** `synthetic-v1.0` / `dev` (n=45)
- **OCR Mode:** `auto`
- **Pipeline / Schema SHA-256:** `pure-ai-kie-v2.0` / `123a498b4d71`
- **Git Commit:** `2baff5859725`
- **Note:** Raw output evaluation. Denominator includes the entire split, including unattempted files and errors.

## Model Card

| Property | Value |
|---|---|
| Architecture | `bilstm_crf` |
| Backbone | `None (trained from scratch)` |
| License | MIT (trained from scratch, zero pretrained weights) |
| Commercial Safe | `True` |
| Parameters | 3,294,306 |
| ONNX FP32 Size | 11.56 MB (max diff `4.77e-06`) |
| ONNX INT8 Size | 2.94 MB |
| Training Hardware | NVIDIA GeForce GTX 1650 Ti (1969.26 s) |

## Headline Metrics

| Metric | Value |
|---|---:|
| Schema Pass | 45/45 (100.00%) |
| Business Valid (`Decimal` math) | 36/45 (80.00%) |
| Critical Header All Exact | 37/45 (82.22%) |
| All Scored Fields Exact | 28/45 (62.22%) |
| Entity Micro-F1 / Macro-F1 | 98.54% / 98.80% |
| Header Macro-F1 | 99.00% |
| Line-Cell Accuracy (indexed) | 664/675 (98.37%) |
| Line-Item Exact Row F1 (Hungarian) | 92.59% |
| Row Count Exact Docs | 45/45 (100.00%) |
| Null Hallucinations | 0/104 (0.00%) |
| Calibration ECE / Brier | 0.05 / 0.02 |
| Latency p50 / p95 | 41.00 ms / 5144.00 ms |
| Throughput | 1.36 docs/s |
| Silent Errors (valid math, wrong label) | 8 |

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
| `banded` | 15 | 15/15 (100.0%) | 15/15 (100.0%) | 11/15 (73.3%) |
| `classic` | 15 | 15/15 (100.0%) | 8/15 (53.3%) | 8/15 (53.3%) |
| `compact` | 15 | 15/15 (100.0%) | 14/15 (93.3%) | 9/15 (60.0%) |

### By Input Source (PDF Text vs OCR)

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `ocr` | 6 | 6/6 (100.0%) | 5/6 (83.3%) | 4/6 (66.7%) |
| `pdf_text` | 39 | 39/39 (100.0%) | 32/39 (82.1%) | 24/39 (61.5%) |

### By Noise Tag (Clean vs Scan)

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `clean` | 45 | 45/45 (100.0%) | 37/45 (82.2%) | 28/45 (62.2%) |

### By Page Count

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `1` | 45 | 45/45 (100.0%) | 37/45 (82.2%) | 28/45 (62.2%) |

## Error Taxonomy

| Error Type | Count |
|---|---:|
| `missing_entity` | 9 |

## Per-Field Accuracy & PRF

| Field | Exact | Precision | Recall | F1 |
|---|---:|---:|---:|---:|
| `document_type` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |
| `supplier_name` | 38/45 (84.44%) | 100.00% | 84.44% | 91.57% |
| `supplier_tax_id` | 44/45 (97.78%) | 100.00% | 97.14% | 98.55% |
| `invoice_number` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |
| `invoice_date` | 44/45 (97.78%) | 100.00% | 97.78% | 98.88% |
| `due_date` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |
| `currency` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |
| `subtotal` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |
| `tax_total` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |
| `shipping_total` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |
| `total` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |

## Failed Documents (17/45)

| Doc ID | Layout | Source | Error Code | Header Diffs (gold → pred) | Line Missing/Extra |
|---|---|---|---|---|---|
| `dev-003` | `classic` | `pdf_text` | `—` | `supplier_name`: `Cedar Grove Stationery` → `None` (missing_entity) | -0 / +0 |
| `dev-004` | `classic` | `pdf_text` | `—` | `supplier_name`: `Delta Precision Hardware` → `None` (missing_entity) | -0 / +0 |
| `dev-005` | `classic` | `pdf_text` | `—` | `supplier_name`: `Eastgate Cloud Services` → `None` (missing_entity) | -0 / +0 |
| `dev-009` | `classic` | `pdf_text` | `—` | `supplier_name`: `Ironworks Safety Gear Inc.` → `None` (missing_entity) | -0 / +0 |
| `dev-012` | `classic` | `pdf_text` | `—` | `supplier_name`: `Cedar Grove Stationery` → `None` (missing_entity) | -0 / +0 |
| `dev-013` | `classic` | `pdf_text` | `—` | `supplier_name`: `Delta Precision Hardware` → `None` (missing_entity) | -0 / +0 |
| `dev-014` | `classic` | `pdf_text` | `—` | `supplier_name`: `Eastgate Cloud Services` → `None` (missing_entity) | -0 / +0 |
| `dev-016` | `banded` | `ocr` | `—` | — | -0 / +0 |
| `dev-018` | `banded` | `pdf_text` | `—` | — | -0 / +0 |
| `dev-020` | `banded` | `pdf_text` | `—` | `supplier_tax_id`: `TAX-DEV-102` → `None` (missing_entity) | -0 / +0 |
| `dev-022` | `banded` | `pdf_text` | `—` | — | -0 / +0 |
| `dev-032` | `compact` | `pdf_text` | `—` | — | -0 / +0 |
| `dev-034` | `compact` | `pdf_text` | `—` | — | -0 / +0 |
| `dev-035` | `compact` | `pdf_text` | `—` | — | -0 / +0 |
| `dev-038` | `compact` | `ocr` | `—` | `invoice_date`: `2026-10-02` → `None` (missing_entity) | -0 / +0 |
| `dev-042` | `compact` | `pdf_text` | `—` | — | -0 / +0 |
| `dev-043` | `compact` | `pdf_text` | `—` | — | -0 / +0 |
