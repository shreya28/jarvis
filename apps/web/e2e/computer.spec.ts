import { expect as baseExpect, expectAccessible, test } from "./fixtures";

// Checkpoint 10 (browser part): the Browser Agent drives real headless Chromium. The scripted model server
// (tests/e2e_fake_model_server.py) plays the agent and also serves the sample notes page on 127.0.0.1, so
// nothing leaves the machine. The typing, the press and the checks are real; so are the screenshots.
// The desktop part (apps, files, commands) is covered by apps/api/tests/test_computer.py on Windows.
const expect = baseExpect.configure({ timeout: 45_000 });
test.describe.configure({ timeout: 180_000 });

async function auth(page: import("@playwright/test").Page): Promise<Record<string, string>> {
  const token = (await (await page.request.post("/api/v1/auth/refresh")).json()).access_token as string;
  return { Authorization: `Bearer ${token}` };
}

test.beforeEach(async ({ signedIn: page }) => {
  // Every test starts with computer use off, as a new owner would.
  await page.request.put("/api/v1/computer/settings", { data: { enabled: false }, headers: await auth(page) });
});

test("computer use is off until turned on, acts with verified evidence, and stops at once", async ({ signedIn: page, consoleErrors }) => {
  await page.goto("/computer");
  await expect(page.getByRole("heading", { name: "Computer use", exact: true })).toBeVisible();
  const status = page.getByRole("status", { name: "Computer use status" });
  await expect(status).toContainText("Off. JARVIS will not operate the browser or the desktop.");
  await expect(page.getByText("L4", { exact: true })).toBeVisible(); // the permission tiers are explained
  await expectAccessible(page);

  await page.getByRole("switch", { name: "Let JARVIS operate this computer" }).click();
  await expect(status).toContainText("On.");

  await page.goto("/agents");
  await page.getByLabel("What should the agents do?").fill("Save 'Buy milk' on my notes page");
  await page.getByRole("button", { name: "Start" }).click();
  const detail = page.getByRole("region", { name: "Run details" });
  await expect(detail.getByRole("status").first()).toHaveText("Done", { timeout: 90_000 });
  await expect(detail.getByRole("listitem", { name: "Step s1: Browser Agent" })).toContainText("Done");

  await page.goto("/computer");
  // Newest first: this run's three actions (earlier runs of this spec may be further down).
  const rows = page.getByRole("list", { name: "Computer actions" }).locator(":scope > li");
  const [click, typed, opened] = [rows.nth(0), rows.nth(1), rows.nth(2)];
  await expect(opened).toContainText("Open http://127.0.0.1:");
  await expect(typed).toContainText("Type into “Note”");
  await expect(typed).toContainText("✓ a field holds “Buy milk”");
  await expect(click).toContainText("✓ text “Saved: Buy milk” is shown");
  for (const row of [click, typed, opened]) {
    await expect(row).toContainText("Done · verified");
    await expect(row.getByRole("link", { name: "From an agent run" })).toBeVisible();
  }
  await click.getByRole("button", { name: "Show screenshot" }).click();
  await expect(page.getByRole("img", { name: "What JARVIS saw after this action" })).toBeVisible();
  await expectAccessible(page);

  // The emergency stop: off at once, the session ends, the browser closes.
  await page.getByRole("button", { name: "Stop now" }).click();
  await expect(status).toContainText("Off.");
  await expect(page.getByText("Last session stopped by the owner.")).toBeVisible();
  await expect(page.getByText("Browser closed")).toBeVisible();
  expect(consoleErrors).toEqual([]);
});
