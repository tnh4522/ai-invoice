const { readFile } = require("node:fs/promises");
const path = require("node:path");
const { test, expect } = require("@playwright/test");

test("demo-007: sửa sai lệch 0,01 USD, duyệt và xuất một bản nháp ERP", async ({ page }) => {
  const pdfPath = path.resolve(__dirname, "../../demo/demo-007.pdf");
  const status = page.locator("#selected-status-badges");
  const confirm = page.getByRole("checkbox", { name: /Tôi đã đối chiếu/ });
  const approve = page.getByRole("button", { name: "Duyệt (Approve)" });
  const save = page.getByRole("button", { name: "Lưu chỉnh sửa" });
  const upload = page.getByRole("button", { name: "Tải lên chứng từ" });
  const total = page.getByLabel("total", { exact: true });
  const audit = page.locator("#audit-content");
  const reason = "Đối chiếu trang 1, tổng tiền đúng là 458.75 USD.";
  const documentRow = page.locator("#document-list .doc-item").filter({ hasText: "demo-007.pdf" });

  await test.step("Tải PDF và kiểm tra lỗi chặn duyệt", async () => {
    await page.goto("/");
    await page.locator("#file-input").setInputFiles(pdfPath);
    await upload.click();
    await expect(status).toContainText("uploaded");
    await expect(page.getByTitle("Xem trước PDF")).toBeVisible();
    await expect(page.locator("#provider-select")).toHaveValue("fixture");
    await page.getByRole("button", { name: "Trích xuất AI" }).click();
    await expect(status).toContainText("needs_review");
    await expect(total).toHaveValue("458.76");
    await expect(page.locator("#issues-panel")).toContainText(/CHẶN DUYỆT.*458\.76.*458\.75/);
    await confirm.check();
    await expect(approve).toBeDisabled();
  });

  await test.step("Lưu tổng tiền đúng với lý do và kiểm tra lịch sử", async () => {
    await total.fill("458.75");
    await expect(page.locator("#dirty-banner")).toBeVisible();
    await save.click();
    await expect(page.getByRole("status")).toContainText("Vui lòng nhập lý do");
    await page.getByLabel("Lý do chỉnh sửa / từ chối / khôi phục").fill(reason);
    await save.click();
    await expect(page.locator("#dirty-banner")).toBeHidden();
    await expect(page.locator("#issues-panel")).toContainText("Không phát hiện lỗi");
    await expect(total).toHaveValue("458.75");
    const review = audit.getByRole("row").filter({ hasText: "review_saved" });
    await expect(review.getByRole("cell", { name: "4", exact: true })).toBeVisible();
    await expect(review).toContainText(reason);
    await page.getByRole("button", { name: "Dữ liệu AI gốc & Runs" }).click();
    await expect(page.locator("#original-content pre")).toContainText('"total": "458.76"');
  });

  await test.step("Chỉ cho duyệt khi đã đối chiếu và mọi chỉnh sửa đã lưu", async () => {
    await expect(approve).toBeDisabled();
    await confirm.check();
    await expect(approve).toBeEnabled();
    // Kiểm tra khóa bản chưa lưu riêng khi chứng từ đã hết lỗi nghiệp vụ.
    await total.fill("458.74");
    await expect(approve).toBeDisabled();
    await total.fill("458.75");
    await expect(approve).toBeEnabled();
    await approve.click();
    await expect(status).toContainText("approved");
  });

  const documentId = await documentRow.getAttribute("data-doc-id");
  await test.step("Xuất lại trả về cùng mã bản nháp", async () => {
    await page.getByRole("button", { name: "Xuất ERP Draft", exact: true }).click();
    await expect(status).toContainText("exported");
    await page.getByRole("button", { name: "ERP Drafts", exact: true }).click();
    const erp = page.locator("#erp-content");
    const draftIdCell = erp.getByRole("row").filter({ hasText: documentId }).getByRole("cell").first();
    await expect(draftIdCell).toHaveText(/^ERP-\w+$/);
    const draftId = await draftIdCell.innerText();
    await expect(erp.locator("pre")).toContainText('"total": "458.75"');
    await page.getByRole("button", { name: /Xuất lại/ }).click();
    await expect(page.getByRole("status")).toContainText(`Replay idempotent: trả lại bản nháp ERP sẵn có (${draftId})`);
    await page.getByRole("button", { name: "Lịch sử Audit" }).click();
    await expect(audit.getByRole("row").filter({ hasText: "erp_draft_replayed" })).toContainText(draftId);
    await page.getByRole("button", { name: "ERP Drafts", exact: true }).click();
    const draftRows = erp.getByRole("row").filter({ hasText: documentId });
    await expect(draftRows).toHaveCount(1);
    await expect(draftIdCell).toHaveText(draftId);
  });

  await test.step("Tải lại cùng nội dung với tên mới giữ nguyên chứng từ đã xuất", async () => {
    await page.locator("#file-input").setInputFiles({
      name: "demo-007-resubmitted.pdf",
      mimeType: "application/pdf",
      buffer: await readFile(pdfPath),
    });
    await upload.click();
    await expect(page.getByRole("status")).toContainText(`Upload trùng SHA-256: giữ nguyên chứng từ ${documentId} (status=exported, rev=6)`);
    await page.getByRole("button", { name: "Lịch sử Audit" }).click();
    await expect(audit.getByRole("row").filter({ hasText: "duplicate_upload_ignored" })).toContainText("demo-007-resubmitted.pdf");
    await expect(page.locator("#document-list")).not.toContainText("demo-007-resubmitted.pdf");
  });
});
