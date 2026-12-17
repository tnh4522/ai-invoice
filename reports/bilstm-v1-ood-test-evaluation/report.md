# Extraction Evaluation Report — bilstm-crf-v1 (ood_test)

- **Generated:** 2026-12-16T14:16:32+00:00
- **Provider / Model:** `local_ai` / `bilstm-crf-v1`
- **Dataset / Split:** `synth-v2.0-eval` / `ood_test` (n=99)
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
| Schema Pass | 99/99 (100.00%) |
| Business Valid (`Decimal` math) | 54/99 (54.55%) |
| Critical Header All Exact | 51/99 (51.52%) |
| All Scored Fields Exact | 37/99 (37.37%) |
| Entity Micro-F1 / Macro-F1 | 78.54% / 85.20% |
| Header Macro-F1 | 91.02% |
| Line-Cell Accuracy (indexed) | 1294/1820 (71.10%) |
| Line-Item Exact Row F1 (Hungarian) | 56.06% |
| Row Count Exact Docs | 90/99 (90.91%) |
| Null Hallucinations | 7/363 (1.93%) |
| Calibration ECE / Brier | 0.16 / 0.18 |
| Latency p50 / p95 | 481.00 ms / 6495.00 ms |
| Throughput | 0.39 docs/s |
| Silent Errors (valid math, wrong label) | 17 |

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
| `L25` | 20 | 20/20 (100.0%) | 12/20 (60.0%) | 5/20 (25.0%) |
| `L26` | 20 | 20/20 (100.0%) | 0/20 (0.0%) | 0/20 (0.0%) |
| `L27` | 20 | 20/20 (100.0%) | 14/20 (70.0%) | 12/20 (60.0%) |
| `L28` | 20 | 20/20 (100.0%) | 11/20 (55.0%) | 10/20 (50.0%) |

### By Input Source (PDF Text vs OCR)

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `ocr` | 49 | 49/49 (100.0%) | 11/49 (22.4%) | 3/49 (6.1%) |
| `pdf_text` | 50 | 50/50 (100.0%) | 40/50 (80.0%) | 34/50 (68.0%) |

### By Noise Tag (Clean vs Scan)

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `clean` | 50 | 50/50 (100.0%) | 40/50 (80.0%) | 34/50 (68.0%) |
| `scan_heavy` | 15 | 15/15 (100.0%) | 2/15 (13.3%) | 0/15 (0.0%) |
| `scan_medium` | 17 | 17/17 (100.0%) | 2/17 (11.8%) | 1/17 (5.9%) |
| `scan_mild` | 17 | 17/17 (100.0%) | 7/17 (41.2%) | 2/17 (11.8%) |

### By Page Count

| Slice | Total | Schema Pass | Critical Header Exact | All Scored Exact |
|---|---:|---:|---:|---:|
| `1` | 98 | 98/98 (100.0%) | 50/98 (51.0%) | 36/98 (36.7%) |
| `2+` | 1 | 1/1 (100.0%) | 1/1 (100.0%) | 1/1 (100.0%) |

## Error Taxonomy

| Error Type | Count |
|---|---:|
| `missing_entity` | 97 |
| `wrong_value` | 23 |
| `row_count_mismatch` | 9 |
| `label_confusion` | 7 |
| `ocr_near_match` | 5 |
| `hallucinated_null` | 3 |

## Per-Field Accuracy & PRF

| Field | Exact | Precision | Recall | F1 |
|---|---:|---:|---:|---:|
| `document_type` | 99/99 (100.00%) | 100.00% | 100.00% | 100.00% |
| `supplier_name` | 91/99 (91.92%) | 93.81% | 91.92% | 92.86% |
| `supplier_tax_id` | 73/99 (73.74%) | 98.44% | 70.79% | 82.35% |
| `invoice_number` | 78/99 (78.79%) | 82.98% | 78.79% | 80.83% |
| `invoice_date` | 82/99 (82.83%) | 100.00% | 82.83% | 90.61% |
| `due_date` | 82/99 (82.83%) | 100.00% | 79.52% | 88.59% |
| `currency` | 77/99 (77.78%) | 100.00% | 77.78% | 87.50% |
| `subtotal` | 91/99 (91.92%) | 93.81% | 91.92% | 92.86% |
| `tax_total` | 92/99 (92.93%) | 95.40% | 93.26% | 94.32% |
| `shipping_total` | 94/99 (94.95%) | 94.34% | 94.34% | 94.34% |
| `total` | 95/99 (95.96%) | 97.94% | 95.96% | 96.94% |

## Failed Documents (62/99)

| Doc ID | Layout | Source | Error Code | Header Diffs (gold → pred) | Line Missing/Extra |
|---|---|---|---|---|---|
| `sv2-ood_test-00001-scan` | `L24` | `ocr` | `—` | `invoice_date`: `2026-11-12` → `None` (missing_entity); `due_date`: `2026-11-26` → `None` (missing_entity) | -0 / +2 |
| `sv2-ood_test-00002-scan` | `L25` | `ocr` | `—` | `supplier_name`: `Dominguez Kelly and Gomez` → `None` (missing_entity); `supplier_tax_id`: `US688896450` → `None` (missing_entity); `invoice_date`: `2026-06-29` → `None` (missing_entity); `due_date`: `2026-08-13` → `None` (missing_entity) | -0 / +5 |
| `sv2-ood_test-00003` | `L26` | `pdf_text` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00003-scan` | `L26` | `ocr` | `—` | `invoice_number`: `BL/2026/1812` → `WV98880` (wrong_value); `invoice_date`: `2025-03-06` → `None` (missing_entity); `currency`: `USD` → `None` (missing_entity); `subtotal`: `2737.74` → `None` (missing_entity); `tax_total`: `273.77` → `2737.74` (label_confusion) | -0 / +0 |
| `sv2-ood_test-00004-scan` | `L27` | `ocr` | `—` | `invoice_number`: `B-132547` → `DE67150` (wrong_value); `invoice_date`: `2025-05-07` → `None` (missing_entity); `due_date`: `2025-05-21` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00005-scan` | `L28` | `ocr` | `—` | `invoice_number`: `008814-J` → `89853` (wrong_value) | -0 / +0 |
| `sv2-ood_test-00006-scan` | `L24` | `ocr` | `—` | `subtotal`: `2575.40` → `2.00` (wrong_value) | -0 / +0 |
| `sv2-ood_test-00007` | `L25` | `pdf_text` | `—` | `supplier_tax_id`: `US126727594` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00007-scan` | `L25` | `ocr` | `—` | `supplier_tax_id`: `US126727594` → `None` (missing_entity); `tax_total`: `1685.35` → `5211299.00` (wrong_value); `shipping_total`: `None` → `1685.35` (hallucinated_null) | -0 / +0 |
| `sv2-ood_test-00008` | `L26` | `pdf_text` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00008-scan` | `L26` | `ocr` | `—` | `invoice_number`: `009233-C` → `None` (missing_entity); `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00009-scan` | `L27` | `ocr` | `—` | `invoice_number`: `FX/2026/0260` → `05-Aug-2025` (wrong_value); `due_date`: `2025-08-05` → `None` (missing_entity); `total`: `3484.06` → `3829.00` (wrong_value) | -0 / +3 |
| `sv2-ood_test-00010-scan` | `L28` | `ocr` | `—` | — | -0 / +0 |
| `sv2-ood_test-00011-scan` | `L24` | `ocr` | `—` | `invoice_date`: `2026-01-08` → `None` (missing_entity); `due_date`: `2026-01-15` → `None` (missing_entity); `tax_total`: `1327.28` → `None` (missing_entity); `shipping_total`: `0.00` → `None` (missing_entity) | -0 / +2 |
| `sv2-ood_test-00012-scan` | `L25` | `ocr` | `—` | `subtotal`: `10060.60` → `10.00` (wrong_value) | -0 / +0 |
| `sv2-ood_test-00013` | `L26` | `pdf_text` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00013-scan` | `L26` | `ocr` | `—` | `supplier_tax_id`: `76-3507091` → `None` (missing_entity); `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00014-scan` | `L27` | `ocr` | `—` | `supplier_tax_id`: `US579529861` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00015-scan` | `L28` | `ocr` | `—` | `invoice_number`: `RC/2026/3385` → `67150` (wrong_value); `due_date`: `2025-09-28` → `None` (missing_entity); `subtotal`: `3259.30` → `0.00` (label_confusion); `tax_total`: `None` → `3259.30` (hallucinated_null); `shipping_total`: `0.00` → `3259.30` (label_confusion); `total`: `3259.30` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00016-scan` | `L24` | `ocr` | `—` | `supplier_tax_id`: `44-5118373` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00017-scan` | `L25` | `ocr` | `—` | `supplier_name`: `Miller Inc` → `Wilkerson-Pierce Ltd.` (wrong_value); `supplier_tax_id`: `EIN-480-8202` → `None` (missing_entity); `invoice_number`: `SI/2025/8856` → `S/2025/8856` (ocr_near_match) | -0 / +0 |
| `sv2-ood_test-00018` | `L26` | `pdf_text` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00018-scan` | `L26` | `ocr` | `—` | `invoice_date`: `2024-03-07` → `None` (missing_entity); `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00020-scan` | `L28` | `ocr` | `—` | `due_date`: `2024-10-19` → `None` (missing_entity); `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00022-scan` | `L25` | `ocr` | `—` | `supplier_name`: `Wong Fletcher and Brown Ltd.` → `Wong Fletcherand Brown Ltd.` (ocr_near_match); `supplier_tax_id`: `VAT-54569C` → `None` (missing_entity); `invoice_number`: `RC/2024/5615` → `VAT-54569C` (label_confusion) | -0 / +0 |
| `sv2-ood_test-00023` | `L26` | `pdf_text` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00023-scan` | `L26` | `ocr` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00024-scan` | `L27` | `ocr` | `—` | `invoice_number`: `INV500134-5` → `None` (missing_entity); `invoice_date`: `2024-10-23` → `None` (missing_entity); `subtotal`: `16662.33` → `16.00` (wrong_value) | -0 / +1 |
| `sv2-ood_test-00025-scan` | `L28` | `ocr` | `—` | `invoice_number`: `INV-2024-54210` → `19087` (wrong_value) | -0 / +0 |
| `sv2-ood_test-00027` | `L25` | `pdf_text` | `—` | `supplier_tax_id`: `US783840475` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00027-scan` | `L25` | `ocr` | `—` | `supplier_tax_id`: `US783840475` → `None` (missing_entity); `invoice_number`: `INV184077-1` → `US783840475` (label_confusion); `tax_total`: `0.00` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00028` | `L26` | `pdf_text` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00028-scan` | `L26` | `ocr` | `—` | `invoice_date`: `2026-05-04` → `None` (missing_entity); `due_date`: `2026-07-03` → `None` (missing_entity); `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00029-scan` | `L27` | `ocr` | `—` | `invoice_number`: `INV394914-3` → `NV09072` (wrong_value); `invoice_date`: `2024-08-27` → `None` (missing_entity); `due_date`: `2024-09-03` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00030-scan` | `L28` | `ocr` | `—` | `invoice_number`: `0106328` → `None` (missing_entity); `due_date`: `2026-11-13` → `None` (missing_entity) | -0 / +1 |
| `sv2-ood_test-00031` | `L24` | `pdf_text` | `—` | `supplier_tax_id`: `US369615018` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00031-scan` | `L24` | `ocr` | `—` | `supplier_tax_id`: `US369615018` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00032-scan` | `L25` | `ocr` | `—` | `supplier_tax_id`: `TIN265225` → `None` (missing_entity); `invoice_number`: `RC/2025/5297` → `OH07916` (wrong_value) | -0 / +0 |
| `sv2-ood_test-00033` | `L26` | `pdf_text` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00033-scan` | `L26` | `ocr` | `—` | `supplier_tax_id`: `US126727594` → `None` (missing_entity); `invoice_number`: `AR/2026/8571` → `ND26361` (wrong_value); `invoice_date`: `2024-10-14` → `None` (missing_entity); `due_date`: `2024-10-29` → `None` (missing_entity); `currency`: `USD` → `None` (missing_entity); `subtotal`: `10644.68` → `638.68` (label_confusion); `tax_total`: `638.68` → `11283.36` (label_confusion); `total`: `11283.36` → `None` (missing_entity) | -0 / +2 |
| `sv2-ood_test-00035-scan` | `L28` | `ocr` | `—` | `supplier_name`: `Hayes-Weber Services` → `Hayes-Weber Services 29926 Ray Ramp, West Jessica,` (wrong_value); `supplier_tax_id`: `US293830271` → `05293830271` (ocr_near_match); `invoice_number`: `INV-2025-08775` → `34873` (wrong_value); `invoice_date`: `2025-09-01` → `None` (missing_entity); `due_date`: `2025-10-31` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00036-scan` | `L24` | `ocr` | `—` | `supplier_tax_id`: `EIN-214-8874` → `None` (missing_entity); `invoice_number`: `20250120-927` → `EIN-124-9195` (wrong_value); `invoice_date`: `2024-07-29` → `None` (missing_entity); `subtotal`: `6403.80` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00037` | `L25` | `pdf_text` | `—` | `supplier_tax_id`: `37-7861660` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00037-scan` | `L25` | `ocr` | `—` | `supplier_name`: `Parker Yoder and Lewis` → `Parker Yoderand Lewis` (ocr_near_match); `supplier_tax_id`: `37-7861660` → `None` (missing_entity); `due_date`: `2025-05-15` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00038` | `L26` | `pdf_text` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00038-scan` | `L26` | `ocr` | `—` | `supplier_tax_id`: `EIN-598-7267` → `None` (missing_entity); `invoice_date`: `2024-03-27` → `None` (missing_entity); `currency`: `USD` → `None` (missing_entity) | -0 / +1 |
| `sv2-ood_test-00039-scan` | `L27` | `ocr` | `—` | `supplier_tax_id`: `US369615018` → `None` (missing_entity); `invoice_number`: `20250313-845` → `None` (missing_entity); `subtotal`: `24677.60` → `24.00` (wrong_value); `total`: `26651.81` → `26.00` (wrong_value) | -0 / +0 |
| `sv2-ood_test-00040-scan` | `L28` | `ocr` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00041-scan` | `L24` | `ocr` | `—` | `supplier_tax_id`: `42-7449292` → `None` (missing_entity); `invoice_date`: `2024-07-03` → `None` (missing_entity); `due_date`: `2024-07-18` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00042` | `L25` | `pdf_text` | `—` | `supplier_tax_id`: `US650298240` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00042-scan` | `L25` | `ocr` | `—` | `supplier_name`: `Barber Group` → `None` (missing_entity); `supplier_tax_id`: `US650298240` → `None` (missing_entity); `invoice_number`: `C-124142` → `TIN697442` (wrong_value) | -0 / +0 |
| `sv2-ood_test-00043` | `L26` | `pdf_text` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00043-scan` | `L26` | `ocr` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00044-scan` | `L27` | `ocr` | `—` | `supplier_tax_id`: `EIN-524-8237` → `None` (missing_entity); `invoice_date`: `2024-02-19` → `None` (missing_entity); `due_date`: `2024-03-20` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00045-scan` | `L28` | `ocr` | `—` | `invoice_number`: `20250926-165` → `None` (missing_entity) | -0 / +1 |
| `sv2-ood_test-00046-scan` | `L24` | `ocr` | `—` | `supplier_name`: `Garcia Lopez and Howard Solutions` → `Garcia Lopezand Howard Solutions` (ocr_near_match) | -0 / +0 |
| `sv2-ood_test-00047` | `L25` | `pdf_text` | `—` | `supplier_tax_id`: `TIN846851` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00047-scan` | `L25` | `ocr` | `—` | `supplier_name`: `Clark Inc Ltd.` → `Clark Inc Ltd. 951 Barrera Vista.West Kimton, CA51035` (wrong_value); `supplier_tax_id`: `TIN846851` → `None` (missing_entity); `invoice_number`: `20250325-858` → `EIN-139-1709` (wrong_value); `invoice_date`: `2025-07-20` → `None` (missing_entity); `due_date`: `2025-08-03` → `None` (missing_entity); `tax_total`: `939.59` → `None` (missing_entity); `shipping_total`: `None` → `939.59` (hallucinated_null) | -0 / +0 |
| `sv2-ood_test-00048` | `L26` | `pdf_text` | `—` | `currency`: `USD` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00048-scan` | `L26` | `ocr` | `—` | `currency`: `USD` → `None` (missing_entity); `shipping_total`: `0.00` → `None` (missing_entity) | -0 / +0 |
| `sv2-ood_test-00049-scan` | `L27` | `ocr` | `—` | — | -0 / +0 |
| `sv2-ood_test-00050-scan` | `L28` | `ocr` | `—` | `invoice_date`: `2025-07-04` → `None` (missing_entity); `due_date`: `2025-07-19` → `None` (missing_entity) | -0 / +0 |
