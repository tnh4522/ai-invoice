const { readFile } = require("node:fs/promises");
const path = require("node:path");
const { test, expect } = require("@playwright/test");

test("Interactive SVG bounding box overlay, confidence badges, and report comparison", async ({ page, request }) => {
  const buffer = await readFile(path.join(__dirname, "../../dataset/dev/dev-003.pdf"));
  const upload = await request.post("/api/documents", {
    multipart: { file: { name: "dev-003.pdf", mimeType: "application/pdf", buffer } },
  });
  expect(upload.ok()).toBeTruthy();
  const { document: doc } = await upload.json();

  const ext = await request.post(`/api/documents/${doc.id}/extract`, {
    data: { provider: "fixture", expected_revision: doc.revision },
  });
  expect(ext.ok()).toBeTruthy();
  const extracted = (await ext.json()).document;

  // Inject grounded bbox + confidence via review API to verify overlay & badge rendering.
  const data = structuredClone(extracted.current_data);
  data.evidence = [
    {
      field: "total",
      page: 1,
      quote: "Total USD 458.76",
      bbox: [620, 420, 910, 460],
      confidence: 0.62,
      source: "pdf_text",
    },
    {
      field: "invoice_number",
      page: 1,
      quote: data.invoice_number,
      bbox: [700, 120, 880, 145],
      confidence: 0.97,
      source: "pdf_text",
    },
  ];
  const saved = await request.patch(`/api/documents/${doc.id}/review`, {
    data: { expected_revision: extracted.revision, reason: "Add bbox evidence for UI test", data },
  });
  expect(saved.ok()).toBeTruthy();

  await page.goto("/");
  await page.locator(`[data-doc-id="${doc.id}"]`).click();
  await expect(page.locator("#preview-toolbar")).toBeVisible();
  const rects = page.locator("svg.bbox-overlay rect.bbox-rect");
  await expect(rects).toHaveCount(2);

  // Low confidence badge (<70%) for total and high (>=90%) for invoice_number.
  await expect(page.locator('[data-conf-for="total"] .conf-low')).toContainText("62%");
  await expect(page.locator('[data-conf-for="invoice_number"] .conf-high')).toContainText("97%");
  await expect(page.locator("#issues-panel")).toContainText("Low model confidence");

  // Clicking the bbox focuses the total field input.
  await page.locator('svg.bbox-overlay rect[data-field="total"]').click();
  await expect(page.getByLabel("total", { exact: true })).toBeFocused();

  // Toggling boxes hides overlay rectangles.
  await page.locator("#toggle-bboxes").uncheck();
  await expect(rects).toHaveCount(0);

  // Report comparison tab compares fixture dev vs archived Gemini baseline.
  await page.getByRole("button", { name: "Evaluation Reports" }).click();
  await page.locator("#report-select").selectOption("fixture-dev-evaluation.json");
  await page.locator("#report-compare-select").selectOption("archived/gemini-dev-v1-part4-evaluation.json");
  await page.getByRole("button", { name: "Compare", exact: true }).click();
  await expect(page.locator("#reports-compare-content")).toContainText("Delta (B - A)");
  await expect(page.locator("#reports-compare-content")).toContainText("all_scored_rate");
});
