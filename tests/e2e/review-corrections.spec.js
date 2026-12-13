const { readFile } = require("node:fs/promises");
const path = require("node:path");
const { test, expect } = require("@playwright/test");

async function extract(request, filename) {
  const buffer = await readFile(path.join(__dirname, "../../dataset/dev", filename));
  const mimeType = filename.endsWith(".pdf") ? "application/pdf" : "image/png";
  const upload = await request.post("/api/documents", {
    multipart: { file: { name: "Hóa đơn " + filename, mimeType, buffer } },
  });
  expect(upload.ok()).toBeTruthy();
  const { document } = await upload.json();
  const response = await request.post(`/api/documents/${document.id}/extract`);
  expect(response.ok()).toBeTruthy();
  const result = await response.json();
  expect(result.document.status).toBe("needs_review");
  return result.document;
}

async function openDocument(page, doc) {
  await page.goto("/");
  const selected = page.locator("#document-list .doc-item.active");
  await expect(selected).toBeVisible();
  if (await selected.getAttribute("data-doc-id") !== doc.id) {
    await page.locator(`[data-doc-id="${doc.id}"]`).click();
  }
  await expect(page.locator("#selected-doc-subtitle")).toContainText(doc.filename);
  await expect(page.locator("#selected-status-badges")).toContainText("needs_review");
}

test("Sửa trang trích dẫn ngoài phạm vi, kiểm tra lịch sử và duyệt", async ({ page, request }) => {
  const doc = await extract(request, "dev-002.pdf");
  const url = `/api/documents/${doc.id}`;
  // Seed an invalid page via the review API without modifying the benchmark fixtures.
  doc.current_data.evidence[1].page = 2;
  const seed = await request.patch(url + "/review", {
    data: { expected_revision: doc.revision, data: doc.current_data, reason: "Kiểm tra trang ngoài phạm vi" },
  });
  expect(seed.ok()).toBeTruthy();
  await openDocument(page, doc);
  const input = page.getByRole("spinbutton", { name: "Trang trích dẫn 2 cho total" });
  const confirm = page.getByRole("checkbox", { name: /Tôi đã đối chiếu/ });
  const approve = page.getByRole("button", { name: "Duyệt (Approve)" });
  const save = page.getByRole("button", { name: "Lưu chỉnh sửa" });
  await expect(input).toHaveValue("2");
  await expect(page.locator("#issues-panel")).toContainText("evidence[1].page");
  await confirm.check();
  await expect(approve).toBeDisabled();
  for (const value of ["", "0", "1.5", "2"]) {
    await input.fill(value);
    await save.click();
    await expect(page.getByRole("status")).toContainText("Số trang trích dẫn");
    await expect(input).toBeFocused();
  }
  await input.fill("1");
  await expect(page.locator("#dirty-banner")).toBeVisible();
  await save.click();
  await expect(page.getByRole("status")).toContainText("Vui lòng nhập lý do");
  const reason = "Đã tìm thấy tổng tiền ở trang 1";
  await page.locator("#action-reason").fill(reason);
  await save.click();
  await expect(page.locator("#issues-panel")).toContainText("Không phát hiện lỗi");
  await expect(confirm).not.toBeChecked();
  await expect(approve).toBeDisabled();
  const response = await request.get(url);
  const saved = (await response.json()).document;
  const audit = saved.audit_log.find((row) => row.reason === reason);
  expect(audit.before.evidence[1].page).toBe(2);
  expect(audit.after.evidence[1].page).toBe(1);
  expect(saved.original_data).toEqual(doc.original_data);
  expect(saved.current_data).toEqual(doc.original_data);
  await confirm.check();
  await approve.click();
  await expect(page.locator("#selected-status-badges")).toContainText("approved");
  await expect(input).toBeDisabled();
});

test("Hai tab đối chiếu phiên bản, giữ bản đang sửa và lưu lại", async ({ page, context, request }) => {
  const doc = await extract(request, "dev-001.png");
  const second = await context.newPage();
  await openDocument(page, doc);
  await openDocument(second, doc);
  const preview = second.getByRole("img", { name: "Hóa đơn dev-001.png" });
  await expect.poll(() => preview.evaluate((img) => img.naturalWidth)).toBeGreaterThan(0);
  const supplier = second.getByLabel("supplier_name", { exact: true });
  await supplier.fill("Bản sửa ở tab hai");
  await second.locator("#action-reason").fill("Đã kiểm tra lại tên");
  const filter = second.locator("#status-filter");
  second.once("dialog", (dialog) => dialog.dismiss());
  await filter.selectOption("rejected");
  await expect(filter).toHaveValue("");
  await expect(supplier).toHaveValue("Bản sửa ở tab hai");

  await page.getByLabel("supplier_name", { exact: true }).fill("Tên từ tab một");
  await page.getByLabel("invoice_number", { exact: true }).fill("INV-TEST-01");
  await page.locator("#action-reason").fill("Đối chiếu ở tab một");
  await page.locator("#btn-save-review").click();
  await expect(page.locator("#dirty-banner")).toBeHidden();
  await second.locator("#btn-save-review").click();
  const comparison = second.getByRole("dialog");
  await expect(comparison).toContainText("Tên từ tab một");
  await expect(comparison).toContainText("Bản sửa ở tab hai");
  await expect(comparison).toContainText("INV-TEST-01");
  await comparison.getByLabel("Giữ bản sửa supplier_name").check();
  await comparison.getByRole("button", { name: "Áp dụng vào biểu mẫu" }).click();
  await expect(supplier).toHaveValue("Bản sửa ở tab hai");
  await expect(second.locator("#action-reason")).toHaveValue("Đã kiểm tra lại tên");
  await expect(second.getByLabel("invoice_number", { exact: true })).toHaveValue("INV-TEST-01");
  await second.locator("#btn-save-review").click();
  await expect(second.locator("#dirty-banner")).toBeHidden();
  const response = await request.get(`/api/documents/${doc.id}`);
  const saved = (await response.json()).document;
  expect(saved.revision).toBe(doc.revision + 2);
  expect(saved.current_data.supplier_name).toBe("Bản sửa ở tab hai");
  expect(saved.current_data.invoice_number).toBe("INV-TEST-01");
  await filter.selectOption("rejected");
  await expect(second.locator("#review-form-wrap")).toBeHidden();
  await expect(second.locator("#preview-container")).toContainText("Chọn hoặc tải lên");
});
