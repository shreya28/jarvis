import { defineConfig, devices } from "@playwright/test";

/**
 * End-to-end tests drive the real web app and API. They must run against the TEST database:
 * use scripts/e2e.ps1, which resets jarvis_test and starts the API with JARVIS_ENV=test.
 * Never point these tests at your real data; they create and delete an owner account.
 */
export default defineConfig({
  testDir: "./e2e",
  timeout: 60_000,
  expect: { timeout: 10_000 },
  fullyParallel: false,
  workers: 1,
  retries: 0,
  reporter: [["list"]],
  use: {
    baseURL: process.env.E2E_BASE_URL ?? "http://127.0.0.1:3040",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    // A fake microphone (a steady tone) so voice tests need no hardware and no permission prompt.
    permissions: ["microphone"],
    launchOptions: { args: ["--use-fake-ui-for-media-stream", "--use-fake-device-for-media-stream"] },
  },
  projects: [
    { name: "setup", testMatch: /global\.setup\.ts/ },
    {
      name: "desktop",
      dependencies: ["setup"],
      use: { ...devices["Desktop Chrome"], viewport: { width: 1440, height: 900 } },
    },
    { name: "mobile", dependencies: ["setup"], use: { ...devices["Pixel 7"] } },
  ],
});
