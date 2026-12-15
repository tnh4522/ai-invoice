const { readFile } = require("node:fs/promises");
const path = require("node:path");
const { test, expect } = require("@playwright/test");

test("demo-007: fix 0.01 USD discrepancy, approve, and export an ERP draft", async ({ page }) => {
  const pdfPath = path.resolve(__dirname, "../../demo/demo-007.pdf");
  const status = page.locator("#selected-status-badges");
  const confirm = page.getByRole("checkbox", { name: /I have verified/ });
  const approve = page.getByRole("button", { name: "Approve" });
  const save = page.getByRole("button", { name: "Save Review" });
  const upload = page.getByRole("button", { name: "Upload Document" });
  const total = page.getByLabel("total", { exact: true });
  const audit = page.locator("#audit-content");
  const reason = "Verified against page 1, actual total is 458.75 USD.";
  const documentRow = page.locator("#document-list .doc-item").filter({ hasText: "demo-007.pdf" });

  await test.step("Upload PDF and verify approval is blocked", async () => {
    await page.goto("/");
    await page.locator("#file-input").setInputFiles(pdfPath);
    await upload.click();
    await expect(status).toContainText("uploaded");
    await expect(page.getByTitle("PDF Preview")).toBeVisible();
    await expect(page.locator("#provider-select")).toHaveValue("fixture");
    await page.getByRole("button", { name: "Extract with AI" }).click();
    await expect(status).toContainText("needs_review");
    await expect(total).toHaveValue("458.76");
    await expect(page.locator("#issues-panel")).toContainText(/BLOCKING.*458\.76.*458\.75/);
    await confirm.check();
    await expect(approve).toBeDisabled();
  });

  await test.step("Save corrected total with reason and verify audit history", async () => {
    await total.fill("458.75");
    await expect(page.locator("#dirty-banner")).toBeVisible();
    await save.click();
    await expect(page.getByRole("status")).toContainText("Please enter an edit reason");
    await page.getByLabel("Reason for edit / rejection / recovery").fill(reason);
    await save.click();
    await expect(page.locator("#dirty-banner")).toBeHidden();
    await expect(page.locator("#issues-panel")).toContainText("No arithmetic or business-rule errors detected");
    await expect(total).toHaveValue("458.75");
    const review = audit.getByRole("row").filter({ hasText: "review_saved" });
    await expect(review.getByRole("cell", { name: "4", exact: true })).toBeVisible();
    await expect(review).toContainText(reason);
    await page.getByRole("button", { name: "Original AI Data & Runs" }).click();
    await expect(page.locator("#original-content pre")).toContainText('"total": "458.76"');
  });

  await test.step("Allow approval only after confirmation and saving all edits", async () => {
    await expect(approve).toBeDisabled();
    await confirm.check();
    await expect(approve).toBeEnabled();
    // Verify unsaved-edit lock separately once the document has no validation errors.
    await total.fill("458.74");
    await expect(approve).toBeDisabled();
    await total.fill("458.75");
    await expect(approve).toBeEnabled();
    await approve.click();
    await expect(status).toContainText("approved");
  });

  const documentId = await documentRow.getAttribute("data-doc-id");
  await test.step("Re-export returns the same draft ID", async () => {
    await page.getByRole("button", { name: "Export ERP Draft", exact: true }).click();
    await expect(status).toContainText("exported");
    await page.getByRole("button", { name: "ERP Drafts", exact: true }).click();
    const erp = page.locator("#erp-content");
    const draftIdCell = erp.getByRole("row").filter({ hasText: documentId }).getByRole("cell").first();
    await expect(draftIdCell).toHaveText(/^ERP-\w+$/);
    const draftId = await draftIdCell.innerText();
    await expect(erp.locator("pre")).toContainText('"total": "458.75"');
    await page.getByRole("button", { name: /Re-export/ }).click();
    await expect(page.getByRole("status")).toContainText(`Idempotent replay: returned existing ERP draft (${draftId})`);
    await page.getByRole("button", { name: "Audit History" }).click();
    await expect(audit.getByRole("row").filter({ hasText: "erp_draft_replayed" })).toContainText(draftId);
    await page.getByRole("button", { name: "ERP Drafts", exact: true }).click();
    const draftRows = erp.getByRole("row").filter({ hasText: documentId });
    await expect(draftRows).toHaveCount(1);
    await expect(draftIdCell).toHaveText(draftId);
  });

  await test.step("Re-uploading identical bytes under a new filename preserves exported document", async () => {
    await page.locator("#file-input").setInputFiles({
      name: "demo-007-resubmitted.pdf",
      mimeType: "application/pdf",
      buffer: await readFile(pdfPath),
    });
    await upload.click();
    await expect(page.getByRole("status")).toContainText(`Duplicate SHA-256 upload: kept existing document ${documentId} (status=exported, rev=6)`);
    await page.getByRole("button", { name: "Audit History" }).click();
    await expect(audit.getByRole("row").filter({ hasText: "duplicate_upload_ignored" })).toContainText("demo-007-resubmitted.pdf");
    await expect(page.locator("#document-list")).not.toContainText("demo-007-resubmitted.pdf");
  });
});
