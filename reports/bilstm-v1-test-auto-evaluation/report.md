# Extraction Evaluation Report — bilstm-crf-v1 (test)

- **Generated:** 2026-12-16T14:06:08+00:00
- **Provider / Model:** `local_ai` / `bilstm-crf-v1`
- **Dataset / Split:** `synthetic-v1.0` / `test` (n=15)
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
| Schema Pass | 15/15 (100.00%) |
| Business Valid (`Decimal` math) | 6/15 (40.00%) |
| Critical Header All Exact | 9/15 (60.00%) |
| All Scored Fields Exact | 5/15 (33.33%) |
| Entity Micro-F1 / Macro-F1 | 80.79% / 88.66% |
| Header Macro-F1 | 97.73% |
| Line-Cell Accuracy (indexed) | 160/250 (64.00%) |
| Line-Item Exact Row F1 (Hungarian) | 88.42% |
| Row Count Exact Docs | 10/15 (66.67%) |
| Null Hallucinations | 2/33 (6.06%) |
| Calibration ECE / Brier | 0.12 / 0.12 |
| Latency p50 / p95 | 39.00 ms / 6211.00 ms |
| Throughput | 1.27 docs/s |
| Silent Errors (valid math, wrong label) | 1 |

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
| `receipt` | 15 | 15/15 (100.0%) | 9/15 (60.0%) | 5/15 (33.3%) |

### By Input Source (PDF Text vs OCR)

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `ocr` | 2 | 2/2 (100.0%) | 2/2 (100.0%) | 0/2 (0.0%) |
| `pdf_text` | 13 | 13/13 (100.0%) | 7/13 (53.8%) | 5/13 (38.5%) |

### By Noise Tag (Clean vs Scan)

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `clean` | 15 | 15/15 (100.0%) | 9/15 (60.0%) | 5/15 (33.3%) |

### By Page Count

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `1` | 15 | 15/15 (100.0%) | 9/15 (60.0%) | 5/15 (33.3%) |

## Error Taxonomy

| Error Type | Count |
|---|---:|
| `missing_entity` | 6 |
| `row_count_mismatch` | 5 |

## Per-Field Accuracy & PRF

| Field | Exact | Precision | Recall | F1 |
|---|---:|---:|---:|---:|
| `document_type` | 15/15 (100.00%) | 100.00% | 100.00% | 100.00% |
| `supplier_name` | 9/15 (60.00%) | 100.00% | 60.00% | 75.00% |
| `supplier_tax_id` | 15/15 (100.00%) | 100.00% | 100.00% | 100.00% |
| `invoice_number` | 15/15 (100.00%) | 100.00% | 100.00% | 100.00% |
| `invoice_date` | 15/15 (100.00%) | 100.00% | 100.00% | 100.00% |
| `due_date` | 15/15 (100.00%) | 100.00% | 100.00% | 100.00% |
| `currency` | 15/15 (100.00%) | 100.00% | 100.00% | 100.00% |
| `subtotal` | 15/15 (100.00%) | 100.00% | 100.00% | 100.00% |
| `tax_total` | 15/15 (100.00%) | 100.00% | 100.00% | 100.00% |
| `shipping_total` | 15/15 (100.00%) | 100.00% | 100.00% | 100.00% |
| `total` | 15/15 (100.00%) | 100.00% | 100.00% | 100.00% |

## Failed Documents (10/15)

| Doc ID | Layout | Source | Error Code | Header Diffs (gold → pred) | Line Missing/Extra |
|---|---|---|---|---|---|
| `test-001` | `receipt` | `ocr` | `—` | — | -0 / +1 |
| `test-004` | `receipt` | `pdf_text` | `—` | `supplier_name`: `Veridian Tech Components` → `None` (missing_entity) | -0 / +0 |
| `test-005` | `receipt` | `pdf_text` | `—` | `supplier_name`: `Westbrook Facility Depot` → `None` (missing_entity) | -0 / +1 |
| `test-008` | `receipt` | `ocr` | `—` | — | -0 / +0 |
| `test-009` | `receipt` | `pdf_text` | `—` | `supplier_name`: `Veridian Tech Components` → `None` (missing_entity) | -0 / +1 |
| `test-010` | `receipt` | `pdf_text` | `—` | `supplier_name`: `Westbrook Facility Depot` → `None` (missing_entity) | -0 / +0 |
| `test-011` | `receipt` | `pdf_text` | `—` | — | -0 / +1 |
| `test-013` | `receipt` | `pdf_text` | `—` | — | -0 / +1 |
| `test-014` | `receipt` | `pdf_text` | `—` | `supplier_name`: `Veridian Tech Components` → `None` (missing_entity) | -0 / +0 |
| `test-015` | `receipt` | `pdf_text` | `—` | `supplier_name`: `Westbrook Facility Depot` → `None` (missing_entity) | -0 / +0 |
