# Extraction Evaluation Report — lilt-roberta-en-v1 (test)

- **Generated:** 2026-12-16T14:06:14+00:00
- **Provider / Model:** `local_ai` / `lilt-roberta-en-v1`
- **Dataset / Split:** `synthetic-v1.0` / `test` (n=15)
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
| Schema Pass | 15/15 (100.00%) |
| Business Valid (`Decimal` math) | 15/15 (100.00%) |
| Critical Header All Exact | 14/15 (93.33%) |
| All Scored Fields Exact | 13/15 (86.67%) |
| Entity Micro-F1 / Macro-F1 | 99.16% / 99.31% |
| Header Macro-F1 | 99.39% |
| Line-Cell Accuracy (indexed) | 223/225 (99.11%) |
| Line-Item Exact Row F1 (Hungarian) | 95.56% |
| Row Count Exact Docs | 15/15 (100.00%) |
| Null Hallucinations | 0/33 (0.00%) |
| Calibration ECE / Brier | 0.01 / 0.01 |
| Latency p50 / p95 | 303.00 ms / 9547.00 ms |
| Throughput | 0.81 docs/s |
| Silent Errors (valid math, wrong label) | 2 |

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
| `receipt` | 15 | 15/15 (100.0%) | 14/15 (93.3%) | 13/15 (86.7%) |

### By Input Source (PDF Text vs OCR)

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `ocr` | 2 | 2/2 (100.0%) | 1/2 (50.0%) | 0/2 (0.0%) |
| `pdf_text` | 13 | 13/13 (100.0%) | 13/13 (100.0%) | 13/13 (100.0%) |

### By Noise Tag (Clean vs Scan)

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `clean` | 15 | 15/15 (100.0%) | 14/15 (93.3%) | 13/15 (86.7%) |

### By Page Count

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `1` | 15 | 15/15 (100.0%) | 14/15 (93.3%) | 13/15 (86.7%) |

## Error Taxonomy

| Error Type | Count |
|---|---:|
| `wrong_value` | 1 |

## Per-Field Accuracy & PRF

| Field | Exact | Precision | Recall | F1 |
|---|---:|---:|---:|---:|
| `document_type` | 15/15 (100.00%) | 100.00% | 100.00% | 100.00% |
| `supplier_name` | 14/15 (93.33%) | 93.33% | 93.33% | 93.33% |
| `supplier_tax_id` | 15/15 (100.00%) | 100.00% | 100.00% | 100.00% |
| `invoice_number` | 15/15 (100.00%) | 100.00% | 100.00% | 100.00% |
| `invoice_date` | 15/15 (100.00%) | 100.00% | 100.00% | 100.00% |
| `due_date` | 15/15 (100.00%) | 100.00% | 100.00% | 100.00% |
| `currency` | 15/15 (100.00%) | 100.00% | 100.00% | 100.00% |
| `subtotal` | 15/15 (100.00%) | 100.00% | 100.00% | 100.00% |
| `tax_total` | 15/15 (100.00%) | 100.00% | 100.00% | 100.00% |
| `shipping_total` | 15/15 (100.00%) | 100.00% | 100.00% | 100.00% |
| `total` | 15/15 (100.00%) | 100.00% | 100.00% | 100.00% |

## Failed Documents (2/15)

| Doc ID | Layout | Source | Error Code | Header Diffs (gold → pred) | Line Missing/Extra |
|---|---|---|---|---|---|
| `test-001` | `receipt` | `ocr` | `—` | `supplier_name`: `Kestrel Office Systems` → `Kestrel` (wrong_value) | -0 / +0 |
| `test-008` | `receipt` | `ocr` | `—` | — | -0 / +0 |
