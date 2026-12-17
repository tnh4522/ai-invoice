# Extraction Evaluation Report — lilt-roberta-en-v1 (dev)

- **Generated:** 2026-12-16T14:06:03+00:00
- **Provider / Model:** `local_ai` / `lilt-roberta-en-v1`
- **Dataset / Split:** `synthetic-v1.0` / `dev` (n=45)
- **OCR Mode:** `force`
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
| Business Valid (`Decimal` math) | 28/45 (62.22%) |
| Critical Header All Exact | 32/45 (71.11%) |
| All Scored Fields Exact | 18/45 (40.00%) |
| Entity Micro-F1 / Macro-F1 | 97.21% / 97.54% |
| Header Macro-F1 | 97.70% |
| Line-Cell Accuracy (indexed) | 649/675 (96.15%) |
| Line-Item Exact Row F1 (Hungarian) | 82.22% |
| Row Count Exact Docs | 45/45 (100.00%) |
| Null Hallucinations | 0/104 (0.00%) |
| Calibration ECE / Brier | 0.02 / 0.02 |
| Latency p50 / p95 | 4392.00 ms / 5400.00 ms |
| Throughput | 0.22 docs/s |
| Silent Errors (valid math, wrong label) | 10 |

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
| `banded` | 15 | 15/15 (100.0%) | 10/15 (66.7%) | 4/15 (26.7%) |
| `classic` | 15 | 15/15 (100.0%) | 12/15 (80.0%) | 5/15 (33.3%) |
| `compact` | 15 | 15/15 (100.0%) | 10/15 (66.7%) | 9/15 (60.0%) |

### By Input Source (PDF Text vs OCR)

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `ocr` | 45 | 45/45 (100.0%) | 32/45 (71.1%) | 18/45 (40.0%) |

### By Noise Tag (Clean vs Scan)

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `clean` | 45 | 45/45 (100.0%) | 32/45 (71.1%) | 18/45 (40.0%) |

### By Page Count

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `1` | 45 | 45/45 (100.0%) | 32/45 (71.1%) | 18/45 (40.0%) |

## Error Taxonomy

| Error Type | Count |
|---|---:|
| `wrong_value` | 9 |
| `missing_entity` | 4 |

## Per-Field Accuracy & PRF

| Field | Exact | Precision | Recall | F1 |
|---|---:|---:|---:|---:|
| `document_type` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |
| `supplier_name` | 33/45 (73.33%) | 78.57% | 73.33% | 75.86% |
| `supplier_tax_id` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |
| `invoice_number` | 45/45 (100.00%) | 100.00% | 100.00% | 100.00% |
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
| `dev-003` | `classic` | `ocr` | `—` | — | -0 / +0 |
| `dev-004` | `classic` | `ocr` | `—` | — | -0 / +0 |
| `dev-005` | `classic` | `ocr` | `—` | `supplier_name`: `Eastgate Cloud Services` → `Eastgate` (wrong_value) | -0 / +0 |
| `dev-006` | `classic` | `ocr` | `—` | — | -0 / +0 |
| `dev-007` | `classic` | `ocr` | `—` | `supplier_name`: `Granite Office Furnishings` → `None` (missing_entity) | -0 / +0 |
| `dev-009` | `classic` | `ocr` | `—` | `supplier_name`: `Ironworks Safety Gear Inc.` → `Inc.` (wrong_value) | -0 / +0 |
| `dev-011` | `classic` | `ocr` | `—` | — | -0 / +0 |
| `dev-012` | `classic` | `ocr` | `—` | — | -0 / +0 |
| `dev-015` | `classic` | `ocr` | `—` | — | -0 / +0 |
| `dev-016` | `banded` | `ocr` | `—` | `supplier_name`: `Granite Office Furnishings` → `Granite` (wrong_value) | -0 / +0 |
| `dev-017` | `banded` | `ocr` | `—` | — | -0 / +0 |
| `dev-018` | `banded` | `ocr` | `—` | `supplier_name`: `Ironworks Safety Gear Inc.` → `Ironworks` (wrong_value) | -0 / +0 |
| `dev-019` | `banded` | `ocr` | `—` | — | -0 / +0 |
| `dev-022` | `banded` | `ocr` | `—` | — | -0 / +0 |
| `dev-024` | `banded` | `ocr` | `—` | — | -0 / +0 |
| `dev-025` | `banded` | `ocr` | `—` | `supplier_name`: `Granite Office Furnishings` → `Granite` (wrong_value) | -0 / +0 |
| `dev-026` | `banded` | `ocr` | `—` | `supplier_name`: `Harborview Janitorial Supply` → `Harborview` (wrong_value) | -0 / +0 |
| `dev-027` | `banded` | `ocr` | `—` | `supplier_name`: `Ironworks Safety Gear Inc.` → `Ironworks` (wrong_value) | -0 / +0 |
| `dev-029` | `banded` | `ocr` | `—` | — | -0 / +0 |
| `dev-030` | `banded` | `ocr` | `—` | — | -0 / +0 |
| `dev-032` | `compact` | `ocr` | `—` | — | -0 / +0 |
| `dev-034` | `compact` | `ocr` | `—` | `supplier_name`: `Granite Office Furnishings` → `None` (missing_entity) | -0 / +0 |
| `dev-036` | `compact` | `ocr` | `—` | `supplier_name`: `Ironworks Safety Gear Inc.` → `Ironworks` (wrong_value) | -0 / +0 |
| `dev-038` | `compact` | `ocr` | `—` | `invoice_date`: `2026-10-02` → `None` (missing_entity) | -0 / +0 |
| `dev-043` | `compact` | `ocr` | `—` | `supplier_name`: `Granite Office Furnishings` → `None` (missing_entity) | -0 / +0 |
| `dev-045` | `compact` | `ocr` | `—` | `supplier_name`: `Ironworks Safety Gear Inc.` → `Inc.` (wrong_value) | -0 / +0 |
