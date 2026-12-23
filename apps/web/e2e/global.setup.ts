import { expect, test } from "@playwright/test";
import { OWNER } from "./fixtures";

test("create the owner account through the setup screen", async ({ page }) => {
  expect(OWNER.password.length, "E2E_PASSWORD must be set (scripts/e2e.ps1 generates one)").toBeGreaterThan(11);
  const status = await (await page.request.get("/api/v1/auth/status")).json();
  expect(status.setup_required, "E2E needs an empty TEST database; run scripts/e2e.ps1").toBe(true);

  await page.goto("/");
  await expect(page).toHaveURL(/\/setup$/);
  await page.getByLabel("Your name").fill(OWNER.name);
  await page.getByLabel("Email").fill(OWNER.email);
  await page.getByLabel("Password", { exact: true }).fill(OWNER.password);
  await page.getByRole("button", { name: /create|set up|continue/i }).click();
  await expect(page.getByRole("heading", { name: OWNER.name })).toBeVisible({ timeout: 30_000 }); // Argon2id hashing on a cold API can be slow
});
