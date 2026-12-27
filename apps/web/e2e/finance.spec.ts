import { expect as baseExpect, expectAccessible, test } from "./fixtures";

// Checkpoint 13 (browser part): import a synthetic bank statement, check the preview, see the analysis, correct a
// category, set a budget and prepare a UPI payment. Every name and number in the statement is invented. Nothing
// here talks to a bank: JARVIS reads only files the owner chooses (ADR 0014).
const expect = baseExpect.configure({ timeout: 15_000 });
test.describe.configure({ mode: "serial", timeout: 120_000 });

function lastMonth(): { y: number; m: string } {
  const d = new Date();
  d.setDate(1);
  d.setMonth(d.getMonth() - 1);
  return { y: d.getFullYear(), m: String(d.getMonth() + 1).padStart(2, "0") };
}

function statement(): Buffer {
  const { y, m } = lastMonth();
  const day = (n: number) => `${String(n).padStart(2, "0")}/${m}/${y}`;
  const rows = [
    "Example Bank Ltd,,,,",
    "Date,Narration,Withdrawal Amt.,Deposit Amt.,Closing Balance",
    `${day(1)},NEFT CR-ACME TECHNOLOGIES-SALARY,,50000.00,70000.00`,
    `${day(3)},UPI-SWIGGY-swiggy.order@ybl-YESB0000001-412345678901-Order,450.00,,69550.00`,
    `${day(5)},ACH D- NETFLIX ENTERTAINMENT-1234567,649.00,,68901.00`,
    `${day(9)},UPI-ZOMATO-zomato.pay@hdfcbank-HDFC0000001-712345678901-Order,300.00,,68601.00`,
    "Closing balance,,,,68601.00",
  ];
  return Buffer.from(rows.join("\n") + "\n");
}

test("imports a statement after a preview, analyses it, learns a category, sets a budget and prepares a payment", async ({
  signedIn: page,
  consoleErrors,
}, testInfo) => {
  test.skip(testInfo.project.name !== "desktop", "one owner shares the finance data across projects");
  await page.goto("/finance");
  await expect(page.getByRole("heading", { name: "Finance", exact: true })).toBeVisible();

  // Start clean: earlier runs share the same owner.
  if (!(await page.getByText("Start with a statement").isVisible())) {
    await page.getByRole("radio", { name: "Import" }).click();
    await page.getByRole("button", { name: "Erase all finance data" }).click();
    const dialog = page.getByRole("alertdialog");
    await dialog.getByLabel("Type DELETE to confirm").fill("DELETE");
    await dialog.getByRole("button", { name: "Erase everything" }).click();
    await page.getByRole("radio", { name: "Overview" }).click();
  }
  await expect(page.getByText("Start with a statement")).toBeVisible();
  await expectAccessible(page);

  // Import: a preview first, nothing stored until the owner confirms.
  await page.getByRole("button", { name: "Import a statement" }).click();
  await page.getByLabel("Account nickname").fill("Test bank");
  await page.getByLabel(/Statement file/).setInputFiles({ name: "statement.csv", mimeType: "text/csv", buffer: statement() });
  await page.getByRole("button", { name: "Check file" }).click();
  await expect(page.getByRole("heading", { name: "Check before importing" })).toBeVisible();
  await expect(page.getByText("4 new")).toBeVisible();
  await expect(page.getByText("Swiggy")).toBeVisible();
  await expect(page.getByText(/412345678901/)).toHaveCount(0); // reference numbers are masked
  await expectAccessible(page);
  await page.getByRole("button", { name: "Import 4 transactions" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Imported 4 new transactions into Test bank" })).toBeVisible();

  // The same file again: everything is recognised as already imported.
  await page.getByLabel(/Statement file/).setInputFiles({ name: "statement.csv", mimeType: "text/csv", buffer: statement() });
  await page.getByRole("button", { name: "Check file" }).click();
  await expect(page.getByText("4 already imported")).toBeVisible();
  await expect(page.getByRole("button", { name: "Import 0 transactions" })).toBeDisabled();
  await page.getByRole("button", { name: "Cancel", exact: true }).click();

  // Overview for the statement's month.
  await page.getByRole("radio", { name: "Overview" }).click();
  await expect(page.getByRole("heading", { name: "Spending by category" })).toBeVisible();
  await expect(page.getByText("₹50,000").first()).toBeVisible();
  await expect(page.getByText("Food & dining").first()).toBeVisible();
  await expectAccessible(page);

  // Correct a category and make it a rule.
  await page.getByRole("radio", { name: "Transactions" }).click();
  await page.getByRole("button", { name: /Swiggy/ }).click();
  await page.getByLabel("Category", { exact: true }).last().selectOption("Groceries");
  await expect(page.getByText("Also use Groceries for Swiggy from now on")).toBeVisible();
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await expect(page.getByRole("button", { name: /Swiggy/ })).toContainText("Groceries · set by you");

  // A monthly budget.
  await page.getByRole("radio", { name: "Budgets" }).click();
  await page.getByLabel("Category").selectOption("Subscriptions");
  await page.getByLabel("Amount per month (₹)").fill("500");
  await page.getByRole("button", { name: "Save budget" }).click();
  await expect(page.getByText("₹649 of ₹500 · ₹149 over")).toBeVisible();
  await expect(page.getByRole("progressbar", { name: "Subscriptions budget used" })).toBeVisible();

  // A payment is only prepared: the owner pays in their own UPI app.
  await page.getByRole("radio", { name: "Payments" }).click();
  await expect(page.getByText(/JARVIS never makes payments/)).toBeVisible();
  await page.getByLabel("Pay to").fill("Sample Landlord");
  await page.getByLabel("Amount (₹)").fill("100");
  await page.getByLabel("UPI ID (optional)").fill("landlord@okaxis");
  await page.getByRole("button", { name: "Prepare", exact: true }).click();
  const link = page.getByRole("link", { name: "Open in UPI app" });
  await expect(link).toHaveAttribute("href", /^upi:\/\/pay\?pa=landlord@okaxis&pn=Sample%20Landlord&am=100\.00&cu=INR/);
  await expectAccessible(page);
  await page.getByRole("button", { name: "I paid it" }).click();
  await expect(page.getByText("paid", { exact: true })).toBeVisible();

  expect(consoleErrors).toEqual([]);
});

test("the finance page fits small screens", async ({ signedIn: page, consoleErrors }) => {
  await page.goto("/finance");
  await expect(page.getByRole("radiogroup", { name: "Finance section" })).toBeVisible();
  for (const tab of ["Import", "Recurring", "Goals", "Payments"]) {
    await page.getByRole("radio", { name: tab }).click();
    await expect(page.getByRole("radio", { name: tab })).toHaveAttribute("aria-checked", "true");
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow, `${tab} overflows`).toBeLessThanOrEqual(1);
  }
  await expectAccessible(page);
  expect(consoleErrors).toEqual([]);
});
