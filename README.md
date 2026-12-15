# AI Invoice Intake & Review

A locally runnable demo for purchase invoice intake (PDF, PNG, JPEG), structured AI extraction (default simulated `fixture` provider or live Gemini Developer API over REST), `Decimal`-based business rule validation, revision-aware human review/editing with an audit trail, two-layer deduplication, and idempotent local ERP draft export.

## Scope & Current Limitations

- **Inputs:** PDF (`<= 10 pages`), PNG, JPEG (`<= 20,000,000` pixels), up to `10 MiB`. Validated by magic bytes and real binary decoding (never trusting client file extensions or `Content-Type` headers).
- **MVP Documents:** Positive purchase invoices (`document_type = "invoice"`) in `USD`. Credit notes, negative amounts, multiple currencies (such as VND), invoice-level discounts, multiple tax rates per line item, and rounding modes other than `ROUND_HALF_UP` are not yet supported.
- **AI Extraction** defaults to `fixture` (offline, with intentional defects to exercise the review workflow). `gemini` mode calls REST `generateContent` when an API key and `GEMINI_MODEL` are configured. The app never falls back silently to `fixture` when Gemini fails.
- **Destination:** Local mock ERP drafts (`erp_drafts` table in SQLite); no external ERP integration, email/Drive ingestion, multi-user RBAC, or background worker queue yet.
- **Evaluation:** A 60-document fully synthetic dataset (`52 PDF + 8 PNG`, 4 layout groups: `classic`, `banded`, `compact` for `dev`; held-out `receipt` layout and separate suppliers for `test`). `fixture` results test the scorer and defect detection, **not** real AI model accuracy.

## Directory Structure

- `invoice_intake/schema.py` — Pydantic data contract with `strict=True`, `extra="forbid"`, and `gemini_response_schema()`.
- `invoice_intake/validation.py` — Business rules, `Decimal` (`ROUND_HALF_UP`) arithmetic, and `business_key` calculation.
- `invoice_intake/provider.py` — `FixtureProvider` and `GeminiProvider` (HTTPS REST, up to 3 attempts per file on timeouts, transport errors, transient 429s, or 5xx; stops immediately on daily quota exhaustion).
- `invoice_intake/store.py` — SQLite persistence (`documents`, `extraction_runs`, `audit_log`, `erp_drafts`), short `BEGIN IMMEDIATE` transactions, `expected_revision` concurrency checks, `recover`, and idempotent export.
- `invoice_intake/api.py` — FastAPI endpoints (`/api/documents...`, `/api/erp-drafts`, `/docs`) and static UI serving.
- `static/` — English review web UI (`index.html`, `styles.css`, `app.js`).
- `invoice_intake/dataset.py` — Generator for the 60 synthetic dataset documents (`dataset/`) and 3 demo samples (`demo/`).
- `invoice_intake/run_batch.py` — Standalone batch extraction CLI independent of the web UI (never overwrites existing output files).
- `invoice_intake/evaluate.py` — Scorer comparing raw predictions against gold labels (never excluding failed extractions from the denominator).
- `tests/` — Python tests with `unittest`, `FastAPI TestClient`, and `httpx.MockTransport`. Playwright browser tests live in `tests/e2e/`.
- `reports/` — Evaluation reports and `reports/verification.json`.

## Setup and Running Locally

The reference environment uses Python 3.14.5. Browser tests use Node.js 24 and npm. Python and Playwright dependency versions are pinned in [constraints.txt](constraints.txt) and [package-lock.json](package-lock.json).

### Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -c constraints.txt
.\.venv\Scripts\python.exe -m invoice_intake
```

Open `http://127.0.0.1:8000` in your browser (interactive API docs at `http://127.0.0.1:8000/docs`).

### macOS / Linux

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -c constraints.txt
.venv/bin/python -m invoice_intake
```

### Optional Gemini REST API Configuration

Set these environment variables before running a batch or selecting the `gemini` provider (choose a model that supports PDF/image input and structured JSON output):

```powershell
$env:GEMINI_API_KEY = "your-api-key"
$env:GEMINI_MODEL = "your-compatible-gemini-model"
```

Both the web app and `run_batch` load Gemini settings from `.env` in the repository root, with process environment variables taking precedence. For numbered keys such as `GEMINI_API_KEY_1` and `GEMINI_API_KEY_2`, set `GEMINI_KEY_INDEX=2` to select the second key and restart the server. In `run_batch`, pass `--key-index 2` to select a key for that run only. When no index is selected, the app checks `GEMINI_API_KEY` first and falls back to `GEMINI_API_KEY_1`. Selecting an unconfigured slot fails fast with a missing-key error. See [.env.example](.env.example).

Each run uses a single key. Keys belonging to the same project share quota. When resuming, `run_batch` respects any retry window returned by Google on the prior run, even if you switch keys. The application does not automatically rotate keys. See [Gemini Rate Limits](https://ai.google.dev/gemini-api/docs/rate-limits).

## Review and Editing

In the **Source Evidence** section, adjust page numbers to match the source document, enter an audit reason, and click **Save Review**. Each page number must be an integer between 1 and the document's page count. The audit log records both before and after states. After saving an edit, you must re-check the source verification box before approving.

If two reviewers edit the same revision concurrently, the second save sees a revision conflict dialog showing differing values, allowing them to keep selected edits and apply them to the form for review before saving again. Line items and evidence lists are selected as whole lists. When switching documents or filters with unsaved edits, click **Cancel** in the discard confirmation dialog to keep editing your current draft.

`POST /api/documents/{id}/approve` requires the current `expected_revision` and an explicit boolean `confirmed`. For example, at revision 4:

```json
{"expected_revision": 4, "confirmed": true}
```

Missing `confirmed` or passing a non-boolean value returns HTTP 422. Passing `false` returns HTTP 400 with `confirmation_required`. Passing `true` while blocking validation errors remain returns HTTP 409.

## Testing and Evaluation

### Offline and Browser Testing

From the repository root, after installing Python dependencies above, run the following commands in PowerShell:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node --check static/app.js
npm ci
npx playwright install chromium
.\.venv\Scripts\python.exe tests/run_e2e.py
```

On macOS/Linux, replace `.\.venv\Scripts\python.exe` with `.venv/bin/python`. On newer Ubuntu versions, run `npx playwright install --with-deps chromium` to install system libraries too.

To run only the $0.01 discrepancy workflow test, execute `.\.venv\Scripts\python.exe tests/run_e2e.py demo-007.spec.js`. Each run starts FastAPI on an isolated localhost port using the `fixture` provider and temporary SQLite/upload directories, then cleans up on exit. This spec covers edit reasons, preserving original AI totals, idempotent ERP draft IDs across repeated exports, and re-uploading identical bytes under a new filename.

The remaining specs verify the `demo-001` PNG approval flow, the `demo-011` wrong-supplier correction flow, fixture and Gemini evaluation report viewing, out-of-bounds evidence page correction, and two-tab revision conflict resolution. View local test reports with `npx playwright show-report`. [GitHub Actions](.github/workflows/ci.yml) runs these checks on push and pull requests, uploading Playwright reports (and failure screenshots/traces) for 14 days per commit.

### Extraction Scoring

Run a simulated fixture batch and score it on the `test` split (15 `receipt`-layout documents):

```powershell
.\.venv\Scripts\python.exe -m invoice_intake.run_batch --provider fixture --split test --output reports/my-fixture-predictions.json
.\.venv\Scripts\python.exe -m invoice_intake.evaluate --predictions reports/my-fixture-predictions.json --split test --simulated --output reports/my-fixture-evaluation.json
```

### Gemini Evaluation

The default prompt is `invoice-extraction-v1.0`. See the [cumulative part-3 evaluation report](reports/gemini-dev-v1-part3-evaluation.json) and [part-4 evaluation report](reports/gemini-dev-v1-part4-evaluation.json). When Google returns a daily-quota retry delay, `--resume-from` checks that timestamp before sending any API request and displays the retry time in local time if waiting is still required.

To test row-count verification against printed invoice lines, run `--prompt-version invoice-extraction-v1.1` on a separate dev run with a new output filename. Compare against `v1.0` on the same documents—especially the omitted line item in `dev-010`. Only select a prompt version for `test` after comparing dev results.

Use a project confirmed to be on the Free tier in Google AI Studio. Your project's billing plan determines actual request charges; the evaluator's rate flags only compute post-run report estimates. See [Billing docs](https://aistudio.google.dev/docs/billing) · [Model pricing](https://aistudio.google.dev/docs/pricing).

Run step by step in PowerShell. The first command sends one synthetic image (`dev-001.png`) so you can verify `schema_ok`, `business_valid`, the returned model, and `errors` before running the full dev split. Save raw predictions under `data/benchmark/` and evaluation reports under `reports/` to inspect them in the **Evaluation Reports** UI tab.

```powershell
.\.venv\Scripts\python.exe -m invoice_intake.run_batch --provider gemini --split dev --limit 1 --output data/benchmark/check.json
.\.venv\Scripts\python.exe -m invoice_intake.run_batch --provider gemini --split dev --output data/benchmark/dev-a.json
.\.venv\Scripts\python.exe -m invoice_intake.evaluate --predictions data/benchmark/dev-a.json --split dev --rates-usd-per-million 0 0 0 --output reports/dev-a-evaluation.json
```

If daily quota is exhausted, the batch stops and saves completed rows. Once quota resets, pass `--resume-from` with the latest predictions file and a new output filename—for example, resuming after `dev-a.json` and scoring the accumulated file once:

```powershell
.\.venv\Scripts\python.exe -m invoice_intake.run_batch --provider gemini --split dev --resume-from data/benchmark/dev-a.json --output data/benchmark/dev-b.json
.\.venv\Scripts\python.exe -m invoice_intake.evaluate --predictions data/benchmark/dev-b.json --split dev --rates-usd-per-million 0 0 0 --output reports/dev-b-evaluation.json
```

Resuming verifies the dataset version, per-file SHA-256 checksums, requested model, prompt, and schema. Always re-select the appropriate key slot and choose a new output file to preserve run history.

- The batch stops and saves partial results on HTTP 401, 403, 404, or 429, or when 3 consecutive documents fail after retries due to connection errors, timeouts, or HTTP 5xx responses.
- `--resume-from` only retries unattempted files or rows with those transient/quota failures, even if they occurred mid-run, accumulating attempt counts, latency, and recorded token usage. Schema-invalid or business-invalid outputs are preserved for scoring.
- A Gemini batch exits with code 1 if any selected files remain unattempted or failed extraction. Partial files can still be scored; dev reports keep all 45 dev documents in the denominator. Only switch to `--split test` with dedicated output filenames once dev tuning and configuration are locked.

The three rate arguments specify USD per million tokens in order: uncached input, output (including thinking tokens), and cached input. For Free tier runs, pass `0 0 0`. Reports track `attempts_without_full_usage`. When rates are non-zero and usage metadata is missing, estimated cost is omitted (`null`). Only pass `--billed-usd` when reconciled directly against billing for that exact run, including retries. Per-invoice cost divides total cost by attempted documents. See [generateContent & usageMetadata](https://aistudio.google.dev/api-reference/generate-content).
