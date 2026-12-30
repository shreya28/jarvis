import { expect as baseExpect, expectAccessible, test } from "./fixtures";

// Checkpoint 18 (browser part): add a task follow-up monitor (created switched off), run it on demand against an
// overdue task, see what it found, and check that a website monitor cannot be switched on until the owner grants
// web access. Nothing here reaches the internet: the website monitor is never run.
const expect = baseExpect.configure({ timeout: 20_000 });
test.describe.configure({ mode: "serial", timeout: 120_000 });

async function auth(page: import("@playwright/test").Page): Promise<Record<string, string>> {
  const token = (await (await page.request.post("/api/v1/auth/refresh")).json()).access_token as string;
  return { Authorization: `Bearer ${token}` };
}

test("adds monitors switched off, runs one on demand and respects data access", async (
  { signedIn: page, consoleErrors },
  testInfo,
) => {
  test.skip(testInfo.project.name !== "desktop", "one owner's monitors are shared across projects");
  const h = await auth(page);
  // Start clean: earlier runs may have left monitors behind.
  for (const m of await (await page.request.get("/api/v1/proactive/monitors", { headers: h })).json()) {
    await page.request.delete(`/api/v1/proactive/monitors/${m.id}`, { headers: h });
  }
  await page.request.patch("/api/v1/proactive/prefs", { headers: h, data: { background: true, sources: { web: false } } });
  const yesterday = new Date(Date.now() - 86_400_000).toISOString().slice(0, 10);
  const title = `E2E overdue ${Date.now()}`;
  const task = await page.request.post("/api/v1/productivity/tasks", { headers: h, data: { title, due_on: yesterday } });
  expect(task.status()).toBe(201);

  await page.goto("/proactive");
  await expect(page.getByRole("heading", { name: "Proactive", level: 1 })).toBeVisible();
  await expect(page.getByText("No monitors yet")).toBeVisible();

  await page.getByLabel("What to watch").selectOption({ label: "Task follow-ups" });
  await page.getByRole("button", { name: "Add monitor" }).click();
  const monitors = page.getByRole("list").filter({ hasText: "Task follow-ups" }).first();
  await expect(monitors.getByText("daily at 18:00")).toBeVisible();
  await expect(monitors.getByRole("switch", { name: "Off" })).toBeVisible();

  await monitors.getByRole("button", { name: "Run now" }).click();
  await expect(page.getByRole("status").filter({ hasText: "1 new" })).toBeVisible();
  await expect(page.getByText(`Overdue: ${title}`).first()).toBeVisible();
  await monitors.getByRole("button", { name: "History" }).click();
  await expect(page.getByRole("list", { name: "Recent runs" }).getByText("run by you")).toBeVisible();

  await page.getByLabel("What to watch").selectOption({ label: "Website monitoring" });
  await page.getByLabel("Page address").fill("https://example.org/notice");
  await page.getByRole("button", { name: "Add monitor" }).click();
  await expect(page.getByText("Needs data access to Websites.")).toBeVisible();
  await expect(page.getByRole("switch", { name: "Off" }).last()).toBeDisabled();
  await page.getByRole("switch", { name: "Websites" }).click();
  await expect(page.getByText("Needs data access to Websites.")).toHaveCount(0);
  await expectAccessible(page);

  // Clean up: nothing keeps running after the test. The page has refreshed its session since, so get a new token.
  const h2 = await auth(page);
  const left = await page.request.get("/api/v1/proactive/monitors", { headers: h2 });
  expect(left.ok()).toBe(true);
  for (const m of (await left.json()) as { id: string }[]) {
    expect((await page.request.delete(`/api/v1/proactive/monitors/${m.id}`, { headers: h2 })).ok()).toBe(true);
  }
  await page.request.patch("/api/v1/proactive/prefs", { headers: h2, data: { sources: { web: false } } });
  await page.request.delete(`/api/v1/productivity/tasks/${(await task.json()).id}`, { headers: h2 });
  expect(consoleErrors).toEqual([]);
});
