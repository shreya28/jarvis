import { expect as baseExpect, expectAccessible, test } from "./fixtures";

// Checkpoint 16 (browser part, calendar demo): connect Google Calendar through its own consent (calendar events
// only), see the week, add an event without emailing anyone, add tasks and a reminder, plan the tasks around the
// calendar and put them on it, and turn an automation on and off. Google is tests/fake_gmail.py on 11510 with
// invented events; it proves JARVIS's side only. A real calendar needs the owner's consent (README, Productivity).
const expect = baseExpect.configure({ timeout: 20_000 });
test.describe.configure({ mode: "serial", timeout: 150_000 });

async function auth(page: import("@playwright/test").Page): Promise<Record<string, string>> {
  const token = (await (await page.request.post("/api/v1/auth/refresh")).json()).access_token as string;
  return { Authorization: `Bearer ${token}` };
}

function local(daysAhead: number, hour: number): string {
  const d = new Date();
  d.setDate(d.getDate() + daysAhead);
  d.setHours(hour, 0, 0, 0);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(hour)}:00`;
}

test("connects the calendar, plans tasks onto it and keeps automations off until asked", async ({
  signedIn: page,
  consoleErrors,
}, testInfo) => {
  test.skip(testInfo.project.name !== "desktop", "one owner shares the calendar across projects");
  const h = await auth(page);
  await page.request.post("/api/v1/productivity/erase", { headers: h, data: { confirm: "ERASE PRODUCTIVITY DATA" } });
  await page.request.put("/api/v1/productivity/preferences", {
    headers: h,
    data: { work_start: "00:00", work_end: "23:59", work_days: [0, 1, 2, 3, 4, 5, 6] },
  });

  await page.goto("/productivity");
  await expect(page.getByRole("heading", { name: "Productivity", exact: true })).toBeVisible();
  await expect(page.getByText("No automations are on.")).toBeVisible();
  await expect(page.getByText("JARVIS asks only for calendar events")).toBeVisible();
  await expectAccessible(page);

  // Connect: JARVIS → (stand-in) Google consent for calendar.events → back with the outcome.
  await page.getByRole("button", { name: "Connect Google Calendar" }).click();
  await page.waitForURL("**/productivity");
  await expect(page.getByRole("status").filter({ hasText: "Google Calendar is connected" })).toBeVisible();
  const calendar = page.locator("section").filter({ has: page.getByRole("heading", { name: "Next 7 days" }) });
  await expect(calendar).toContainText("owner.mail@example.com · Asia/Kolkata");
  await expect(calendar).toContainText("Project review");
  await expect(calendar).toContainText("Office holiday");

  // Add an event; with a guest the invitation switch appears and stays off unless chosen.
  await calendar.getByLabel("Title").fill("Thesis writing block");
  await calendar.getByLabel("Starts").fill(local(2, 15));
  await calendar.getByLabel("Ends").fill(local(2, 16));
  await calendar.getByLabel("Guests (optional)").fill("not-an-email");
  await expect(calendar.getByText("“not-an-email” is not an email address.")).toBeVisible();
  await calendar.getByLabel("Guests (optional)").fill("");
  await calendar.getByRole("button", { name: "Add to calendar" }).click();
  const added = calendar.getByRole("listitem").filter({ hasText: "Thesis writing block" }).first();
  await expect(added).toContainText("Added by JARVIS");

  // Tasks and a reminder.
  await page.getByLabel("New task").fill("Prepare viva slides");
  await page.getByLabel("Priority").selectOption("high");
  await page.getByLabel("Minutes").fill("60");
  await page.getByRole("button", { name: "Add", exact: true }).click();
  await expect(page.getByRole("checkbox", { name: "Mark “Prepare viva slides” as done" })).toBeVisible();
  await page.getByLabel("Remind me to").fill("Call the guide");
  await page.getByLabel("When").fill(local(1, 9));
  await page.getByRole("button", { name: "Add reminder" }).click();
  await expect(page.getByText("Call the guide")).toBeVisible();

  // Plan: the proposal places the task in free time; applying adds it to the calendar.
  await page.getByRole("button", { name: "Propose a schedule" }).click();
  const plan = page.locator("section").filter({ has: page.getByRole("heading", { name: "Plan my tasks" }) });
  await expect(plan).toContainText("Prepare viva slides");
  await expect(plan).toContainText("60 min");
  await plan.getByRole("switch", { name: "Also add them to Google Calendar" }).click();
  await plan.getByRole("button", { name: "Apply this schedule" }).click();
  await expect(plan.getByRole("status")).toHaveText("1 task(s) scheduled and added to your calendar.");
  await expect(page.getByText("· on your calendar")).toBeVisible();
  await expectAccessible(page);

  // Delete the event added earlier: confirmed, guests not emailed.
  await page.reload();
  const again = page.locator("section").filter({ has: page.getByRole("heading", { name: "Next 7 days" }) });
  await again.getByRole("button", { name: "Delete event “Thesis writing block”" }).first().click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Delete event" }).click();
  await expect(page.getByRole("alertdialog")).toHaveCount(0);

  // Automations: nothing runs until the owner turns one on, and the page says exactly what will run.
  await page.getByRole("switch", { name: "Daily briefing" }).click();
  await expect(page.getByText(/Will run: A briefing notification every day after 08:00\./)).toBeVisible();
  await page.getByRole("switch", { name: "Daily briefing" }).click();
  await expect(page.getByText("No automations are on.")).toBeVisible();

  await page.request.delete("/api/v1/productivity/calendar/account", { headers: await auth(page) });
  expect(consoleErrors).toEqual([]);
});
