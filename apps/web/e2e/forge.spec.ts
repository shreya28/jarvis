import { expect as baseExpect, expectAccessible, test } from "./fixtures";

// Checkpoint 9: a sample project built through the Forge loop, with tests.
// The role agents are the scripted model server (tests/forge_script.py): a temperature converter in two
// milestones whose first implementation has a deliberate bug. The project files, the pytest runs and the
// git commits are real; the first test run really fails and the fix round really makes it pass.
const expect = baseExpect.configure({ timeout: 60_000 });
test.describe.configure({ timeout: 300_000 });

test("Forge plans, waits for approval, then builds and tests a project milestone by milestone", async ({ signedIn: page, consoleErrors }) => {
  await page.goto("/forge");
  await expect(page.getByRole("heading", { name: "Forge", exact: true })).toBeVisible();
  await expect(page.getByText("Code Reviewer", { exact: true })).toBeVisible(); // the roster
  await expectAccessible(page);

  await page.getByRole("button", { name: "New build" }).first().click();
  await page.getByLabel("Name (optional)").fill(`Temperature converter ${Date.now()}`);
  await page
    .getByLabel("What should Forge build?")
    .fill("A Python temperature converter: Celsius/Fahrenheit functions and a command line.");
  await page.getByRole("button", { name: "Start planning" }).click();

  // Planning: specification, architecture, milestones; then Forge stops for the owner.
  await page.waitForURL(/\/forge\/[0-9a-f-]{36}$/);
  await expect(page.getByRole("heading", { name: "Review the plan" })).toBeVisible();
  await expect(page.getByText("1. Conversion functions").first()).toBeVisible();
  await expect(page.getByText("2. Command line").first()).toBeVisible();
  await expect(page.getByText("pytest -q -p no:cacheprovider").first()).toBeVisible();
  const status = page.getByRole("status", { name: "Build status" });
  await expect(status).toContainText("Waiting for your approval");
  await expectAccessible(page);

  await page.getByRole("button", { name: "Approve plan and build" }).click();

  // The build: implement → real tests (round 0 fails on the bug) → review → fix → tests pass → checkpoint.
  await expect(status).toContainText("Completed", { timeout: 240_000 });
  await expect(status).toContainText("2 of 2 milestones complete");
  const runs = page.getByRole("list", { name: "Test runs for milestone 1" });
  await expect(runs.getByText(/Round 0: .*failed \(exit code 1; 1 passed, 2 failed\)/)).toBeVisible();
  await expect(runs.getByText(/Round 1: .*succeeded \(exit code 0; 3 passed, 0 failed\)/)).toBeVisible();
  await expect(page.getByText(/Checkpoint report · commit [0-9a-f]{8}/).first()).toBeVisible();
  await page.getByText(/Checkpoint report/).first().click();
  await expect(page.getByText("Errors resolved").first()).toBeVisible();
  const timeline = page.getByRole("list", { name: "Forge timeline" });
  await expect(timeline.getByText(/Tests did not pass/).first()).toBeVisible();
  await expect(timeline.getByText(/Code Reviewer: changes needed/)).toBeVisible();
  await expect(timeline.getByText(/Milestone 2 complete: Command line/)).toBeVisible();
  await expect(page.getByText(/^2 milestone\(s\) built and tested/)).toBeVisible();
  await expectAccessible(page);

  // The result is an ordinary workspace project, with the agents' authorship recorded.
  await page.getByRole("link", { name: "Open project" }).click();
  const files = page.getByRole("tree", { name: "Project files" });
  await expect(files.getByRole("button", { name: "temperature.py", exact: true })).toBeVisible();
  await expect(files.getByRole("button", { name: "HANDOFF.md", exact: true })).toBeVisible();
  await page.getByRole("tab", { name: "Timeline" }).click();
  const projectTimeline = page.getByRole("list", { name: "Project timeline" });
  await expect(projectTimeline).toContainText("Forge Backend Engineer created temperature.py");
  await expect(projectTimeline).toContainText("JARVIS Forge ran pytest -q -p no:cacheprovider");
  expect(consoleErrors).toEqual([]);
});
