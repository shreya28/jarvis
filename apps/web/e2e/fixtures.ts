import AxeBuilder from "@axe-core/playwright";
import { expect, test as base, type Page } from "@playwright/test";

export const OWNER = {
  email: "e2e-owner@example.com",
  name: "Test Owner",
  // Generated per run by global.setup.ts; never a real password.
  password: process.env.E2E_PASSWORD ?? "",
};

type Fixtures = { consoleErrors: string[]; signedIn: Page };

export const test = base.extend<Fixtures>({
  consoleErrors: async ({ page }, provide) => {
    const errors: string[] = [];
    page.on("console", (m) => {
      if (m.type() === "error") errors.push(m.text());
    });
    page.on("pageerror", (e) => errors.push(String(e)));
    await provide(errors);
  },
  // Each test signs in for itself: refresh tokens rotate, so a shared saved session would trip reuse detection.
  signedIn: async ({ page }, provide) => {
    const res = await page.request.post("/api/v1/auth/login", {
      data: { email: OWNER.email, password: OWNER.password },
    });
    expect(res.status()).toBe(200);
    await provide(page);
  },
});

/** `skipFrames`: iframes showing the owner's own content (the workspace preview), not JARVIS UI. */
export async function expectAccessible(page: Page, skipFrames: string[] = []) {
  let builder = new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]);
  if (skipFrames.length) {
    builder = builder.options({ iframes: false });
    for (const frame of skipFrames) builder = builder.exclude(frame);
  }
  const results = await builder.analyze();
  const serious = results.violations.filter((v) => v.impact === "serious" || v.impact === "critical");
  expect(
    serious.map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(" ")).join(", ")})`),
  ).toEqual([]);
}

export { expect };
