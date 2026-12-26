import { expect as baseExpect, expectAccessible, test } from "./fixtures";

// Checkpoint 11 (browser part): Gmail against tests/fake_gmail.py, a local stand-in for Google with an invented
// inbox (started by scripts/e2e.ps1 and CI on 127.0.0.1:11510). The OAuth redirect, the sync, the triage, the
// draft and the confirmation are JARVIS's real code paths; Google itself is simulated, so this proves JARVIS's
// side only. A real inbox needs the owner's own Google OAuth client (README, Gmail).
const expect = baseExpect.configure({ timeout: 20_000 });
test.describe.configure({ timeout: 120_000 });

async function auth(page: import("@playwright/test").Page): Promise<Record<string, string>> {
  const token = (await (await page.request.post("/api/v1/auth/refresh")).json()).access_token as string;
  return { Authorization: `Bearer ${token}` };
}

test.beforeEach(async ({ signedIn: page }) => {
  // Start disconnected, as a new owner would (409 when already disconnected is fine).
  await page.request.delete("/api/v1/mail/account", { headers: await auth(page) });
});

test("connects Gmail, triages, drafts with a placeholder guard, sends only after confirming, disconnects", async ({
  signedIn: page,
  consoleErrors,
}) => {
  await page.goto("/mail");
  await expect(page.getByRole("heading", { name: "Mail", exact: true })).toBeVisible();
  await expect(page.getByText("Nothing is ever sent unless you press Send")).toBeVisible();
  await expectAccessible(page);

  // Connect: JARVIS → (stand-in) Google consent → back to /mail with the outcome.
  await page.getByRole("button", { name: "Connect Gmail" }).click();
  await page.waitForURL("**/mail");
  await expect(page.getByRole("status").filter({ hasText: "Gmail is connected" })).toBeVisible();
  await expect(page.getByText("owner.mail@example.com")).toBeVisible();

  // The first sync runs by itself; the coordinator's email is high priority with a deadline.
  const attention = page.locator("section").filter({ has: page.getByRole("heading", { name: "Needs your attention" }) });
  const coordinator = attention.getByRole("button", { name: /Re: Internship report submission/ });
  await expect(coordinator).toBeVisible();
  await expect(coordinator).toContainText("High priority");
  await expect(coordinator).toContainText("Needs reply");
  await expect(coordinator).toContainText("Why:");

  // Live Gmail search.
  await page.getByLabel("Search Gmail").fill("internship");
  await page.getByLabel("Search Gmail").press("Enter");
  await expect(page.getByText(/result(s)? from Gmail/)).toBeVisible();
  await expect(page.getByRole("button", { name: /Summer internship opening/ })).toBeVisible();

  // Read the thread (live) and write a reply that still needs a fact from the owner.
  await coordinator.click();
  await expect(page.getByRole("heading", { name: "Internship report submission" })).toBeVisible();
  await expect(page.getByText(/Deadline \d{4}-\d{2}-\d{2}/).first()).toBeVisible();
  await page.getByLabel("Reply", { exact: true }).fill("Thank you, Ma'am. My project title is [CONFIRM: final title].");
  await page.getByRole("button", { name: "Save as my reply" }).click();
  await expect(page.getByText("Draft saved below and in your Gmail drafts. It has not been sent.")).toBeVisible();

  const draft = page.locator("li").filter({ hasText: "To coordinator@college.example.edu" });
  await expect(draft.getByText("Has [CONFIRM] placeholders")).toBeVisible();
  await expect(draft.getByRole("button", { name: "Send…" })).toBeDisabled();
  await expect(draft.getByText("Fill in or remove every [CONFIRM: …] placeholder first.")).toBeVisible();

  await draft.getByLabel("Message").fill("Thank you, Ma'am. My project title is Crop Yield Forecasting.");
  await expect(draft.getByText("Save your changes first.")).toBeVisible();
  await draft.getByRole("button", { name: "Save", exact: true }).click();
  await expect(draft.getByText("Has [CONFIRM] placeholders")).toBeHidden();

  // Sending asks first, naming the recipient and subject.
  await draft.getByRole("button", { name: "Send…" }).click();
  const dialog = page.getByRole("alertdialog", { name: "Send this email?" });
  await expect(dialog).toContainText("coordinator@college.example.edu");
  await expect(dialog).toContainText("Re: Internship report submission");
  await expectAccessible(page);
  await dialog.getByRole("button", { name: "Send email" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByText("To coordinator@college.example.edu")).toBeHidden(); // sent: no longer a draft

  // Disconnect revokes and forgets.
  await page.getByRole("button", { name: "Disconnect" }).click();
  await page.getByRole("alertdialog", { name: "Disconnect Gmail?" }).getByRole("button", { name: "Disconnect" }).click();
  await expect(page.getByRole("button", { name: "Connect Gmail" })).toBeVisible();

  expect(consoleErrors).toEqual([]);
});
