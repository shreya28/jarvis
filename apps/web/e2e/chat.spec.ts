import { expect as baseExpect, expectAccessible, test } from "./fixtures";

// Replies involve the API, the database and a model server; on a busy machine that can take a while.
const expect = baseExpect.configure({ timeout: 30_000 });
test.describe.configure({ timeout: 120_000 });

// These run against the scripted, test-only model server (apps/api/tests/e2e_fake_model_server.py),
// never a real model: replies are deterministic.

async function openNewChat(page: import("@playwright/test").Page) {
  await page.goto("/conversations");
  await page.getByRole("button", { name: "New conversation" }).click();
  await expect(page.getByRole("textbox", { name: "Message JARVIS" })).toBeVisible();
}

test("a message streams a reply that is saved with its model and token counts", async ({
  signedIn: page,
  consoleErrors,
  isMobile,
}) => {
  await openNewChat(page);
  const box = page.getByRole("textbox", { name: "Message JARVIS" });
  await box.fill("Hello from the browser test");
  await box.press("Enter");

  await expect(page.getByText("Echo: Hello from the browser test")).toBeVisible();
  await expect(page).toHaveURL(/\/conversations\/[0-9a-f-]{36}$/);
  await expect(page.getByText(/e2e-scripted-model · ollama · 12 in \/ 7 out/)).toBeVisible();
  await expect(page.getByText("free (local)")).toBeVisible();

  // Survives a reload: it was saved by the server, not just shown.
  await page.reload();
  await expect(page.getByText("Echo: Hello from the browser test")).toBeVisible();
  await expectAccessible(page);
  // Phones show the thread or the list, not both.
  if (isMobile) await page.getByRole("button", { name: "Back to conversations" }).click();
  await expect(page.getByRole("link", { name: /Hello from the browser test/ }).first()).toBeVisible();
  expect(consoleErrors).toEqual([]);
});

test("tool use is shown while running and recorded on the reply", async ({ signedIn: page }) => {
  await openNewChat(page);
  const box = page.getByRole("textbox", { name: "Message JARVIS" });
  await box.fill("What time is it?");
  await box.press("Enter");
  await expect(page.getByText("The tool says it is")).toBeVisible();
  await expect(page.getByText("Checked the time")).toBeVisible();
});

test("stop ends a reply early and keeps what was written", async ({ signedIn: page }) => {
  await openNewChat(page);
  const box = page.getByRole("textbox", { name: "Message JARVIS" });
  await box.fill("slow please");
  await box.press("Enter");
  await expect(page.getByText(/word2 /)).toBeVisible();
  await page.getByRole("button", { name: "Stop reply" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Stopped before the reply finished." })).toBeVisible();
  await expect(page.getByText(/word0 word1/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Send message" })).toBeVisible();
});

test("conversations can be renamed, searched and deleted after confirming", async ({ signedIn: page }) => {
  await openNewChat(page);
  const box = page.getByRole("textbox", { name: "Message JARVIS" });
  await box.fill("Plan for the weekend");
  await box.press("Enter");
  await expect(page.getByText("Echo: Plan for the weekend")).toBeVisible();

  await page.getByRole("button", { name: "Rename conversation" }).click();
  const title = page.getByRole("textbox", { name: "Conversation title" });
  await title.fill("Weekend trip");
  await title.press("Enter");
  await expect(page.getByRole("heading", { level: 2, name: "Weekend trip" })).toBeVisible();

  const search = page.getByRole("searchbox", { name: "Search conversations" });
  if (await search.isVisible()) {
    await search.fill("weekend");
    await expect(page.getByRole("link", { name: /Weekend trip/ })).toBeVisible();
    await search.fill("");
  }

  await page.getByRole("button", { name: "Delete conversation" }).click();
  const dialog = page.getByRole("alertdialog", { name: "Delete this conversation?" });
  await expect(dialog).toContainText("cannot be undone");
  await dialog.getByRole("button", { name: "Cancel" }).click();
  await expect(dialog).toBeHidden();

  await page.getByRole("button", { name: "Delete conversation" }).click();
  await page.getByRole("button", { name: "Delete permanently" }).click();
  await expect(page).toHaveURL(/\/conversations$/);
  await expect(page.getByRole("link", { name: /Weekend trip/ })).toHaveCount(0);
});

test("integrations and settings show honest provider status", async ({ signedIn: page }) => {
  await page.goto("/integrations");
  const ollama = page.getByRole("listitem").filter({ hasText: "Ollama (local models)" });
  await expect(ollama).toContainText("1 model available");
  // Tests run with no cloud keys, so the cloud providers must say so.
  await expect(page.getByRole("listitem").filter({ hasText: "Google Gemini" })).toContainText("Not configured");

  await page.goto("/settings");
  const picker = page.getByRole("combobox", { name: "Default model" });
  await expect(picker.locator("option", { hasText: "e2e-scripted-model" })).toHaveCount(1);
  // Toggle so the choice really changes (the other project may have saved it already).
  const target = (await picker.inputValue()) === "ollama:e2e-scripted-model" ? "" : "ollama:e2e-scripted-model";
  await picker.selectOption(target);
  await Promise.all([
    page.waitForResponse((r) => r.url().includes("/api/v1/settings") && r.request().method() === "PATCH"),
    page.getByRole("button", { name: "Save model choices" }).click(),
  ]);
  await page.reload();
  await expect(page.getByRole("combobox", { name: "Default model" })).toHaveValue(target);
  await expect(page.getByRole("table", { name: "Token use by model" })).toBeVisible();
});
