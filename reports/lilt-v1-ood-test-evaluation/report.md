# Extraction Evaluation Report — lilt-roberta-en-v1 (ood_test)

- **Generated:** 2026-12-16T14:16:35+00:00
- **Provider / Model:** `local_ai` / `lilt-roberta-en-v1`
- **Dataset / Split:** `synth-v2.0-eval` / `ood_test` (n=99)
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
| Schema Pass | 99/99 (100.00%) |
| Business Valid (`Decimal` math) | 55/99 (55.56%) |
| Critical Header All Exact | 59/99 (59.60%) |
| All Scored Fields Exact | 46/99 (46.46%) |
| Entity Micro-F1 / Macro-F1 | 78.60% / 87.32% |
| Header Macro-F1 | 95.42% |
| Line-Cell Accuracy (indexed) | 1224/2240 (54.64%) |
| Line-Item Exact Row F1 (Hungarian) | 45.84% |
| Row Count Exact Docs | 81/99 (81.82%) |
| Null Hallucinations | 3/363 (0.83%) |
| Calibration ECE / Brier | 0.14 / 0.14 |
| Latency p50 / p95 | 3538.00 ms / 7208.00 ms |
| Throughput | 0.34 docs/s |
| Silent Errors (valid math, wrong label) | 9 |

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
| `L24` | 19 | 19/19 (100.0%) | 14/19 (73.7%) | 10/19 (52.6%) |
| `L25` | 20 | 20/20 (100.0%) | 15/20 (75.0%) | 11/20 (55.0%) |
| `L26` | 20 | 20/20 (100.0%) | 0/20 (0.0%) | 0/20 (0.0%) |
| `L27` | 20 | 20/20 (100.0%) | 14/20 (70.0%) | 13/20 (65.0%) |
| `L28` | 20 | 20/20 (100.0%) | 16/20 (80.0%) | 12/20 (60.0%) |

### By Input Source (PDF Text vs OCR)

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `ocr` | 49 | 49/49 (100.0%) | 19/49 (38.8%) | 8/49 (16.3%) |
| `pdf_text` | 50 | 50/50 (100.0%) | 40/50 (80.0%) | 38/50 (76.0%) |

### By Noise Tag (Clean vs Scan)

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `clean` | 50 | 50/50 (100.0%) | 40/50 (80.0%) | 38/50 (76.0%) |
| `scan_heavy` | 15 | 15/15 (100.0%) | 7/15 (46.7%) | 1/15 (6.7%) |
| `scan_medium` | 17 | 17/17 (100.0%) | 4/17 (23.5%) | 3/17 (17.6%) |
| `scan_mild` | 17 | 17/17 (100.0%) | 8/17 (47.1%) | 4/17 (23.5%) |

### By Page Count

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `1` | 98 | 98/98 (100.0%) | 58/98 (59.2%) | 46/98 (46.9%) |
| `2+` | 1 | 1/1 (100.0%) | 1/1 (100.0%) | 0/1 (0.0%) |

## Error Taxonomy

| Error Type | Count |
|---|---:|
| `missing_entity` | 60 |
| `row_count_mismatch` | 18 |
| `wrong_value` | 7 |
| `ocr_near_match` | 4 |
| `label_confusion` | 2 |
| `hallucinated_null` | 1 |

## Per-Field Accuracy & PRF

| Field | Exact | Precision | Recall | F1 |
|---|---:|---:|---:|---:|
| `document_type` | 99/99 (100.00%) | 100.00% | 100.00% | 100.00% |
| `supplier_name` | 96/99 (96.97%) | 96.97% | 96.97% | 96.97% |
| `supplier_tax_id` | 98/99 (98.99%) | 98.88% | 98.88% | 98.88% |
| `invoice_number` | 98/99 (98.99%) | 98.99% | 98.99% | 98.99% |
| `invoice_date` | 82/99 (82.83%) | 98.80% | 82.83% | 90.11% |
| `due_date` | 83/99 (83.84%) | 100.00% | 80.72% | 89.33% |
| `currency` | 77/99 (77.78%) | 100.00% | 77.78% | 87.50% |
| `subtotal` | 93/99 (93.94%) | 94.90% | 93.94% | 94.42% |
| `tax_total` | 97/99 (97.98%) | 97.78% | 98.88% | 98.32% |
| `shipping_total` | 96/99 (96.97%) | 100.00% | 94.34% | 97.09% |
| `total` | 96/99 (96.97%) | 98.97% | 96.97% | 97.96% |

## Failed Documents (53/99)

| Doc ID | Layout | Source | Error Code | Header Diffs (gold → pred) | Line Missing/Extra |
|---|---|---|---|---|---|
| `sv2-ood_test-00001-scan` | `L24` | `ocr` | `—` | `invoice_date`: `2026-11-12` → `None` (missing_entity); `due_date`: `2026-11-26` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00002` | `L25` | `pdf_text` | `—` | — | -0 / +12 |
| `sv2-ood_test-00002-scan` | `L25` | `ocr` | `—` | `invoice_date`: `2026-06-29` → `None` (missing_entity); `due_date`: `2026-08-13` → `None` (missing_entity) | -0 / +15 |
| `sv2-ood_test-00003` | `L26` | `pdf_text` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00003-scan` | `L26` | `ocr` | `—` | `invoice_date`: `2025-03-06` → `None` (missing_entity); `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00004-scan` | `L27` | `ocr` | `—` | `invoice_date`: `2025-05-07` → `None` (missing_entity); `due_date`: `2025-05-21` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00006-scan` | `L24` | `ocr` | `—` | `subtotal`: `2575.40` → `2.00` (wrong_value) | -0 / +0 |
| `sv2-ood_test-00008` | `L26` | `pdf_text` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +1 |
| `sv2-ood_test-00008-scan` | `L26` | `ocr` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +1 |
| `sv2-ood_test-00009-scan` | `L27` | `ocr` | `—` | `total`: `3484.06` → `None` (missing_entity) | -0 / +2 |
| `sv2-ood_test-00010-scan` | `L28` | `ocr` | `—` | — | -0 / +0 |
| `sv2-ood_test-00011-scan` | `L24` | `ocr` | `—` | `invoice_date`: `2026-01-08` → `None` (missing_entity); `due_date`: `2026-01-15` → `None` (missing_entity); `shipping_total`: `0.00` → `None` (missing_entity) | -0 / +1 |
| `sv2-ood_test-00012-scan` | `L25` | `ocr` | `—` | `subtotal`: `10060.60` → `10.00` (wrong_value) | -0 / +0 |
| `sv2-ood_test-00013` | `L26` | `pdf_text` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +4 |
| `sv2-ood_test-00013-scan` | `L26` | `ocr` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +5 |
| `sv2-ood_test-00015-scan` | `L28` | `ocr` | `—` | `due_date`: `2025-09-28` → `None` (missing_entity); `tax_total`: `None` → `0.00` (hallucinated_null); `shipping_total`: `0.00` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00016-scan` | `L24` | `ocr` | `—` | — | -0 / +0 |
| `sv2-ood_test-00017-scan` | `L25` | `ocr` | `—` | `invoice_number`: `SI/2025/8856` → `S/2025/8856` (ocr_near_match) | -0 / +0 |
| `sv2-ood_test-00018` | `L26` | `pdf_text` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00018-scan` | `L26` | `ocr` | `—` | `invoice_date`: `2024-03-07` → `None` (missing_entity); `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00020-scan` | `L28` | `ocr` | `—` | `due_date`: `2024-10-19` → `None` (missing_entity); `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00021` | `L24` | `pdf_text` | `—` | — | -0 / +30 |
| `sv2-ood_test-00022-scan` | `L25` | `ocr` | `—` | `supplier_name`: `Wong Fletcher and Brown Ltd.` → `Wong` (wrong_value) | -0 / +0 |
| `sv2-ood_test-00023` | `L26` | `pdf_text` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00023-scan` | `L26` | `ocr` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00024-scan` | `L27` | `ocr` | `—` | `invoice_date`: `2024-10-23` → `None` (missing_entity); `subtotal`: `16662.33` → `16.00` (wrong_value) | -0 / +0 |
| `sv2-ood_test-00027-scan` | `L25` | `ocr` | `—` | — | -0 / +0 |
| `sv2-ood_test-00028` | `L26` | `pdf_text` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +10 |
| `sv2-ood_test-00028-scan` | `L26` | `ocr` | `—` | `invoice_date`: `2026-05-04` → `None` (missing_entity); `due_date`: `2026-07-03` → `None` (missing_entity); `currency`: `USD` → `None` (missing_entity) | -0 / +10 |
| `sv2-ood_test-00029-scan` | `L27` | `ocr` | `—` | `invoice_date`: `2024-08-27` → `None` (missing_entity); `due_date`: `2024-09-03` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00030-scan` | `L28` | `ocr` | `—` | `due_date`: `2026-11-13` → `None` (missing_entity) | -0 / +1 |
| `sv2-ood_test-00031-scan` | `L24` | `ocr` | `—` | — | -0 / +0 |
| `sv2-ood_test-00032-scan` | `L25` | `ocr` | `—` | — | -0 / +0 |
| `sv2-ood_test-00033` | `L26` | `pdf_text` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +2 |
| `sv2-ood_test-00033-scan` | `L26` | `ocr` | `—` | `invoice_date`: `2024-10-14` → `None` (missing_entity); `due_date`: `2024-10-29` → `None` (missing_entity); `currency`: `USD` → `None` (missing_entity); `subtotal`: `10644.68` → `552.29` (wrong_value); `tax_total`: `638.68` → `11283.36` (label_confusion); `total`: `11283.36` → `None` (missing_entity) | -0 / +3 |
| `sv2-ood_test-00035-scan` | `L28` | `ocr` | `—` | `supplier_tax_id`: `US293830271` → `05293830271` (ocr_near_match); `invoice_date`: `2025-09-01` → `2025-10-31` (label_confusion); `due_date`: `2025-10-31` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00036-scan` | `L24` | `ocr` | `—` | `invoice_date`: `2024-07-29` → `None` (missing_entity); `subtotal`: `6403.80` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00037-scan` | `L25` | `ocr` | `—` | `supplier_name`: `Parker Yoder and Lewis` → `Parker Yoderand Lewis` (ocr_near_match); `due_date`: `2025-05-15` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00038` | `L26` | `pdf_text` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +1 |
| `sv2-ood_test-00038-scan` | `L26` | `ocr` | `—` | `invoice_date`: `2024-03-27` → `None` (missing_entity); `currency`: `USD` → `None` (missing_entity) | -0 / +2 |
| `sv2-ood_test-00039-scan` | `L27` | `ocr` | `—` | `subtotal`: `24677.60` → `24.00` (wrong_value); `total`: `26651.81` → `26.00` (wrong_value) | -0 / +0 |
| `sv2-ood_test-00040-scan` | `L28` | `ocr` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00041-scan` | `L24` | `ocr` | `—` | `invoice_date`: `2024-07-03` → `None` (missing_entity); `due_date`: `2024-07-18` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00043` | `L26` | `pdf_text` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +1 |
| `sv2-ood_test-00043-scan` | `L26` | `ocr` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +1 |
| `sv2-ood_test-00044-scan` | `L27` | `ocr` | `—` | `invoice_date`: `2024-02-19` → `None` (missing_entity); `due_date`: `2024-03-20` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00045-scan` | `L28` | `ocr` | `—` | — | -0 / +0 |
| `sv2-ood_test-00046-scan` | `L24` | `ocr` | `—` | `supplier_name`: `Garcia Lopez and Howard Solutions` → `Garcia Lopezand Howard Solutions` (ocr_near_match) | -0 / +0 |
| `sv2-ood_test-00047-scan` | `L25` | `ocr` | `—` | `invoice_date`: `2025-07-20` → `None` (missing_entity); `due_date`: `2025-08-03` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00048` | `L26` | `pdf_text` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00048-scan` | `L26` | `ocr` | `—` | `currency`: `USD` → `None` (missing_entity); `shipping_total`: `0.00` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00049-scan` | `L27` | `ocr` | `—` | — | -0 / +0 |
| `sv2-ood_test-00050-scan` | `L28` | `ocr` | `—` | `invoice_date`: `2025-07-04` → `None` (missing_entity); `due_date`: `2025-07-19` → `None` (missing_entity) | -0 / +0 |
