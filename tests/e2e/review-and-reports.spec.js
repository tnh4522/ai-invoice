const { test, expect } = require("@playwright/test");

async function extractDemo(page, filename) {
  await page.goto("/");
  await page.getByRole("button", { name: filename, exact: true }).click();
  await expect(page.locator("#selected-doc-subtitle")).toContainText(filename);
  await expect(page.locator("#provider-select")).toHaveValue("fixture");
  await page.getByRole("button", { name: "Extract with AI" }).click();
  await expect(page.locator("#selected-status-badges")).toContainText("needs_review");
}

test("demo-001 — approve PNG invoice and inspect ERP draft", async ({ page }) => {
  await extractDemo(page, "demo-001.png");
  const preview = page.getByRole("img", { name: "demo-001.png" });
  await expect(preview).toBeVisible();
  await expect.poll(() => preview.evaluate((image) => image.naturalWidth)).toBeGreaterThan(0);
  await expect(page.getByLabel("invoice_number", { exact: true })).toHaveValue("DEMO-2026-001");
  await expect(page.getByLabel("total", { exact: true })).toHaveValue("274.00");

  const approve = page.getByRole("button", { name: "Approve" });
  await expect(approve).toBeDisabled();
  await page.getByRole("checkbox", { name: /I have verified/ }).check();
  await approve.click();
  await expect(page.locator("#selected-status-badges")).toContainText("approved");
  await page.getByRole("button", { name: "Export ERP Draft" }).click();
  await expect(page.locator("#selected-status-badges")).toContainText("exported");
  await page.getByRole("button", { name: "ERP Drafts", exact: true }).click();
  await expect(page.locator("#erp-content pre")).toContainText("DEMO-2026-001");
  await expect(page.locator("#erp-content pre")).toContainText("274.00");
});

test("demo-011 — correct supplier name and preserve original AI data", async ({ page }) => {
  await extractDemo(page, "demo-011.pdf");
  const supplier = page.getByLabel("supplier_name", { exact: true });
  await expect(supplier).toHaveValue("Northbridge Office Co.");
  await expect(page.locator("#issues-panel")).toContainText("No arithmetic or business-rule errors detected");

  const reason = "Verified supplier name against the source PDF.";
  await supplier.fill("Northbridge Supply Corp.");
  await page.getByLabel("Reason for edit / rejection / recovery").fill(reason);
  await page.getByRole("button", { name: "Save Review" }).click();
  const auditRow = page.locator("#audit-content").getByRole("row").filter({ hasText: "review_saved" });
  await expect(auditRow.getByRole("cell", { name: reason, exact: true })).toBeVisible();
  await expect(supplier).toHaveValue("Northbridge Supply Corp.");

  await page.getByRole("button", { name: "Original AI Data & Runs" }).click();
  const original = page.locator("#original-content pre");
  await expect(original).toBeVisible();
  await expect(original).toContainText('"supplier_name": "Northbridge Office Co."');
});

test("fixture test report displays denominator and per-document results", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Evaluation Reports" }).click();
  const report = page.locator("#reports-content");
  await expect(report.getByText("Split / Denominator", { exact: true })).toBeVisible();
  await page.getByLabel("Select evaluation report:").selectOption("fixture-test-evaluation.json");

  await expect(report.getByText(/SIMULATED REPORT/)).toBeVisible();
  const cards = report.locator(".metric-card");
  await expect(cards.filter({ hasText: "Split / Denominator" }).locator(".metric-value")).toHaveText("test (15 files)");
  await expect(cards.filter({ hasText: "Critical Header Correct" }).locator(".metric-value")).toHaveText("10/15");
  await expect(cards.filter({ hasText: "All Scored Fields Correct" }).locator(".metric-value")).toHaveText("7/15");
});

test("Archived Gemini baseline report distinguishes unattempted items, quota errors, and cost", async ({ page }) => {
  await page.goto("/");
  await page.getByRole("button", { name: "Evaluation Reports" }).click();
  const report = page.locator("#reports-content");
  await expect(report.getByText("Split / Denominator", { exact: true })).toBeVisible();
  await page.locator("#report-select").selectOption("archived/gemini-dev-v1-part2-evaluation.json");
  await expect(report.locator("h3")).toContainText("gemini-4-hydrogen");
  await expect(report.locator(".alert").filter({ hasText: "ARCHIVED REFERENCE BASELINE" })).toBeVisible();
  await expect(report.locator(".alert").filter({ hasText: /Partial result/ })).toContainText(/13\s+document\(s\) not yet run/);
  await expect(report.getByText("Extraction errors: http_429 × 1.")).toBeVisible();
  const cards = report.locator(".metric-card");
  await expect(cards.filter({ hasText: "Prompt version" }).locator(".metric-value")).toHaveText("invoice-extraction-v1.0");
  await expect(cards.filter({ hasText: "Passed business rules" }).locator(".metric-value")).toHaveText("30/45");
  await expect(cards.filter({ hasText: "Estimated run cost" }).locator(".metric-value")).toHaveText("0");
  await expect(cards.filter({ hasText: "Billed cost" }).locator(".metric-value")).toHaveText("Not reconciled");
  await expect(cards.filter({ hasText: "All Scored Fields Correct" }).locator(".metric-value")).toHaveText("30/45");
});
