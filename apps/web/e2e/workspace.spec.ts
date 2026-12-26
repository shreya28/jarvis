import { request, type APIRequestContext, type Page } from "@playwright/test";
import { expect as baseExpect, expectAccessible, OWNER, test } from "./fixtures";

// Checkpoint 8: a complete collaborative document and coding workflow in the workspace.
// Agents run against the scripted model server (tests/e2e_fake_model_server.py): in a workspace project
// the Coding Agent writes calc.py and its test and asks to run pytest (L3), then the Document Agent
// writes README.md. The pytest run and the preview are real.
const expect = baseExpect.configure({ timeout: 30_000 });
test.describe.configure({ timeout: 180_000 });

async function auth(page: Page): Promise<Record<string, string>> {
  const token = (await (await page.request.post("/api/v1/auth/refresh")).json()).access_token as string;
  return { Authorization: `Bearer ${token}` };
}

/**
 * A second device: its own sign-in and cookies, so its requests never rotate the page's session (sharing
 * the page's refresh cookie would sign the page out, as theft protection intends).
 */
async function otherDevice(baseURL: string): Promise<{ api: APIRequestContext; headers: Record<string, string> }> {
  const api = await request.newContext({ baseURL });
  const res = await api.post("/api/v1/auth/login", { data: { email: OWNER.email, password: OWNER.password } });
  expect(res.ok()).toBeTruthy();
  return { api, headers: { Authorization: `Bearer ${(await res.json()).access_token as string}` } };
}

async function typeInEditor(page: Page, text: string) {
  const editor = page.getByRole("textbox", { name: /^Editing / });
  await editor.click();
  await page.keyboard.press("ControlOrMeta+a");
  await page.keyboard.press("Delete");
  // One insert (like a paste): pressing Enter repeatedly under Android emulation can merge key presses.
  await page.keyboard.insertText(text);
  await expect(editor).toContainText(text.split("\n").at(-1)!);
}

async function createProject(page: Page, name: string, template: string): Promise<string> {
  await page.goto("/workspace");
  await page.getByRole("button", { name: "New project" }).click();
  await page.getByLabel("Name").fill(name);
  await page.getByRole("radio", { name: template }).click();
  await page.getByRole("button", { name: "Create project" }).click();
  await page.waitForURL(/\/workspace\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { level: 1, name }).first()).toBeVisible(); // the open README repeats it
  await expect(page.getByRole("status").filter({ hasText: "Live" })).toBeVisible();
  return page.url().split("/").pop()!;
}

test.beforeEach(async ({ signedIn: page }) => {
  const headers = await auth(page);
  const runs = (await (await page.request.get("/api/v1/agents/runs", { headers })).json()).items as { id: string; status: string }[];
  for (const r of runs.filter((x) => !["completed", "failed", "cancelled"].includes(x.status))) {
    await page.request.post(`/api/v1/agents/runs/${r.id}/cancel`, { headers });
  }
  await page.request.patch("/api/v1/settings", { data: { agents_auto_reversible: true }, headers });
});

test("document and code workflow with agents, a merge, approval and real tests", async ({ signedIn: page, consoleErrors, baseURL }) => {
  const id = await createProject(page, "Calculator", "Blank");

  // 1. Write a spec document; the Markdown preview follows the text.
  await page.getByRole("button", { name: "New file" }).click();
  await page.getByLabel("File name (folders with /)").fill("SPEC.md");
  await page.getByRole("button", { name: "Create", exact: true }).click();
  const editorRegion = page.getByRole("region", { name: "Editor" });
  await expect(editorRegion.getByRole("heading", { level: 2, name: "SPEC.md" })).toBeVisible();
  await typeInEditor(page, "# Calculator spec\n\nadd returns the sum of two numbers.\n\nOwner: me");
  await expect(editorRegion.getByText("Unsaved")).toBeVisible();
  await page.keyboard.press("ControlOrMeta+s");
  await expect(editorRegion.getByText("Unsaved")).toBeHidden();
  await expect(editorRegion.getByText("v2", { exact: true })).toBeVisible();
  const preview = page.getByRole("article", { name: "Preview of SPEC.md" });
  await expect(preview.getByRole("heading", { name: "Calculator spec" })).toBeVisible();

  // 2. Someone else (another device, through the API) changes the last line while this editor changes
  //    the first one. Saving offers the merge instead of overwriting their change.
  const device = await otherDevice(baseURL!);
  const headers = device.headers;
  const other = await device.api.put(`/api/v1/workspace/projects/${id}/file`, {
    headers,
    data: { path: "SPEC.md", content: "# Calculator spec\n\nadd returns the sum of two numbers.\n\nOwner: the team", base_version: 2 },
  });
  expect(other.ok()).toBeTruthy();
  await expect(page.getByRole("status").filter({ hasText: "You updated this file (version 3)" })).toBeVisible();
  // The editor had no unsaved changes, so it picked up version 3. Now simulate a stale editor: change
  // the file again elsewhere after typing here.
  await typeInEditor(page, "# Calculator specification\n\nadd returns the sum of two numbers.\n\nOwner: the team");
  await device.api.put(`/api/v1/workspace/projects/${id}/file`, {
    headers,
    data: { path: "SPEC.md", content: "# Calculator spec\n\nadd returns the sum of two numbers.\n\nOwner: the whole team", base_version: 3 },
  });
  await expect(page.getByRole("status").filter({ hasText: "saved a newer version (4)" })).toBeVisible();
  await page.getByRole("button", { name: "Save", exact: true }).click();
  const merge = page.getByRole("dialog", { name: /SPEC.md changed while you were editing/ });
  await expect(merge).toContainText("touch different lines");
  await expectAccessible(page);
  await merge.getByRole("button", { name: "Save merged version" }).click();
  await expect(merge).toBeHidden();
  await expect(editorRegion.getByText("v5", { exact: true })).toBeVisible();
  await expect(preview.getByRole("heading", { name: "Calculator specification" })).toBeVisible();
  await expect(preview).toContainText("Owner: the whole team");

  // 3. Ask the agents. Writing files is allowed (L2); running the tests waits for approval (L3).
  await page.getByLabel("Ask the agents to work on this project").fill("Build the calculator from SPEC.md");
  await page.getByRole("button", { name: "Start" }).click();
  const files = page.getByRole("tree", { name: "Project files" });
  await expect(files.getByRole("button", { name: "calc.py", exact: true })).toBeVisible();
  await expect(files.getByRole("button", { name: "test_calc.py", exact: true })).toBeVisible();
  const waiting = page.getByRole("region", { name: "Waiting for your approval" });
  const card = waiting.getByRole("article", { name: /Approval request: .*pytest/ });
  await expect(card).toBeVisible();
  await card.getByRole("button", { name: "Review and approve" }).click();
  const dialog = page.getByRole("alertdialog", { name: "Approve this action?" });
  await dialog.getByRole("button", { name: "Approve" }).click();

  // The Document Agent ran after the coding step, and the run finished.
  await expect(files.getByRole("button", { name: "README.md", exact: true })).toBeVisible({ timeout: 60_000 });
  const runs = page.getByRole("region", { name: "Agent runs in this project" });
  await expect(runs.getByRole("article").first()).toContainText("Done", { timeout: 60_000 });

  // 4. Visibility: the timeline shows who did what, including the real test run.
  await page.getByRole("tab", { name: "Timeline" }).click();
  const timeline = page.getByRole("list", { name: "Project timeline" });
  await expect(timeline).toContainText("Coding Agent created calc.py");
  await expect(timeline).toContainText("Document Agent created README.md");
  await expect(timeline).toContainText("Coding Agent ran pytest -q -p no:cacheprovider");
  await expect(timeline.getByRole("listitem").filter({ hasText: "ran pytest" }).first()).toContainText("Succeeded");
  await expect(timeline).toContainText("Agent run: Build the calculator from SPEC.md");
  // Compare the first version of SPEC.md with its merge.
  const merged = timeline.getByRole("listitem").filter({ hasText: "SPEC.md v5" });
  await merged.getByRole("button", { name: "Show changes" }).click();
  await expect(merged.getByLabel("Changes in SPEC.md version 5")).toContainText("+# Calculator specification");

  // 5. The owner runs the tests too, from the terminal.
  await page.getByRole("tab", { name: "Terminal" }).click();
  await page.getByLabel("Command", { exact: true }).fill("pytest -q -p no:cacheprovider");
  await page.getByRole("button", { name: "Run" }).click();
  const latest = page.getByRole("region", { name: "Latest command" });
  await expect(latest).toContainText("You ·", { timeout: 60_000 }); // this run, not the agent's earlier one
  await expect(latest.getByText("Succeeded")).toBeVisible({ timeout: 60_000 });
  await expect(latest.getByLabel("Command output")).toContainText("1 passed");
  // Not on the allow-list: refused, nothing runs.
  await page.getByLabel("Command", { exact: true }).fill("python calc.py && del calc.py");
  await page.getByRole("button", { name: "Run" }).click();
  await expect(latest.getByText("Not allowed")).toBeVisible();

  // 6. The code the agent wrote opens in the code editor.
  await files.getByRole("button", { name: "calc.py", exact: true }).click();
  await expect(page.getByRole("textbox", { name: "Editing calc.py" })).toContainText("return a + b");
  await expectAccessible(page);
  // The browser logs the one deliberate 409 (the stale save in step 2 that opened the merge); nothing else.
  const conflict = "Failed to load resource: the server responded with a status of 409 (Conflict)";
  expect(consoleErrors.filter((e) => e === conflict)).toHaveLength(1);
  expect(consoleErrors.filter((e) => e !== conflict)).toEqual([]);
});

test("web project previews in a sandbox and reloads when a file changes", async ({ signedIn: page, consoleErrors, baseURL }) => {
  const id = await createProject(page, "Landing page", "Web page");
  await page.getByRole("tab", { name: "Preview" }).click();
  const frame = page.frameLocator('iframe[title^="Preview of"]');
  await expect(frame.locator("#out")).toHaveText("Hello from Landing page"); // app.js ran in the sandbox
  await expect(page.locator('iframe[title^="Preview of"]')).toHaveAttribute("sandbox", "allow-scripts allow-forms allow-modals");

  const device = await otherDevice(baseURL!);
  await device.api.put(`/api/v1/workspace/projects/${id}/file`, {
    headers: device.headers,
    data: { path: "app.js", content: 'document.getElementById("out").textContent = "Changed by an agent";\n', base_version: 1 },
  });
  await expect(frame.locator("#out")).toHaveText("Changed by an agent");
  // The preview shows the owner's own page; axe cannot run inside the sandbox (no network), so skip it.
  await expectAccessible(page, ['iframe[title^="Preview of"]']);
  expect(consoleErrors).toEqual([]);
});
