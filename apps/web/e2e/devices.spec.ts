import { expect as baseExpect, expectAccessible, test } from "./fixtures";

// Checkpoint 17 (browser part): make a pairing code in Settings → Phones, pair with it the way the phone app does
// (POST /devices/pair, no password), see the phone listed, and remove it: the phone's token stops working at once.
const expect = baseExpect.configure({ timeout: 20_000 });

test("pairs a phone with a one-time code and removes it", async ({ signedIn: page, consoleErrors }, testInfo) => {
  test.skip(testInfo.project.name !== "desktop", "one owner's phone list is shared across projects");
  await page.goto("/settings");
  await page.getByRole("button", { name: "Pair a phone" }).click();
  const codeBox = page.getByLabel(/^Pairing code /);
  await expect(codeBox).toBeVisible();
  const code = ((await codeBox.getAttribute("aria-label")) ?? "").replace("Pairing code ", "").replaceAll(" ", "");
  expect(code.replace("-", "")).toMatch(/^[A-Z0-9]{10}$/);
  await expect(page.getByText("adb reverse tcp:8040 tcp:8040")).toBeVisible();

  const name = `E2E phone ${Date.now()}`;
  const paired = await page.request.post("/api/v1/devices/pair", { data: { code, name, platform: "android" } });
  expect(paired.status()).toBe(201);
  const tokens = await paired.json();
  expect(paired.headers()["set-cookie"]).toBeUndefined();
  // The same code cannot be used twice.
  const again = await page.request.post("/api/v1/devices/pair", { data: { code, name, platform: "android" } });
  expect(again.status()).toBe(401);

  await page.getByRole("button", { name: "Done" }).click();
  const list = page.getByRole("list", { name: "Paired phones" });
  await expect(list.getByText(name)).toBeVisible();
  await expectAccessible(page);

  await page.getByRole("button", { name: `Remove ${name}` }).click();
  await page.getByRole("button", { name: "Remove phone" }).click();
  await expect(list.getByText(name)).toHaveCount(0);
  const refresh = await page.request.post("/api/v1/devices/refresh", { data: { refresh_token: tokens.refresh_token } });
  expect(refresh.status()).toBe(401);
  expect(consoleErrors).toEqual([]);
});
