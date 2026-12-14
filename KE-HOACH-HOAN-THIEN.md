# Kế hoạch hoàn thiện AI Invoice Intake & Review

**Mốc xuất phát ngày 13/12/2026, commit `88b626c`.** Mục tiêu gần nhất là bàn giao một bản demo mà người khác có thể tự chạy, sửa được các lỗi nghiệp vụ ngay trên giao diện, và xem được kết quả trích xuất Gemini đã đo. Giả định một lập trình viên làm 12–15 giờ/tuần, tiếp tục với hóa đơn mua hàng dương bằng USD và bản nháp ERP cục bộ. Đây là phạm vi phù hợp với mục tiêu portfolio đã ghi trong [tài liệu dự án](AI-Invoice-Intake-Implementation-VI.md).

## Điểm xuất phát

| Đã kiểm tra | Ý nghĩa cho kế hoạch |
|---|---|
| Chạy lại 68/68 kiểm thử offline thành công và `node --check static/app.js` đạt. Bộ test đã bao phủ tính tiền, hai lớp chống trùng, xung đột phiên bản, phục hồi lượt trích xuất và xuất lại cùng bản nháp. | Giữ các hành vi này làm điều kiện hồi quy cho mọi thay đổi. |
| [Báo cáo kiểm chứng](reports/verification.json) ghi bốn luồng trình duyệt đã chạy. Tài liệu triển khai mục 17 còn ghi 66 test và chưa chạy trình duyệt. Trong Git chưa có kịch bản Playwright hay workflow CI để chạy lại. | Đưa các luồng đã kiểm tra vào repo, công bố kết quả theo commit. |
| Dataset có 45 chứng từ dev và 15 chứng từ test. Tập test dùng bố cục receipt và nhà cung cấp tách khỏi dev. Trên fixture, 15/15 đầu ra đúng schema, 11/15 qua kiểm tra nghiệp vụ, 10/15 đúng toàn bộ trường đầu hóa đơn trọng yếu và 7/15 đúng mọi trường được chấm. | Các số này đo bộ mô phỏng có lỗi cài sẵn. Chất lượng, độ trễ và chi phí của Gemini thật còn cần đo. [Báo cáo fixture](reports/fixture-test-evaluation.json) |

## Lịch thực hiện đề xuất

| Chặng | Công sức ước tính | Mốc bàn giao |
|---|---:|---|
| 1. Tái lập bộ kiểm tra | 6–8 giờ | Checkout sạch chạy được test API và các luồng trình duyệt qua CI. |
| 2. Sửa luồng duyệt và phục hồi | 14–20 giờ | Người duyệt sửa được trích dẫn sai, bảo toàn bản sửa khi xung đột và chỉ duyệt sau xác nhận. Lỗi trích xuất có thể xử lý lại. |
| 3. Đo Gemini thật | 8–12 giờ | Có báo cáo trên đầu ra thô, phân tích lỗi và số liệu sử dụng API. |
| 4. Nghiệm thu và đóng gói demo | 6–8 giờ | Có kết quả dùng thử, hướng dẫn tái lập, video ngắn và danh sách giới hạn. |
| **Tổng** | **34–48 giờ** | **Khoảng 3–4 tuần** theo giả định trên. Thời gian chờ quyền API hoặc người dùng thử tính riêng. |

Thực hiện chặng 1 trước để các thay đổi có kiểm tra hồi quy. Có thể thử kết nối Gemini trên một chứng từ giả lập trong lúc làm chặng 2. Chỉ mở tập test để đánh giá phiên bản đã chốt sau vòng cải tiến trên dev.

### Chặng 1 — Tạo mốc kiểm tra tái lập

1. Chọn phiên bản Python tham chiếu, ghi lại phiên bản thư viện đã chạy thành công và kiểm tra cài đặt từ checkout sạch. Đối chiếu Python 3.12 trong tài liệu với 3.14.5 trong báo cáo kiểm chứng trước khi công bố phiên bản hỗ trợ.
2. Tạo CI chạy unittest, kiểm tra cú pháp JavaScript và chạy Playwright với dữ liệu ứng dụng tạm. Mỗi lần chạy bắt đầu từ SQLite rỗng. Lưu log và ảnh lỗi trình duyệt khi có ca thất bại.
3. Tự động hóa luồng `demo-001` duyệt thành công, `demo-007` chặn chênh 0,01 USD rồi sửa và xuất lại, `demo-011` sửa nhầm nhà cung cấp dù phép tính đúng, cùng thao tác mở báo cáo fixture. Đồng bộ mục 17 của tài liệu triển khai với kết quả CI.

**Nghiệm thu:** Một người khác clone repo và chạy được cùng bộ kiểm tra bằng hướng dẫn trong README. CI xác nhận gửi lại lệnh xuất cho cùng chứng từ trả về cùng mã bản nháp và bản AI gốc vẫn đọc được sau chỉnh sửa.

**Kết quả chặng 1.** Đạt 68/68 unittest, kiểm tra cú pháp JavaScript và 4/4 ca Playwright trên Windows. Ca `demo-007` cũng đạt khi chạy riêng với SQLite mới. [GitHub Actions lần 1](https://github.com/tnh4522/ai-invoice/actions/runs/49105913370) đã đạt trên Ubuntu với commit `442cbca`.

### Chặng 2 — Hoàn chỉnh các thao tác người duyệt thực sự cần

**Kết quả cục bộ.** Đã triển khai bốn mục bên dưới và sửa xem trước tệp có tên tiếng Việt. Đạt 73/73 kiểm thử Python và 6/6 ca Chromium. [Hướng dẫn duyệt và chỉnh sửa](README.md#duyệt-và-chỉnh-sửa)

| Ưu tiên | Việc cần triển khai | Ca nghiệm thu bắt buộc |
|---|---|---|
| 1. Xác nhận duyệt qua API | UI yêu cầu tích xác nhận nhưng `ApproveRequest.confirmed` và hàm lưu trữ có giá trị mặc định `True`. Yêu cầu truyền xác nhận tường minh, cập nhật các caller và hợp đồng API. [Schema](invoice_intake/schema.py) · [Store](invoice_intake/store.py) | Bỏ trường hoặc gửi `false` đều bị từ chối, trạng thái và revision giữ nguyên. Gửi `true` với dữ liệu còn lỗi vẫn bị chặn. |
| 2. Sửa trang của trích dẫn | Validator chặn `evidence_page_out_of_bounds` nhưng form hiện chỉ ghi lại header và dòng hàng. Thêm thao tác sửa số trang, hiển thị số trang của file và dùng luồng lưu kèm lý do hiện có. [Validator](invoice_intake/validation.py) · [Form](static/app.js) | Với PDF một trang, AI trả trang 2. Người duyệt sửa thành 1, lưu lý do và duyệt được. Lịch sử thể hiện cả hai giá trị. |
| 3. Giữ bản đang sửa | Khi đổi bộ lọc hoặc chọn lại chứng từ, UI tải lại dữ liệu và dựng lại form. Bảo vệ nội dung chưa lưu, hiển thị phiên bản mới khi gặp HTTP 409 và cho phép đối chiếu trước khi lưu lại. [Giao diện](static/app.js) | Hai tab sửa cùng chứng từ. Tab lưu sau thấy xung đột, vẫn đọc được bản vừa gõ và chọn lại thay đổi. Đổi bộ lọc trong lúc nhập có lựa chọn giữ hoặc bỏ bản sửa. |
| 4. Kết thúc lượt trích xuất khi gặp lỗi | Endpoint chuyển sang `processing` rồi đọc file và gọi provider đồng bộ. Đưa công việc chờ I/O ra khỏi vòng lặp xử lý request. Nếu đọc file hoặc provider ném lỗi ngoài dự kiến, kết thúc đúng lượt xử lý, ghi mã lỗi và audit. [API](invoice_intake/api.py) | Provider giả lập chậm vẫn cho phép request khác đọc danh sách. Với lỗi đọc file hoặc lỗi provider, chứng từ về `failed`; sau khi khắc phục nguyên nhân có thể thử lại. Kết quả cũ về sau thao tác recover không ghi đè lượt mới. |

Thêm một ca hồi quy ngay khi sửa màn hình đối chiếu. API hiện ghép tên tệp gốc trực tiếp vào header trả về. Chuyển sang cơ chế mã hóa tên tệp của `FileResponse`, sau đó tải lên `Hóa đơn tháng 12.pdf` và một ảnh có tên tiếng Việt. Cả hai phải mở được tại chỗ với đúng nội dung và kiểu tệp.

### Chặng 3 — Đo chất lượng trích xuất và chi phí

**Tiến độ ngày 14/12/2026.** Dùng `gemini-4-hydrogen` trên dữ liệu giả lập `synthetic-v1.0`. Lần thử kết nối riêng trên `dev-001.png` đúng 11 trường đầu hóa đơn và 10 ô dòng hàng, dùng 3.386 token trong 6,46 giây. Bảng dưới đây chỉ tính kết quả tích lũy của prompt `invoice-extraction-v1.0` trên dev. [Đợt 2](reports/gemini-dev-v1-part2-evaluation.json) · [Đợt 3](reports/gemini-dev-v1-part3-evaluation.json)

| Chỉ số | Kết quả tạm thời |
|---|---|
| Tiến độ | 31/45 đúng schema, 7 tệp gặp lỗi API, 7 tệp chưa gửi. Cả 14 tệp chưa có kết quả đều thuộc bố cục compact. |
| Toàn bộ tập dev | 31/45 đúng cả 6 trường trọng yếu, 30/45 đúng mọi trường được chấm, 454/675 ô dòng hàng đúng. Mẫu số gồm cả tệp lỗi và chưa chạy. |
| Riêng 31 đầu ra nhận được | Cả 31 đúng 11 trường đầu hóa đơn. 454/460 ô dòng hàng đúng. Đúng mọi trường được chấm trên 14/15 classic, 15/15 banded và 1/1 compact. |
| Kiểm tra nghiệp vụ | Chặn đúng `dev-010`. Cả 30 hóa đơn qua kiểm tra đều khớp đáp án ở các trường được chấm. Độ chính xác của câu trích dẫn nằm ngoài phép đo. |
| Lỗi cuối của từng tệp | 2 HTTP 503, 4 lần hết thời gian chờ và 1 HTTP 429. Không có đầu ra mới trong đợt 3. |
| Độ trễ trên 38 tệp đã gửi | p50 là 8,160 giây và p95 là 140,929 giây. Cộng thời gian thử lại trên từng tệp, loại thời gian chờ cấp lại hạn mức giữa các đợt. |
| Mức dùng | 61 lần gọi gồm 23 lần thử lại. Ghi nhận 66.152 token đầu vào, 21.923 token trả lời và 16.300 token suy luận. Có 30 lần gọi thiếu thống kê token đầy đủ. |

**Đối chiếu lỗi.** Trên [PDF dev-010](dataset/dev/dev-010.pdf), Gemini làm sai phần cuối mô tả dòng đầu và bỏ dòng “Stainless Cable Ties Pack” trị giá 270,00 USD. Dù tổng thanh toán 351,19 USD đúng, tổng dòng nhận được chỉ là 43,60 USD so với tạm tính 313,60 USD. Quy tắc `subtotal_mismatch` đã chặn duyệt.

**Thử prompt v1.1.** Yêu cầu đếm dòng in và đối chiếu mô tả theo thứ tự. Đã chọn trước 9 tệp dev gồm 008, 009, 010, 016, 017, 018, 034, 036, 038. Trong 7 tệp đã gửi, 3 hết thời gian chờ, 3 gặp HTTP 503 và 1 gặp HTTP 429. Cả 21 lần gọi đều thiếu thống kê token. [Báo cáo sự cố](reports/diagnostics/gemini-dev-row-check-v11.json) chưa có đầu ra để so sánh chất lượng. Giữ v1.0 mặc định và chưa gửi 15 tệp test cho Gemini.

**Chi phí.** Tính một lần thử kết nối, lượt dev tích lũy và đợt thử v1.1, tổng cộng có 83 lần gọi `generateContent`. Ghi nhận được 107.761 token, còn 51 lần gọi thiếu thống kê đầy đủ. Chi phí ước tính 0 USD cho cả ba phần trên Free tier, chưa có đối soát thanh toán. [Bảng giá Gemini](https://aistudio.google.com/docs/pricing#gemini-4-hydrogen)

**Điểm tiếp tục.** Google báo model quá tải, sau đó cả hai dự án báo hết hạn mức 20 yêu cầu/ngày. Theo `retryDelay` có thể thử lại từ khoảng 15 giờ ngày 15/12/2026 theo giờ Việt Nam. Các lệnh dưới đây dùng dữ liệu cục bộ đã lưu, chạy tuần tự và giữ nguyên các kết quả thành công. Ưu tiên kiểm tra dịch vụ trên dev trước khi tiếp tục v1.1. [Hạn mức Gemini](https://aistudio.google.com/docs/rate-limits)

```powershell
.\.venv\Scripts\python.exe -m invoice_intake.run_batch --provider gemini --key-index 2 --split dev --resume-from data/benchmark/dev-v1-part3.json --output data/benchmark/dev-v1-part4.json
.\.venv\Scripts\python.exe -m invoice_intake.evaluate --predictions data/benchmark/dev-v1-part4.json --split dev --rates-usd-per-million 0 0 0 --output reports/gemini-dev-v1-part4-evaluation.json
.\.venv\Scripts\python.exe -m invoice_intake.run_batch --provider gemini --key-index 3 --split dev --prompt-version invoice-extraction-v1.1 --manifest data/benchmark/dev-row-check-manifest.json --resume-from data/benchmark/dev-row-check-v11.json --output data/benchmark/dev-row-check-v11-part2.json
```

#### Các bước nghiệm thu

1. **Điều kiện chạy.** Người phụ trách cung cấp model, API key và ngân sách thử. Dùng một file dev giả lập để kiểm tra từ đầu vào tới validator. Ghi model thực tế, mã commit, hash nội dung prompt/schema và phiên bản dataset cho mỗi lượt. Đối chiếu SHA-256 của file với manifest trước khi chạy. Nếu chưa có quyền API, tiếp tục các việc offline và ghi trạng thái benchmark là chờ đo.
2. **Vòng phát triển.** Chạy [batch](invoice_intake/run_batch.py) trên 45 file dev và chấm bằng [evaluator](invoice_intake/evaluate.py). Mở file gốc đối chiếu các lỗi nhà cung cấp, số hóa đơn, tổng tiền, dòng thiếu/thừa và trường bị điền dù nguồn để trống. Chọn nhóm lỗi có ảnh hưởng lớn nhất để sửa, chạy lại dev và lưu từng kết quả bằng tên riêng.
3. **Đánh giá phiên bản đã chốt.** Cố định model, prompt và schema rồi chạy 15 file test. Ghi tử số/mẫu số, tỷ lệ đúng các trường trọng yếu và toàn bộ chứng từ, độ chính xác ô dòng hàng, số lỗi API/schema, độ trễ p50/p95, số lần gọi và token. Tính chi phí trên mỗi chứng từ từ chi phí quan sát được của cả lượt chạy, kể cả lượt thử lại. Ghi rõ khoản nào chưa có dữ liệu thanh toán.
4. **Quyết định sau khi đo.** Báo cáo phải chỉ ra những lỗi lọt qua validator, ví dụ sai nhà cung cấp nhưng tổng tiền vẫn khớp. Đạt mốc bàn giao khi có thể lần từ mỗi kết luận về file và phiên bản đã đo. Nếu chất lượng còn thấp, chọn nhóm lỗi cho vòng dev tiếp theo và bổ sung mẫu giữ riêng cho lần đánh giá mới. Mọi kết luận định lượng cần ghi rõ tập test chỉ gồm 15 hóa đơn giả lập thuộc một bố cục.

### Chặng 4 — Nghiệm thu bản demo

- Mời một người quen nghiệp vụ xử lý ba mẫu demo theo README. Ghi thời gian thao tác duyệt riêng với thời gian chờ AI, số chứng từ phải sửa và bước nào cần người hướng dẫn. Con số từ ba mẫu dùng để phát hiện vướng mắc giao diện.
- Dùng ca `demo-007` để quay video 4–5 phút thể hiện sai lệch 0,01 USD, lý do chỉnh sửa, audit và mã bản nháp khi xuất lại. Kèm một ví dụ Gemini thật và báo cáo từ chặng 3, ghi rõ nguồn kết quả trên từng màn hình.
- Đóng mốc khi checkout sạch tái hiện được demo, toàn bộ ca hồi quy đạt, báo cáo ghi phiên bản đo và người xem kiểm tra được dữ liệu AI gốc, bản đã duyệt cùng bản nháp tương ứng.

## Khi có đơn vị dùng thử

| Điều kiện kích hoạt | Hạng mục tiếp theo | Bằng chứng trước khi mở rộng |
|---|---|---|
| Đã biết các loại file đơn vị sẽ gửi | Lập tập đánh giá riêng theo đầu vào thực tế. Cả 60 tài liệu v1 đều một trang, gồm 52 PDF và 8 PNG. Bổ sung PDF nhiều trang, JPEG và ảnh scan nếu đơn vị dùng các định dạng đó. | Từng nhóm có đáp án đối chiếu, số lượng mẫu, kết quả và ngưỡng chấp nhận do người phụ trách nghiệp vụ thống nhất trước khi chạy. |
| Có người dùng và hóa đơn nội bộ | Chốt nhóm người dùng, tài liệu được phép xử lý, quyền xem/sửa/duyệt và thời hạn lưu. Lấy actor từ phiên đăng nhập. Giới hạn quyền đọc file gốc và báo cáo vì API hiện phục vụ các tệp JSON trong thư mục reports. Tách dự đoán thô khỏi báo cáo tổng hợp. | Hai tài khoản có quyền khác nhau chỉ thực hiện được thao tác đã cấp qua cả UI và API. Audit ghi đúng người thực hiện. |
| Cần chạy liên tục hoặc xử lý theo lô | Đo số chứng từ/ngày và giờ cao điểm. Bổ sung worker có hàng đợi nếu cần tiếp tục công việc sau restart, phân trang danh sách, theo dõi tuổi của lượt đang xử lý. Sao lưu nhất quán cả SQLite và uploads. | Diễn tập restart giữa lượt xử lý và khôi phục sang thư mục mới. Kiểm tra checksum file gốc, lịch sử và khả năng xuất lại cùng mã bản nháp. |
| Đã chọn ERP và có môi trường thử của ERP | Chốt ánh xạ nhà cung cấp, thuế và dòng hàng. Lưu yêu cầu xuất trong cùng giao dịch với thay đổi trạng thái (outbox), dùng khóa chống trùng, đối soát khi chưa rõ phía ERP đã tạo bản nháp hay chưa. | Mô phỏng ERP nhận yêu cầu nhưng phản hồi bị mất. Gửi lại chỉ tạo một bản nháp và truy được mã ERP từ chứng từ nguồn. |
| Khách hàng dùng VND hoặc có nhiều mức thuế | Lấy bộ mẫu đại diện, thống nhất quy tắc làm tròn và nhãn chuẩn cùng người phụ trách nghiệp vụ. Mở rộng schema, validator, UI, bộ chấm và ánh xạ ERP trong cùng đợt. | Ca VND và các tình huống thuế đã thống nhất đều có gold và test riêng. Bộ USD tiếp tục đạt hồi quy. |
