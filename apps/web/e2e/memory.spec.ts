import { readFile } from "node:fs/promises";
import { expect as baseExpect, expectAccessible, test } from "./fixtures";

// Memory runs against the scripted model server (which "learns" from "I live in X" and answers "where
// do I live" only from the memories the API puts in its prompt) and offline hash embeddings.
const expect = baseExpect.configure({ timeout: 20_000 });
test.describe.configure({ timeout: 120_000 });

/** Console errors other than the 422s a test provokes on purpose (refused data, wrong passphrase). */
function unexpected(errors: string[]): string[] {
  return errors.filter((e) => !e.includes("status of 422"));
}

async function token(page: import("@playwright/test").Page): Promise<string> {
  return (await (await page.request.post("/api/v1/auth/refresh")).json()).access_token as string;
}

test.beforeEach(async ({ signedIn: page }) => {
  const auth = { Authorization: `Bearer ${await token(page)}` };
  const res = await page.request.post("/api/v1/memory/forget-all", { data: { confirm: "DELETE ALL MEMORIES" }, headers: auth });
  expect(res.status()).toBe(200);
  await page.request.patch("/api/v1/settings", { data: { use_memory: true, learn_from_conversations: true }, headers: auth });
});

test("add, find, edit with history, pin and delete a memory", async ({ signedIn: page, consoleErrors }) => {
  await page.goto("/memory");
  await expect(page.getByText("JARVIS doesn’t remember anything yet")).toBeVisible();
  await expectAccessible(page);

  await page.getByRole("button", { name: "Add memory" }).click();
  const form = page.getByRole("form", { name: "Add a memory" });
  await form.getByLabel("Kind").selectOption("preference");
  await form.getByLabel("About").fill("coffee");
  await form.getByLabel("What to remember").fill("Prefers filter coffee.");
  await form.getByRole("button", { name: "Remember this" }).click();
  const card = page.getByRole("listitem", { name: "Memory: coffee" });
  await expect(card).toContainText("Prefers filter coffee.");
  await expect(card).toContainText("Added by you");

  // Sensitive data is refused with a clear reason.
  await page.getByRole("button", { name: "Add memory" }).click();
  await form.getByLabel("About").fill("bank");
  await form.getByLabel("What to remember").fill("My UPI PIN is 4321");
  await form.getByRole("button", { name: "Remember this" }).click();
  await expect(form.getByRole("alert")).toContainText("never stores");
  await form.getByRole("button", { name: "Cancel" }).click();

  // Edit keeps the old version.
  await card.getByRole("button", { name: "Edit coffee" }).click();
  await page.getByRole("form", { name: "Edit memory" }).getByLabel("What to remember").fill("Prefers strong filter coffee, little sugar.");
  await page.getByRole("button", { name: "Save changes" }).click();
  await expect(card).toContainText("version 2");
  await card.getByRole("button", { name: "History of coffee" }).click();
  const history = card.getByRole("list", { name: "Version history" });
  await expect(history).toContainText("Prefers filter coffee.");
  await expect(history).toContainText("Edited by you");

  await card.getByRole("button", { name: "Pin coffee" }).click();
  await expect(card).toContainText("Pinned");

  await page.getByRole("searchbox", { name: "Search memories" }).fill("sugar");
  await expect(page.getByText("1 relevant")).toBeVisible();
  await page.getByRole("searchbox", { name: "Search memories" }).fill("");

  await card.getByRole("button", { name: "Delete coffee" }).click();
  const dialog = page.getByRole("alertdialog", { name: "Delete this memory?" });
  await expect(dialog).toContainText("cannot be undone");
  await dialog.getByRole("button", { name: "Delete permanently" }).click();
  await expect(page.getByText("JARVIS doesn’t remember anything yet")).toBeVisible();
  expect(unexpected(consoleErrors)).toEqual([]);
});

test("learns from a conversation and uses it later, visibly", async ({ signedIn: page, consoleErrors }) => {
  await page.goto("/conversations");
  await page.getByRole("button", { name: "New conversation" }).click();
  const box = page.getByRole("textbox", { name: "Message JARVIS" });
  await box.fill("I live in Coimbatore");
  await box.press("Enter");
  await expect(page.getByText("Echo: I live in Coimbatore")).toBeVisible();

  // Learning happens in the background after the reply.
  await expect(async () => {
    await page.goto("/memory");
    await expect(page.getByRole("listitem", { name: "Memory: home city" })).toBeVisible({ timeout: 2_000 });
  }).toPass({ timeout: 30_000 });
  const card = page.getByRole("listitem", { name: "Memory: home city" });
  await expect(card).toContainText("Lives in Coimbatore.");
  await expect(card.getByRole("link", { name: "Learned from a conversation" })).toBeVisible();

  await page.goto("/conversations");
  await page.getByRole("button", { name: "New conversation" }).click();
  await box.fill("Where do I live?");
  await box.press("Enter");
  await expect(page.getByText("You told me: Lives in Coimbatore.")).toBeVisible();
  const used = page.getByRole("button", { name: /Used 1 memory/ }).locator("visible=true").first();
  await used.click();
  await expect(page.getByText("home city: Lives in Coimbatore.").locator("visible=true").first()).toBeVisible();

  // Past-conversation search finds the original message.
  await page.goto("/memory");
  await page.getByRole("radio", { name: "Past conversations" }).click();
  await page.getByRole("searchbox", { name: "Search past conversations" }).fill("Coimbatore");
  await expect(page.getByRole("link", { name: /I live in Coimbatore/ }).first()).toBeVisible();
  expect(consoleErrors).toEqual([]);
});

test("dates, links, duplicates, timeline and connections", async ({ signedIn: page, consoleErrors }) => {
  await page.goto("/memory");
  await page.getByRole("button", { name: "Add memory" }).click();
  const form = page.getByRole("form", { name: "Add a memory" });
  await form.getByLabel("Kind").selectOption("date");
  await form.getByLabel("About").fill("sister's birthday");
  await form.getByLabel("What to remember").fill("Sister Priya's birthday.");
  await form.getByLabel("Date (optional)").fill("2027-03-14");
  await form.getByLabel("People, projects or places (optional)").fill("Priya, Delhi");
  await form.getByRole("button", { name: "Remember this" }).click();
  const card = page.getByRole("listitem", { name: "Memory: sister's birthday" });
  await expect(card).toContainText("14 Mar 2027");
  await expect(card.getByRole("button", { name: "Show memories linked to Priya" })).toBeVisible();

  // The same words under another label are recognised, not stored twice.
  await page.getByRole("button", { name: "Add memory" }).click();
  await form.getByLabel("Kind").selectOption("date");
  await form.getByLabel("About").fill("priya bday");
  await form.getByLabel("What to remember").fill("sister priya's birthday");
  await form.getByRole("button", { name: "Remember this" }).click();
  await expect(page.getByText("Already remembered as “sister's birthday”").first()).toBeVisible();
  await expect(page.getByText("1 memory", { exact: true })).toBeVisible();

  await page.getByRole("radio", { name: "Timeline" }).click();
  await expect(page.getByRole("region", { name: "March 2027" })).toContainText("Sister Priya's birthday.");
  await expectAccessible(page);

  await page.getByRole("radio", { name: "Connections" }).click();
  await expect(page.getByRole("img", { name: /2 people, projects, places and things/ })).toBeVisible();
  await expectAccessible(page);
  await page.getByRole("button", { name: /^Priya .*1 memory$/ }).click();
  await expect(page.getByText("Showing memories linked to")).toContainText("Priya");
  await expect(page.getByRole("listitem", { name: "Memory: sister's birthday" })).toBeVisible();
  await page.getByRole("button", { name: "Stop filtering by Priya" }).click();
  await expect(page.getByText("Showing memories linked to")).toBeHidden();
  expect(consoleErrors).toEqual([]);
});

test("procedures, encrypted export/import and forget everything", async ({ signedIn: page, consoleErrors }, info) => {
  await page.goto("/memory");
  await page.getByRole("radio", { name: "Procedures" }).click();
  await page.getByRole("button", { name: "Add procedure" }).click();
  const pform = page.getByRole("form", { name: "Add a procedure" });
  await pform.getByLabel("Name").fill("Weekly review");
  await pform.getByLabel("Steps, one per line").fill("1. Check the calendar\n2. List the wins");
  await pform.getByRole("button", { name: "Save procedure" }).click();
  const proc = page.getByRole("listitem", { name: "Procedure: Weekly review" });
  await expect(proc.getByRole("listitem")).toHaveText(["Check the calendar", "List the wins"]);

  await page.getByRole("radio", { name: "Controls & backup" }).click();
  await expectAccessible(page);
  const exportForm = page.getByRole("form", { name: "Export memories" });
  await exportForm.getByLabel("Passphrase", { exact: true }).fill("a long e2e passphrase");
  await exportForm.getByLabel("Repeat passphrase").fill("a long e2e passphrase");
  const downloading = page.waitForEvent("download");
  await exportForm.getByRole("button", { name: "Download encrypted file" }).click();
  const download = await downloading;
  expect(download.suggestedFilename()).toMatch(/^jarvis-memory-\d{4}-\d{2}-\d{2}\.jmem$/);
  const file = info.outputPath("export.jmem");
  await download.saveAs(file);
  const bytes = await readFile(file);
  expect(bytes.subarray(0, 5).toString()).toBe("JMEM1");
  expect(bytes.includes(Buffer.from("Weekly review"))).toBe(false); // encrypted, not readable

  // Forget everything (typed confirmation), then bring it back from the file.
  await page.getByRole("button", { name: "Forget everything…" }).click();
  const dialog = page.getByRole("alertdialog", { name: "Erase all memories?" });
  await expect(dialog.getByRole("button", { name: "Erase everything" })).toBeDisabled();
  await dialog.getByRole("textbox").fill("DELETE ALL MEMORIES");
  await dialog.getByRole("button", { name: "Erase everything" }).click();
  await expect(page.getByText("Erased 0 memories and 1 procedure.")).toBeVisible();

  const importForm = page.getByRole("form", { name: "Import memories" });
  await importForm.getByLabel("Memory file (.jmem)").setInputFiles(file);
  await importForm.getByLabel("Passphrase").fill("wrong passphrase");
  await importForm.getByRole("button", { name: "Import" }).click();
  await expect(importForm.getByRole("alert")).toContainText("Wrong passphrase");
  await importForm.getByLabel("Passphrase").fill("a long e2e passphrase");
  await importForm.getByRole("button", { name: "Import" }).click();
  await expect(importForm.getByRole("status")).toContainText("1 procedure.");
  await page.getByRole("radio", { name: "Procedures" }).click();
  await expect(page.getByRole("listitem", { name: "Procedure: Weekly review" })).toBeVisible();
  expect(unexpected(consoleErrors)).toEqual([]);
});
