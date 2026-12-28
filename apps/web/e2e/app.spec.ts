import { expect, expectAccessible, OWNER, test } from "./fixtures";

const PAGES = [
  { path: "/", heading: OWNER.name },
  { path: "/conversations", heading: "Conversations" },
  { path: "/agents", heading: "Agents" },
  { path: "/research", heading: "Research" },
  { path: "/productivity", heading: "Productivity" },
  { path: "/memory", heading: "Memory" },
  { path: "/integrations", heading: "Integrations" },
  { path: "/activity", heading: "Activity" },
  { path: "/notifications", heading: "Notifications" },
  { path: "/settings", heading: "Settings" },
];

for (const p of PAGES) {
  test(`${p.path} renders, is accessible and logs no errors`, async ({ signedIn: page, consoleErrors }) => {
    await page.goto(p.path);
    await expect(page.getByRole("heading", { level: 1, name: p.heading })).toBeVisible();
    await page.waitForLoadState("networkidle");
    await expectAccessible(page);
    expect(consoleErrors).toEqual([]);
  });
}

test("no horizontal overflow on any page", async ({ signedIn: page }) => {
  for (const p of PAGES) {
    await page.goto(p.path);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
    expect(overflow, `${p.path} overflows by ${overflow}px`).toBeLessThanOrEqual(0);
  }
});

test("layout holds at 375, 768, 1280 and 1920 px wide", async ({ signedIn: page, isMobile }) => {
  test.skip(isMobile, "viewport sweep runs once, on the desktop project");
  test.slow(); // 32 page loads
  for (const width of [375, 768, 1280, 1920]) {
    await page.setViewportSize({ width, height: 900 });
    for (const p of PAGES) {
      await page.goto(p.path);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      expect(overflow, `${p.path} overflows by ${overflow}px at ${width}px`).toBeLessThanOrEqual(0);
    }
  }
});

test("signed-out visitors are sent to sign in", async ({ page }) => {
  await page.goto("/settings");
  await expect(page).toHaveURL(/\/login$/);
  await expectAccessible(page);
});

test("navigation reaches every section", async ({ signedIn: page, isMobile }) => {
  await page.goto("/");
  for (const p of PAGES.slice(1)) {
    if (isMobile) await page.getByRole("button", { name: "Open navigation" }).click();
    const nav = isMobile ? page.getByRole("dialog", { name: "Navigation" }) : page.getByRole("complementary");
    await nav.getByRole("link", { name: new RegExp(`^${p.heading}`) }).click();
    await expect(page).toHaveURL(new RegExp(`${p.path}$`));
    await expect(page.getByRole("heading", { level: 1, name: p.heading })).toBeVisible();
  }
});

test("command palette searches and navigates by keyboard", async ({ signedIn: page }) => {
  await page.goto("/");
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await page.keyboard.press("Control+k");
  const dialog = page.getByRole("dialog", { name: "Command palette" });
  await expect(dialog).toBeVisible();
  await page.keyboard.type("activ");
  await expect(dialog.getByRole("option").first()).toHaveText(/^Activity/);
  await expect(dialog.getByRole("option").first()).toHaveAttribute("aria-selected", "true");
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/activity$/);
  await expect(dialog).toBeHidden();
  await page.keyboard.press("Control+k");
  await page.keyboard.press("Escape");
  await expect(dialog).toBeHidden();
});

test("welcome notification can be read and the badge clears", async ({ signedIn: page }) => {
  await page.goto("/notifications");
  await expect(page.getByText("Your JARVIS core is set up")).toBeVisible();
  const markAll = page.getByRole("button", { name: "Mark all read" });
  if (await markAll.isEnabled()) await markAll.click();
  await expect(markAll).toBeDisabled();
  await expect(page.getByRole("link", { name: "Notifications", exact: true }).first()).toBeVisible();
});

test("settings persist on the server across reloads", async ({ signedIn: page }) => {
  await page.goto("/settings");
  const theme = page.getByRole("radiogroup", { name: "Theme" });
  await Promise.all([
    page.waitForResponse((r) => r.url().endsWith("/api/v1/settings") && r.request().method() === "PATCH"),
    theme.getByRole("radio", { name: "Light" }).click(),
  ]);
  await expect(page.locator("html")).toHaveClass(/light/);
  await page.reload();
  await expect(page.getByRole("radiogroup", { name: "Theme" }).getByRole("radio", { name: "Light" })).toHaveAttribute(
    "aria-checked",
    "true",
  );
  await expectAccessible(page); // light theme contrast too
  await Promise.all([
    page.waitForResponse((r) => r.url().endsWith("/api/v1/settings") && r.request().method() === "PATCH"),
    page.getByRole("radiogroup", { name: "Theme" }).getByRole("radio", { name: "Dark" }).click(),
  ]);
  await expect(page.locator("html")).toHaveClass(/dark/);
});

test("visualiser preview cycles through all seven states", async ({ signedIn: page }) => {
  await page.goto("/settings");
  const group = page.getByRole("radiogroup", { name: "Preview state" });
  for (const label of ["Idle", "Listening", "Processing", "Speaking", "Executing", "Completed", "Error"]) {
    await group.getByRole("radio", { name: label }).click();
    await expect(page.getByRole("img", { name: `Visualiser preview: ${label}` })).toBeVisible();
  }
});

test("activity shows sign-in events recorded by the server", async ({ signedIn: page }) => {
  await page.goto("/activity");
  await expect(page.getByText("Signed in").first()).toBeVisible();
  await page.getByRole("radiogroup", { name: "Filter by category" }).getByRole("radio", { name: "Settings" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Activity" })).toBeVisible();
});

test("sessions list marks this device and sign out works", async ({ signedIn: page }) => {
  await page.goto("/settings");
  await expect(page.getByText("This device")).toBeVisible();
  await page.getByRole("button", { name: "Sign out", exact: true }).first().click();
  await expect(page).toHaveURL(/\/login$/);
});

test("every page meets contrast rules in the light theme too", async ({ signedIn: page }) => {
  await page.addInitScript(() => localStorage.setItem("jarvis-theme", "light"));
  await page.route("**/api/v1/settings", async (route) => {
    if (route.request().method() !== "GET") return route.continue();
    const res = await route.fetch();
    const body = await res.json();
    await route.fulfill({ response: res, json: { ...body, theme: "light" } });
  });
  for (const p of PAGES) {
    await page.goto(p.path);
    await expect(page.locator("html")).toHaveClass(/light/);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await page.waitForLoadState("networkidle");
    await expectAccessible(page);
  }
});
