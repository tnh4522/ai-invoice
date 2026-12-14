# AI Invoice Intake & Review

Bản demo chạy cục bộ tiếp nhận hóa đơn mua hàng (PDF, PNG, JPEG), trích xuất có cấu trúc (mô phỏng mặc định bằng `fixture` hoặc gọi Gemini Developer API qua REST), kiểm tra quy tắc nghiệp vụ bằng `Decimal`, hỗ trợ người duyệt đối chiếu/chỉnh sửa có phiên bản và audit, chống trùng hai lớp và xuất bản nháp ERP cục bộ idempotent.

## Phạm vi & Giới hạn hiện tại

- **Đầu vào:** PDF (`<= 10 trang`), PNG, JPEG (`<= 20,000,000` pixel), tối đa `10 MiB`. Xác thực theo magic bytes và decode thực tế (không tin phần mở rộng hay `Content-Type` từ client).
- **Chứng từ MVP:** Hóa đơn mua hàng dương (`document_type = "invoice"`), đơn vị tiền tệ `USD`. Chưa hỗ trợ credit note, số âm, đa tiền tệ (như VND), chiết khấu toàn hóa đơn, nhiều mức thuế trên dòng hàng hoặc làm tròn khác `ROUND_HALF_UP`.
- **Trích xuất AI:** Mặc định dùng `fixture` (offline, có lỗi cố ý để kiểm thử quy trình). Chế độ `gemini` gọi REST `generateContent` khi cấu hình `GEMINI_API_KEY` và `GEMINI_MODEL`. Không tự động fallback sang `fixture` khi Gemini lỗi.
- **Đích đến:** Bản nháp ERP mô phỏng cục bộ (`erp_drafts` trong SQLite); chưa tích hợp ERP bên ngoài, email/Drive, phân quyền đa người dùng hay hàng đợi xử lý nền.
- **Đánh giá:** Bộ 60 chứng từ hoàn toàn giả lập (`52 PDF + 8 PNG`, 4 nhóm layout: `classic`, `banded`, `compact` cho `dev`; `receipt` và nhà cung cấp tách biệt cho `test`). Kết quả `fixture` là kiểm thử bộ chấm điểm, **không** đại diện cho độ chính xác của mô hình AI thật.

## Cấu trúc thư mục

- `invoice_intake/schema.py` — Hợp đồng dữ liệu Pydantic `strict=True`, `extra="forbid"` và `gemini_response_schema()`.
- `invoice_intake/validation.py` — Quy tắc nghiệp vụ, tính toán `Decimal` (`ROUND_HALF_UP`) và tính `business_key`.
- `invoice_intake/provider.py` — `FixtureProvider` và `GeminiProvider` (REST HTTPS, retry 3 lần cho timeout/transport/429/5xx, không retry HTTP 400).
- `invoice_intake/store.py` — SQLite (`documents`, `extraction_runs`, `audit_log`, `erp_drafts`), transaction ngắn `BEGIN IMMEDIATE`, `expected_revision`, `recover`, idempotent export.
- `invoice_intake/api.py` — FastAPI endpoints (`/api/documents...`, `/api/erp-drafts`, `/docs`) và static UI.
- `static/` — Giao diện duyệt tiếng Việt (`index.html`, `styles.css`, `app.js`).
- `invoice_intake/dataset.py` — Trình sinh 60 chứng từ giả lập (`dataset/`) và 3 mẫu demo (`demo/`).
- `invoice_intake/run_batch.py` — Chạy trích xuất batch độc lập với UI (không ghi đè file cũ).
- `invoice_intake/evaluate.py` — Bộ chấm điểm raw predictions với gold labels (không loại lỗi khỏi mẫu số).
- `tests/` — Kiểm thử Python với `unittest`, `FastAPI TestClient` và `httpx.MockTransport`. Các ca Playwright nằm trong `tests/e2e/`.
- `reports/` — Báo cáo đánh giá và `reports/verification.json`.

## Cài đặt và chạy cục bộ

Môi trường tham chiếu dùng Python 3.14.5. Bộ kiểm thử trình duyệt dùng Node.js 24 và npm. Các phiên bản thư viện Python và Playwright được cố định trong [constraints.txt](constraints.txt) và [package-lock.json](package-lock.json).

### Windows PowerShell

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt -c constraints.txt
.\.venv\Scripts\python.exe -m invoice_intake
```

Mở trình duyệt tại `http://127.0.0.1:8000` (tài liệu API tương tác tại `http://127.0.0.1:8000/docs`).

### macOS / Linux

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt -c constraints.txt
.venv/bin/python -m invoice_intake
```

### Tùy chọn cấu hình Gemini REST API

Cấu hình các biến môi trường trước khi chạy batch hoặc chọn provider `gemini` (chọn model hỗ trợ đầu vào PDF/ảnh và JSON structured output):

```powershell
$env:GEMINI_API_KEY = "your-api-key"
$env:GEMINI_MODEL = "your-compatible-gemini-model"
```

Riêng lệnh `run_batch --provider gemini` có thể đọc hai dòng `GEMINI_API_KEY=...` và `GEMINI_MODEL=...` từ `.env` tại thư mục gốc. Biến môi trường được ưu tiên. Với web app, đặt hai biến môi trường trước khi mở máy chủ. Xem [.env.example](.env.example).

## Duyệt và chỉnh sửa

Trong mục **Trích dẫn từ chứng từ gốc**, chỉnh số trang theo bản gốc, nhập lý do và chọn **Lưu chỉnh sửa**. Mỗi số trang phải là số nguyên từ 1 đến số trang của chứng từ. Lịch sử Audit ghi giá trị trước và sau khi sửa. Sau khi lưu, cần xác nhận lại việc đối chiếu trước khi duyệt.

Nếu hai người lưu cùng một phiên bản, người lưu sau có thể xem các giá trị khác nhau, chọn phần muốn giữ và áp dụng vào biểu mẫu để kiểm tra trước khi lưu lại. Dòng hàng và trích dẫn được chọn theo từng danh sách. Khi đổi chứng từ, chọn **Hủy** trong hộp thoại bỏ chỉnh sửa để tiếp tục làm việc trên bản đang nhập.

API `POST /api/documents/{id}/approve` yêu cầu `expected_revision` hiện hành và `confirmed` là boolean. Ví dụ sau dùng phiên bản 4.

```json
{"expected_revision": 4, "confirmed": true}
```

Thiếu `confirmed` hoặc sai kiểu trả HTTP 422. Giá trị `false` trả HTTP 400 với mã `confirmation_required`. Khi đã xác nhận mà chứng từ còn lỗi chặn, API trả HTTP 409.

## Kiểm thử và Đánh giá

### Kiểm thử offline và trên trình duyệt

Từ thư mục gốc, sau bước cài Python ở trên, chạy các lệnh sau trong PowerShell.

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
node --check static/app.js
npm ci
npx playwright install chromium
.\.venv\Scripts\python.exe tests/run_e2e.py
```

Trên macOS/Linux, dùng `.venv/bin/python` thay cho `.\.venv\Scripts\python.exe`. Trên Ubuntu mới, dùng `npx playwright install --with-deps chromium` để cài cả thư viện hệ thống.

Để chạy riêng ca chênh lệch 0,01 USD, dùng `.\.venv\Scripts\python.exe tests/run_e2e.py demo-007.spec.js`. Mỗi lần chạy, script khởi động FastAPI trên cổng localhost riêng, dùng provider `fixture`, SQLite và uploads trong thư mục tạm, rồi dọn dữ liệu khi kết thúc. Ca này kiểm tra cả lý do chỉnh sửa, tổng tiền AI gốc, mã bản nháp sau hai lần xuất và tải lại cùng nội dung dưới tên khác.

Các ca còn lại kiểm tra hóa đơn PNG `demo-001`, trường hợp nhầm nhà cung cấp `demo-011`, báo cáo fixture, sửa trang trích dẫn và xung đột khi lưu từ hai tab. Mở kết quả cục bộ bằng `npx playwright show-report`. [GitHub Actions](.github/workflows/ci.yml) chạy các bước kiểm tra khi push hoặc mở pull request. Mỗi lượt chạy lưu báo cáo Playwright theo commit trong 14 ngày, kèm ảnh và trace cho ca thất bại.

### Chấm điểm trích xuất

Chạy batch mô phỏng và chấm điểm trên tập `test` (15 tài liệu layout `receipt`):

```powershell
.\.venv\Scripts\python.exe -m invoice_intake.run_batch --provider fixture --split test --output reports/my-fixture-predictions.json
.\.venv\Scripts\python.exe -m invoice_intake.evaluate --predictions reports/my-fixture-predictions.json --split test --simulated --output reports/my-fixture-evaluation.json
```

### Đánh giá Gemini

Dùng dự án đã xác nhận Free tier trong Google AI Studio. Gói của dự án quyết định chi phí khi gửi yêu cầu. Cờ giá của bộ chấm chỉ dùng để tính báo cáo sau khi chạy. [Gói dịch vụ](https://aistudio.google.com/docs/billing) · [Đơn giá theo model](https://aistudio.google.com/docs/pricing)

Chạy từng bước trong PowerShell. Lệnh đầu gửi một ảnh giả lập `dev-001.png`. Kiểm tra `schema_ok`, `business_valid`, model trả về và `errors` trước khi chạy cả bộ dev. Lưu dự đoán thô trong `data/benchmark/` và báo cáo đánh giá trong `reports/` để xem ở tab **Báo cáo đánh giá**.

```powershell
.\.venv\Scripts\python.exe -m invoice_intake.run_batch --provider gemini --split dev --limit 1 --output data/benchmark/check.json
.\.venv\Scripts\python.exe -m invoice_intake.run_batch --provider gemini --split dev --output data/benchmark/dev-a.json
.\.venv\Scripts\python.exe -m invoice_intake.evaluate --predictions data/benchmark/dev-a.json --split dev --rates-usd-per-million 0 0 0 --output reports/dev-a-evaluation.json
```

Nếu gặp hạn mức ngày, batch dừng và lưu phần đã chạy. Khi hạn mức được cấp lại, dùng `--resume-from` với tệp dự đoán gần nhất và tên đầu ra mới. Ví dụ tiếp tục sau `dev-a.json` rồi chấm tệp tích lũy một lần.

```powershell
.\.venv\Scripts\python.exe -m invoice_intake.run_batch --provider gemini --split dev --resume-from data/benchmark/dev-a.json --output data/benchmark/dev-b.json
.\.venv\Scripts\python.exe -m invoice_intake.evaluate --predictions data/benchmark/dev-b.json --split dev --rates-usd-per-million 0 0 0 --output reports/dev-b-evaluation.json
```

Lệnh kiểm tra phiên bản dataset, SHA-256 từng tệp, model yêu cầu, prompt và schema. Dự đoán đã xử lý được giữ nguyên. Chứng từ cuối bị gián đoạn bởi HTTP 401, 403, 404 hoặc 429 được thử lại, cộng dồn số lần gọi và thời gian xử lý. Mỗi tệp đầu ra có tên riêng. Các báo cáo tạm vẫn tính mẫu số đủ 45 chứng từ dev. Sau khi hoàn tất dev và chốt cấu hình, đổi sang `--split test` với tên tệp riêng cho 15 chứng từ giữ lại.

Ba đơn giá theo thứ tự là đầu vào chưa cache, đầu ra gồm token suy luận và đầu vào từ cache, tính bằng USD trên một triệu token. Với Free tier, ba giá trị bằng 0. Báo cáo ghi số lần thiếu thống kê token. Khi có đơn giá khác 0 và thiếu thống kê, chi phí ước tính để trống. Chỉ truyền `--billed-usd` nếu đã đối soát được tổng tiền cho đúng lượt chạy, kể cả lần thử lại. Chi phí trung bình chia cho số chứng từ đã gửi. [Mô tả usageMetadata](https://aistudio.google.com/api-reference/generate-content)
