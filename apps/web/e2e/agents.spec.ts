import { expect as baseExpect, expectAccessible, test } from "./fixtures";

// Agents run against the scripted model server: a normal goal is planned as Research + Productivity in
// parallel, then Document; a goal with "forget" makes the Memory Agent ask to delete a memory (L3).
const expect = baseExpect.configure({ timeout: 30_000 });
test.describe.configure({ timeout: 150_000 });

async function auth(page: import("@playwright/test").Page): Promise<Record<string, string>> {
  const token = (await (await page.request.post("/api/v1/auth/refresh")).json()).access_token as string;
  return { Authorization: `Bearer ${token}` };
}

test.beforeEach(async ({ signedIn: page }) => {
  // Each test starts with nothing in flight: stop any run left waiting by an earlier test.
  const headers = await auth(page);
  const runs = (await (await page.request.get("/api/v1/agents/runs", { headers })).json()).items as { id: string; status: string }[];
  for (const r of runs.filter((x) => !["completed", "failed", "cancelled"].includes(x.status))) {
    await page.request.post(`/api/v1/agents/runs/${r.id}/cancel`, { headers });
  }
  await page.request.patch("/api/v1/settings", { data: { agents_auto_reversible: true }, headers });
});

test("registry shows all fifteen agents honestly", async ({ signedIn: page, consoleErrors }) => {
  await page.goto("/agents");
  await page.getByRole("radio", { name: "All agents" }).click();
  const list = page.getByRole("list", { name: "Agents" });
  await expect(list.getByRole("listitem").filter({ has: page.getByRole("heading") })).toHaveCount(15);
  const career = list.getByRole("listitem", { name: "Career Agent" });
  await expect(career).toContainText("Limited");
  await expect(career).toContainText("LinkedIn's API is partner-only");
  const commerce = list.getByRole("listitem", { name: "Commerce Agent" });
  await expect(commerce).toContainText("Limited");
  await expect(commerce).toContainText("connect your Swiggy account");
  await expect(commerce).toContainText("Blinkit has no authorised access");
  await expect(list.getByRole("listitem", { name: "Memory Agent" })).toContainText("Live");
  await expectAccessible(page);
  expect(consoleErrors).toEqual([]);
});

test("three agents plan, run in parallel, hand over and get reviewed", async ({ signedIn: page, consoleErrors }) => {
  await page.goto("/agents");
  await page.getByLabel("What should the agents do?").fill("Plan my workouts for next week");
  await page.getByRole("button", { name: "Start" }).click();

  const detail = page.getByRole("region", { name: "Run details" });
  await expect(detail.getByRole("status").first()).toHaveText("Done");
  await expect(detail).toContainText("Stage 1 · 2 agents in parallel");
  await expect(detail.getByRole("listitem", { name: "Step s1: Research Agent" })).toContainText("Done");
  const s2 = detail.getByRole("listitem", { name: "Step s2: Productivity Agent" });
  await expect(s2.getByRole("list", { name: "Tool calls in s2" })).toContainText("create_reminder");
  await expect(s2).toContainText("ran");
  await expect(detail.getByRole("listitem", { name: "Step s3: Document Agent" })).toContainText("Uses results from s1, s2");
  await expect(detail).toContainText("QA Agent checked s1, s2, s3: approved");
  await expect(detail).toContainText("Your week is planned and the reminder is set.");
  await expectAccessible(page);

  // The reminder the Productivity Agent created is a real notification.
  await page.goto("/notifications");
  await expect(page.getByText("Morning workout").first()).toBeVisible();
  expect(consoleErrors).toEqual([]);
});

test("a destructive action waits for approval, then runs once", async ({ signedIn: page, consoleErrors }) => {
  const headers = await auth(page);
  await page.request.post("/api/v1/memory/forget-all", { data: { confirm: "DELETE ALL MEMORIES" }, headers });
  const add = await page.request.post("/api/v1/memory/items", {
    data: { kind: "fact", subject: "home city", content: "Lives in Chennai." },
    headers,
  });
  expect(add.status()).toBe(201);

  await page.goto("/agents");
  await page.getByLabel("What should the agents do?").fill("Forget where I live");
  await page.getByRole("button", { name: "Start" }).click();
  const detail = page.getByRole("region", { name: "Run details" });
  await expect(detail.getByRole("status").first()).toHaveText("Waiting for you");
  const card = detail.getByRole("article", { name: /Approval request: Permanently delete the memory/ });
  await expect(card).toContainText("L3");
  await expectAccessible(page);

  // Nothing was deleted yet.
  const memories = async () => {
    const res = await page.request.get("/api/v1/memory/items", { headers: await auth(page) });
    expect(res.status(), await res.text()).toBe(200);
    return ((await res.json()).items as unknown[]).length;
  };
  expect(await memories()).toBe(1);

  // The sidebar shows the approval waiting (desktop) and the inbox lists it.
  await page.getByRole("radio", { name: /Approvals \(1\)/ }).click();
  const inbox = page.getByRole("region", { name: "Waiting for your approval" });
  await inbox.getByRole("button", { name: "Review and approve" }).click();
  const dialog = page.getByRole("alertdialog", { name: "Approve this action?" });
  await expect(dialog).toContainText("This cannot be undone.");
  await dialog.getByRole("button", { name: "Approve" }).click();
  await expect(inbox).toContainText("Nothing is waiting for you");

  await page.getByRole("radio", { name: "Runs" }).click();
  await expect(detail.getByRole("status").first()).toHaveText("Done");
  await expect(detail).toContainText("Approved and done");
  expect(await memories()).toBe(0);
  // The test itself refreshes the session to check memories through the API, which retires the page's access
  // token; the page's single 401 and silent refresh after that is expected. Anything else is a failure.
  expect(consoleErrors.filter((e) => !e.includes("status of 401"))).toEqual([]);
});
