import { expect, expectAccessible, test } from "./fixtures";

test("settings shows services, model providers and agent recovery honestly", async ({ signedIn: page, consoleErrors }) => {
  await page.goto("/settings");
  const section = page.getByRole("region", { name: "Model providers" });
  await expect(section).toBeVisible();
  // The scripted model server is up, so Ollama works; cloud providers have no keys in tests.
  await expect(section.getByRole("listitem", { name: "Ollama (local): Working" })).toBeVisible();
  await expect(section.getByRole("listitem", { name: "Google Gemini: Not set up" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Services" }).getByText("Database (PostgreSQL)")).toBeVisible();
  await expect(page.getByText("Everything is working.")).toBeVisible();
  await expect(page.getByText(/Traces stay inside JARVIS/)).toBeVisible();
  await expect(page.getByRole("region", { name: "Agent runs" }).getByText("Running now")).toBeVisible();
  await expectAccessible(page);
  expect(consoleErrors).toEqual([]);
});
