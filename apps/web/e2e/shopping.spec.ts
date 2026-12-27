import { expect as baseExpect, expectAccessible, test } from "./fixtures";

// Checkpoint 14 (browser part): sign in with Swiggy, choose an address, search and compare, keep a product on a list,
// put the list in the cart and place the order only after typing PLACE ORDER. Swiggy here is tests/fake_swiggy.py on
// 11530: Swiggy's documented tool names with an invented catalogue. No real Swiggy account is ever used (ADR 0015).
const expect = baseExpect.configure({ timeout: 15_000 });
test.describe.configure({ mode: "serial", timeout: 120_000 });
const FAKE_SWIGGY = "http://127.0.0.1:11530";

test("signs in with Swiggy, compares, builds a list and places an order only after typing PLACE ORDER", async ({
  signedIn: page,
  consoleErrors,
}, testInfo) => {
  test.skip(testInfo.project.name !== "desktop", "one owner shares the shopping data across projects");
  await page.request.post(`${FAKE_SWIGGY}/_test/reset`);
  await page.goto("/shopping");
  await expect(page.getByRole("heading", { name: "Shopping", exact: true })).toBeVisible();

  // Start clean: earlier runs share the same owner.
  if (!(await page.getByRole("button", { name: "Sign in with Swiggy" }).isVisible())) {
    await page.getByRole("button", { name: "Erase shopping data…" }).click();
    const dialog = page.getByRole("alertdialog");
    await dialog.getByLabel("Type DELETE to confirm").fill("DELETE");
    await dialog.getByRole("button", { name: "Erase" }).click();
  }
  await expect(page.getByRole("button", { name: "Sign in with Swiggy" })).toBeVisible();
  await expect(page.getByText("Blinkit:")).toBeVisible();
  await expectAccessible(page);

  // Sign in on "Swiggy's" page (the stand-in approves at once) and come back.
  await page.getByRole("button", { name: "Sign in with Swiggy" }).click();
  await expect(page.getByText("Swiggy is connected. Choose a delivery address to start.")).toBeVisible();
  await page.getByLabel("Deliver to").selectOption("addr-home-1");
  await expect(page.getByLabel("Deliver to")).toHaveValue("addr-home-1");

  // Live search and comparison; a missing rating is "not given", never a number.
  await page.getByLabel("Search Swiggy Instamart").fill("milk");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await expect(page.getByText("Best value", { exact: true })).toBeVisible();
  const organic = page.getByRole("row").filter({ hasText: "Greenfield Organic Milk" });
  await expect(organic.getByText("not given")).toBeVisible();
  await expect(organic.getByText("out of stock")).toBeVisible();
  await expectAccessible(page);

  const litre = page.getByRole("row").filter({ hasText: "Meadowlane Toned Milk" }).filter({ hasText: "₹54" });
  await litre.getByRole("button", { name: "Add to list" }).click();
  await expect(page.getByText("Added Meadowlane Toned Milk to Groceries.")).toBeVisible();

  // The list fills the cart; nothing is ordered yet.
  await page.getByRole("radio", { name: "Lists" }).click();
  await expect(page.getByText("1 x Meadowlane Toned Milk")).toBeVisible();
  await page.getByRole("button", { name: "Put in cart" }).click();
  await expect(page.getByText("Total to pay:")).toBeVisible();
  await expect(page.getByText("₹79", { exact: true })).toBeVisible(); // ₹54 + ₹25 delivery, read from the bill
  await expect(page.getByText(/cannot be cancelled/).first()).toBeVisible();
  await expectAccessible(page);

  // Placing the order needs the typed phrase.
  await page.getByRole("button", { name: "Place order…" }).click();
  const dialog = page.getByRole("alertdialog");
  const confirm = dialog.getByRole("button", { name: "Place order" });
  await expect(confirm).toBeDisabled();
  await dialog.getByLabel("Type PLACE ORDER to confirm").fill("PLACE ORDER");
  await confirm.click();
  await expect(page.getByText(/Order IM-2001 placed for ₹79/)).toBeVisible();

  // Orders placed through JARVIS, Swiggy's own history and live tracking.
  await page.getByRole("radio", { name: "Orders" }).click();
  await expect(page.getByText(/Swiggy Instamart · IM-2001 · ₹79/)).toBeVisible();
  const delivered = page.getByRole("listitem").filter({ hasText: "IM-1001" });
  await delivered.getByRole("button", { name: "Track" }).click();
  await expect(delivered.getByText("Now: DELIVERED · 12 mins")).toBeVisible();
  await expectAccessible(page);

  expect(consoleErrors).toEqual([]);
});
