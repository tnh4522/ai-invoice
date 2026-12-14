const { test, expect } = require("@playwright/test");

async function extractDemo(page, filename) {
  await page.goto("/");
  await page.getByRole("button", { name: filename, exact: true }).click();
  await expect(page.locator("#selected-doc-subtitle")).toContainText(filename);
  await expect(page.locator("#provider-select")).toHaveValue("fixture");
  await page.getByRole("button", { name: "Trích xuất AI" }).click();
  await expect(page.locator("#selected-status-badges")).toContainText("needs_review");
}

test("demo-001 — duyệt hóa đơn PNG và kiểm tra bản nháp ERP", async ({ page }) => {
  await extractDemo(page, "demo-001.png");
  const preview = page.getByRole("img", { name: "demo-001.png" });
  await expect(preview).toBeVisible();
  await expect.poll(() => preview.evaluate((image) => image.naturalWidth)).toBeGreaterThan(0);
  await expect(page.getByLabel("invoice_number", { exact: true })).toHaveValue("DEMO-2026-001");
  await expect(page.getByLabel("total", { exact: true })).toHaveValue("274.00");

  const approve = page.getByRole("button", { name: "Duyệt (Approve)" });
  await expect(approve).toBeDisabled();
  await page.getByRole("checkbox", { name: /Tôi đã đối chiếu/ }).check();
  await approve.click();
  await expect(page.locator("#selected-status-badges")).toContainText("approved");
  await page.getByRole("button", { name: "Xuất ERP Draft" }).click();
  await expect(page.locator("#selected-status-badges")).toContainText("exported");
  await page.getByRole("button", { name: "ERP Drafts", exact: true }).click();
  await expect(page.locator("#erp-content pre")).toContainText("DEMO-2026-001");
  await expect(page.locator("#erp-content pre")).toContainText("274.00");
});

test("demo-011 — sửa tên nhà cung cấp và giữ lại dữ liệu AI gốc", async ({ page }) => {
  await extractDemo(page, "demo-011.pdf");
  const supplier = page.getByLabel("supplier_name", { exact: true });
  await expect(supplier).toHaveValue("Northbridge Office Co.");
  await expect(page.locator("#issues-panel")).toContainText("Không phát hiện lỗi số học");

  const reason = "Đối chiếu tên nhà cung cấp với PDF gốc.";
  await supplier.fill("Northbridge Supply Corp.");
  await page.getByLabel("Lý do chỉnh sửa / từ chối / khôi phục").fill(reason);
  await page.getByRole("button", { name: "Lưu chỉnh sửa" }).click();
  const auditRow = page.locator("#audit-content").getByRole("row").filter({ hasText: "review_saved" });
  await expect(auditRow.getByRole("cell", { name: reason, exact: true })).toBeVisible();
  await expect(supplier).toHaveValue("Northbridge Supply Corp.");

  await page.getByRole("button", { name: "Dữ liệu AI gốc & Runs" }).click();
  const original = page.locator("#original-content pre");
  await expect(original).toBeVisible();
  await expect(original).toContainText('"supplier_name": "Northbridge Office Co."');
});

test("báo cáo fixture test hiển thị mẫu số và kết quả theo chứng từ", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Báo cáo đánh giá" }).click();
  const report = page.locator("#reports-content");
  await expect(report.getByText("Split / Mẫu số", { exact: true })).toBeVisible();
  await page.getByLabel("Chọn báo cáo đánh giá:").selectOption("fixture-test-evaluation.json");

  await expect(report.getByText(/BÁO CÁO MÔ PHỎNG/)).toBeVisible();
  const cards = report.locator(".metric-card");
  await expect(cards.filter({ hasText: "Split / Mẫu số" }).locator(".metric-value")).toHaveText("test (15 files)");
  await expect(cards.filter({ hasText: "Critical Header Correct" }).locator(".metric-value")).toHaveText("10/15");
  await expect(cards.filter({ hasText: "All Scored Fields Correct" }).locator(".metric-value")).toHaveText("7/15");
});

test("Báo cáo Gemini phân biệt phần chưa chạy, lỗi hạn mức và chi phí", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Báo cáo đánh giá" }).click();
  const report = page.locator("#reports-content");
  await expect(report.getByText("Split / Mẫu số", { exact: true })).toBeVisible();
  await page.locator("#report-select").selectOption("gemini-dev-v1-part2-evaluation.json");
  await expect(report.locator("h3")).toContainText("gemini-4-hydrogen");
  await expect(report.locator(".alert")).toContainText(/13\s+chứng từ chưa chạy/);
  await expect(report.getByText("Lỗi trích xuất gồm http_429 × 1.")).toBeVisible();
  const cards = report.locator(".metric-card");
  await expect(cards.filter({ hasText: "Phiên bản prompt" }).locator(".metric-value")).toHaveText("invoice-extraction-v1.0");
  await expect(cards.filter({ hasText: "Qua kiểm tra nghiệp vụ" }).locator(".metric-value")).toHaveText("30/45");
  await expect(cards.filter({ hasText: "Ước tính cả lượt" }).locator(".metric-value")).toHaveText("0");
  await expect(cards.filter({ hasText: "Đối soát" }).locator(".metric-value")).toHaveText("Chưa có");
  await expect(cards.filter({ hasText: "All Scored Fields Correct" }).locator(".metric-value")).toHaveText("30/45");
});
