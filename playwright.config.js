const { defineConfig } = require("@playwright/test");

const python = process.env.INVOICE_E2E_PYTHON;
if (!python) {
  throw new Error("Start the isolated test server with python tests/run_e2e.py.");
}
const baseURL = "http://127.0.0.1:" + process.env.INVOICE_INTAKE_PORT;

module.exports = defineConfig({
  testDir: "./tests/e2e",
  workers: 1,
  forbidOnly: !!process.env.CI,
  reporter: [["list"], ["html", { open: "never" }]],
  use: {
    baseURL,
    browserName: "chromium",
    screenshot: "only-on-failure",
    trace: "retain-on-failure",
  },
  webServer: {
    command: `"${python}" -m invoice_intake`,
    url: `${baseURL}/api/health`,
    reuseExistingServer: false,
    stderr: "pipe",
    timeout: 30000,
  },
});
