# Model Comparison & Ablation Report

| Run | Model | Provider | Split | OCR | Schema Pass | Business Valid | Critical Header | All Scored | Macro-F1 | Line-Cell Acc | Null Halluc. | ECE | Latency p50 | Notes |
|---|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| `gemini-dev-v1-part4` | `gemini-4-hydrogen` | `gemini` | `dev` | `—` | 68.89% (31/45) | 66.67% | 68.89% | 66.67% (30/45) | — | 67.26% | 0/82 | — | 8160.00 ms | partial (38/45); errors: timeout=4, http_503=2, http_429=1 |
| `bilstm-v1-dev-auto` | `bilstm-crf-v1` | `local_ai` | `dev` | `auto` | 100.00% (45/45) | 80.00% | 82.22% | 62.22% (28/45) | 98.80% | 98.37% | 0/104 | 0.05 | 41.00 ms | offline, $0 |
| `bilstm-v1-dev-int8` | `bilstm-crf-v1` | `local_ai` | `dev` | `auto` | 100.00% (45/45) | 80.00% | 82.22% | 62.22% (28/45) | 98.80% | 98.37% | 0/104 | 0.05 | 68.00 ms | offline, $0 |
| `bilstm-v1-dev-geom` | `bilstm-crf-v1` | `local_ai` | `dev` | `auto` | 100.00% (45/45) | 80.00% | 82.22% | 62.22% (28/45) | 98.01% | 95.29% | 1/104 | 0.05 | 40.00 ms | offline, $0 |
| `bilstm-v1-dev-ocr` | `bilstm-crf-v1` | `local_ai` | `dev` | `force` | 100.00% (45/45) | 64.44% | 86.67% | 40.00% (18/45) | 98.14% | 95.26% | 0/104 | 0.05 | 4346.00 ms | offline, $0 |
| `lilt-v1-dev-int8` | `lilt-roberta-en-v1` | `local_ai` | `dev` | `auto` | 100.00% (45/45) | 88.89% | 51.11% | 48.89% (22/45) | 91.79% | 84.74% | 7/104 | 0.10 | 247.00 ms | offline, $0 |
| `lilt-v1-dev-geom` | `lilt-roberta-en-v1` | `local_ai` | `dev` | `auto` | 100.00% (45/45) | 86.67% | 73.33% | 73.33% (33/45) | 98.55% | 99.70% | 0/104 | 0.01 | 252.00 ms | offline, $0 |
| `lilt-v1-dev-ocr` | `lilt-roberta-en-v1` | `local_ai` | `dev` | `force` | 100.00% (45/45) | 62.22% | 71.11% | 40.00% (18/45) | 97.54% | 96.15% | 0/104 | 0.02 | 4392.00 ms | offline, $0 |
| `lilt-v1-dev-auto` | `lilt-roberta-en-v1` | `local_ai` | `dev` | `auto` | 100.00% (45/45) | 86.67% | 73.33% | 73.33% (33/45) | 98.55% | 99.70% | 0/104 | 0.01 | 293.00 ms | offline, $0 |
| `bilstm-v1-test-auto` | `bilstm-crf-v1` | `local_ai` | `test` | `auto` | 100.00% (15/15) | 40.00% | 60.00% | 33.33% (5/15) | 88.66% | 64.00% | 2/33 | 0.12 | 39.00 ms | offline, $0 |
| `lilt-v1-test-auto` | `lilt-roberta-en-v1` | `local_ai` | `test` | `auto` | 100.00% (15/15) | 100.00% | 93.33% | 86.67% (13/15) | 99.31% | 99.11% | 0/33 | 0.01 | 303.00 ms | offline, $0 |
| `lilt-v1-test-ocr` | `lilt-roberta-en-v1` | `local_ai` | `test` | `force` | 100.00% (15/15) | 93.33% | 93.33% | 46.67% (7/15) | 98.40% | 96.00% | 0/33 | 0.03 | 6639.00 ms | offline, $0 |
| `bilstm-v1-ood-test` | `bilstm-crf-v1` | `local_ai` | `ood_test` | `auto` | 100.00% (99/99) | 54.55% | 51.52% | 37.37% (37/99) | 85.20% | 71.10% | 7/363 | 0.16 | 481.00 ms | offline, $0 |
| `lilt-v1-ood-test` | `lilt-roberta-en-v1` | `local_ai` | `ood_test` | `auto` | 100.00% (99/99) | 55.56% | 59.60% | 46.46% (46/99) | 87.32% | 54.64% | 3/363 | 0.14 | 3538.00 ms | offline, $0 |

## Pairwise Delta (dev): `lilt-roberta-en-v1` (auto) vs `gemini-4-hydrogen` (—)

- **Improved documents (10):** dev-010, dev-032, dev-033, dev-035, dev-037, dev-039, dev-040, dev-041, dev-042, dev-044
- **Regressed documents (7):** dev-007, dev-009, dev-016, dev-018, dev-022, dev-025, dev-027
