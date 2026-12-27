import { expect as baseExpect, expectAccessible, test } from "./fixtures";

// Checkpoint 12 (browser part): GitHub against tests/fake_github.py, a local stand-in for the GitHub REST API
// with invented repositories (started by scripts/e2e.ps1 and CI on 127.0.0.1:11520, with a throwaway App key).
// The App JWT, installation token, analysis, review, merge pinning and import are JARVIS's real code paths;
// GitHub itself is simulated, so this proves JARVIS's side only. Real repositories need the owner's own
// GitHub App (README, Using GitHub). The fake keeps state for one run, so the merge happens last.
const expect = baseExpect.configure({ timeout: 20_000 });
test.describe.configure({ mode: "serial", timeout: 120_000 });

test("analyses a repository, reviews a pull request as a comment, and merges into a protected branch only after typing its name", async ({
  signedIn: page,
  consoleErrors,
}, testInfo) => {
  test.skip(testInfo.project.name !== "desktop", "the simulated GitHub keeps the merge for the whole run");
  await page.goto("/github");
  await expect(page.getByRole("heading", { name: "GitHub", exact: true })).toBeVisible();
  await expect(page.getByRole("combobox", { name: /Repository/ })).toHaveValue("octo-org/website");

  // Overview: rule-based findings, each with its reason.
  await expect(page.getByRole("heading", { name: "Codebase" })).toBeVisible();
  await expect(page.getByText(/usually hold secrets or keys are committed/)).toBeVisible();
  await expectAccessible(page);

  // Security: Dependabot alerts from GitHub plus JARVIS's own masked pattern check.
  await page.getByRole("radio", { name: "Security" }).click();
  await expect(page.getByText("left-pad")).toBeVisible();
  await expect(page.getByText(/Possible /).first()).toBeVisible();

  // Pull request #7: prepare a review, edit nothing, post it as a comment (never an approval).
  await page.getByRole("radio", { name: "Pull requests" }).click();
  await page.getByRole("button", { name: /#7 Add login/ }).click();
  await expect(page.getByText("Checks passing")).toBeVisible();
  await expect(page.getByText("main is protected")).toBeVisible();
  await page.getByRole("button", { name: "Prepare review" }).click();
  await expect(page.getByText("Debugging statement left in.").first()).toBeVisible();
  await expect(page.getByLabel("Comment to post")).toHaveValue(/Review prepared by JARVIS/);
  await page.getByRole("button", { name: "Post as comment…" }).click();
  const post = page.getByRole("alertdialog");
  await expect(post.getByText("JARVIS never approves pull requests.")).toBeVisible();
  await post.getByRole("button", { name: "Post comment" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Review posted as a comment." })).toBeVisible();

  // Merge into a protected branch: the button stays disabled until the branch name is typed.
  await page.getByRole("button", { name: "Merge…" }).click();
  const merge = page.getByRole("alertdialog");
  await expect(merge.getByRole("button", { name: "Merge", exact: true })).toBeDisabled();
  await merge.getByLabel(/main is protected/).fill("mai");
  await expect(merge.getByRole("button", { name: "Merge", exact: true })).toBeDisabled();
  await merge.getByLabel(/main is protected/).fill("main");
  await expectAccessible(page);
  await merge.getByRole("button", { name: "Merge", exact: true }).click();
  await expect(page.getByRole("status").filter({ hasText: "Merged into main." })).toBeVisible();

  expect(consoleErrors).toEqual([]);
});

test("refuses to merge a pull request whose checks fail, opens an issue after confirming, imports into a workspace", async ({
  signedIn: page,
  consoleErrors,
}) => {
  await page.goto("/github");
  await page.getByRole("radio", { name: "Pull requests" }).click();
  await page.getByRole("button", { name: /#9 Describe the shop/ }).click();
  await expect(page.getByText("Checks failing")).toBeVisible();
  await expect(page.getByRole("button", { name: "Merge…" })).toBeDisabled();
  await expect(page.getByText(/Checks are failing/)).toBeVisible();

  await page.getByRole("radio", { name: "Issues" }).click();
  await page.getByLabel("Title").fill("Cart total ignores discounts");
  await page.getByLabel("Description").fill("Seen on the sample cart in the test data.");
  await page.getByRole("button", { name: "Open issue…" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Open issue" }).click();
  await expect(page.getByRole("link", { name: /Cart total ignores discounts/ }).first()).toBeVisible();

  await page.getByRole("radio", { name: "Workspace" }).click();
  await page.getByRole("button", { name: "Import into a workspace project" }).click();
  await expect(page.getByText(/files imported, \d+ skipped · 0 changed since import/).first()).toBeVisible();
  await expect(page.getByRole("button", { name: "Prepare pull request…" }).first()).toBeDisabled();
  await expect(page.getByRole("link", { name: "Open project" }).first()).toBeVisible();
  await expectAccessible(page);

  expect(consoleErrors).toEqual([]);
});
