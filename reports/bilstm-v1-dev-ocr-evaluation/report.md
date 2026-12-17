# Extraction Evaluation Report — bilstm-crf-v1 (dev)

- **Generated:** 2026-12-16T14:05:54+00:00
- **Provider / Model:** `local_ai` / `bilstm-crf-v1`
- **Dataset / Split:** `synthetic-v1.0` / `dev` (n=45)
- **OCR Mode:** `force`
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
| Business Valid (`Decimal` math) | 29/45 (64.44%) |
| Critical Header All Exact | 39/45 (86.67%) |
| All Scored Fields Exact | 18/45 (40.00%) |
| Entity Micro-F1 / Macro-F1 | 97.21% / 98.14% |
| Header Macro-F1 | 99.01% |
| Line-Cell Accuracy (indexed) | 643/675 (95.26%) |
| Line-Item Exact Row F1 (Hungarian) | 77.78% |
| Row Count Exact Docs | 45/45 (100.00%) |
| Null Hallucinations | 0/104 (0.00%) |
| Calibration ECE / Brier | 0.05 / 0.03 |
| Latency p50 / p95 | 4346.00 ms / 5186.00 ms |
| Throughput | 0.23 docs/s |
| Silent Errors (valid math, wrong label) | 11 |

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
| `banded` | 15 | 15/15 (100.0%) | 13/15 (86.7%) | 4/15 (26.7%) |
| `classic` | 15 | 15/15 (100.0%) | 14/15 (93.3%) | 6/15 (40.0%) |
| `compact` | 15 | 15/15 (100.0%) | 12/15 (80.0%) | 8/15 (53.3%) |

### By Input Source (PDF Text vs OCR)

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `ocr` | 45 | 45/45 (100.0%) | 39/45 (86.7%) | 18/45 (40.0%) |

### By Noise Tag (Clean vs Scan)

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `clean` | 45 | 45/45 (100.0%) | 39/45 (86.7%) | 18/45 (40.0%) |

### By Page Count

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `1` | 45 | 45/45 (100.0%) | 39/45 (86.7%) | 18/45 (40.0%) |

## Error Taxonomy

| Error Type | Count |
|---|---:|
| `missing_entity` | 7 |
| `label_confusion` | 1 |

## Per-Field Accuracy & PRF

| Field | Exact | Precision | Recall | F1 |
|---|---:|---:|---:|---:|
| `document_type` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |
| `supplier_name` | 42/45 (93.33%) | 100.00% | 93.33% | 96.55% |
| `supplier_tax_id` | 43/45 (95.56%) | 100.00% | 94.29% | 97.06% |
| `invoice_number` | 43/45 (95.56%) | 97.73% | 95.56% | 96.63% |
| `invoice_date` | 44/45 (97.78%) | 100.00% | 97.78% | 98.88% |
| `due_date` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |
| `currency` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |
| `subtotal` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |
| `tax_total` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |
| `shipping_total` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |
| `total` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |

## Failed Documents (27/45)

| Doc ID | Layout | Source | Error Code | Header Diffs (gold → pred) | Line Missing/Extra |
|---|---|---|---|---|---|
| `dev-002` | `classic` | `ocr` | `—` | — | -0 / +0 |
| `dev-003` | `classic` | `ocr` | `—` | `supplier_name`: `Cedar Grove Stationery` → `None` (missing_entity) | -0 / +0 |
| `dev-004` | `classic` | `ocr` | `—` | — | -0 / +0 |
| `dev-005` | `classic` | `ocr` | `—` | — | -0 / +0 |
| `dev-006` | `classic` | `ocr` | `—` | — | -0 / +0 |
| `dev-009` | `classic` | `ocr` | `—` | — | -0 / +0 |
| `dev-011` | `classic` | `ocr` | `—` | — | -0 / +0 |
| `dev-012` | `classic` | `ocr` | `—` | — | -0 / +0 |
| `dev-015` | `classic` | `ocr` | `—` | — | -0 / +0 |
| `dev-016` | `banded` | `ocr` | `—` | — | -0 / +0 |
| `dev-017` | `banded` | `ocr` | `—` | — | -0 / +0 |
| `dev-018` | `banded` | `ocr` | `—` | — | -0 / +0 |
| `dev-019` | `banded` | `ocr` | `—` | — | -0 / +0 |
| `dev-021` | `banded` | `ocr` | `—` | `supplier_name`: `Cedar Grove Stationery` → `None` (missing_entity) | -0 / +0 |
| `dev-022` | `banded` | `ocr` | `—` | — | -0 / +0 |
| `dev-024` | `banded` | `ocr` | `—` | — | -0 / +0 |
| `dev-026` | `banded` | `ocr` | `—` | — | -0 / +0 |
| `dev-027` | `banded` | `ocr` | `—` | — | -0 / +0 |
| `dev-029` | `banded` | `ocr` | `—` | — | -0 / +0 |
| `dev-030` | `banded` | `ocr` | `—` | `supplier_name`: `Cedar Grove Stationery` → `None` (missing_entity) | -0 / +0 |
| `dev-032` | `compact` | `ocr` | `—` | — | -0 / +0 |
| `dev-034` | `compact` | `ocr` | `—` | `supplier_tax_id`: `TAX-DEV-107` → `None` (missing_entity) | -0 / +0 |
| `dev-035` | `compact` | `ocr` | `—` | — | -0 / +0 |
| `dev-038` | `compact` | `ocr` | `—` | `invoice_date`: `2026-10-02` → `None` (missing_entity) | -0 / +0 |
| `dev-041` | `compact` | `ocr` | `—` | `invoice_number`: `00140-A` → `None` (missing_entity) | -0 / +0 |
| `dev-042` | `compact` | `ocr` | `—` | — | -0 / +0 |
| `dev-043` | `compact` | `ocr` | `—` | `supplier_tax_id`: `TAX-DEV-107` → `None` (missing_entity); `invoice_number`: `INV-00142` → `TAX-DEV-107` (label_confusion) | -0 / +0 |
