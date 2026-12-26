import { defineConfig, devices } from "@playwright/test";

// Smoke tests run against a live API + MCP stack (connected like production); only the LLM is a
// local deterministic mock so no GPU or paid model is involved. See e2e/README.md.
const WEB_URL = process.env.E2E_BASE_URL ?? "http://localhost:3000";

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  timeout: 90_000,
  expect: { timeout: 20_000 },
  reporter: process.env.CI ? [["github"], ["html", { open: "never" }]] : [["list"]],
  globalSetup: "./e2e/global-setup.ts",
  use: {
    baseURL: WEB_URL,
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
  },
  projects: [{ name: "chromium", use: { ...devices["Desktop Chrome"] } }],
  webServer: [
    {
      command: "node e2e/mock-ollama.mjs",
      url: "http://127.0.0.1:11555/api/tags",
      reuseExistingServer: true,
    },
    {
      command: "npm run dev",
      url: WEB_URL,
      reuseExistingServer: true,
      timeout: 120_000,
    },
  ],
});
