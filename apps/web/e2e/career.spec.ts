import { expect as baseExpect, expectAccessible, test } from "./fixtures";

// Checkpoint 15 (browser part): add a profile, follow company job boards, see ranked roles with every field (paid
// internships first, "not given" where a posting is silent), track one, prepare a resume from the profile only, and
// move the application through approve and submit yourself. The boards are tests/fake_boards.py on 11540 with
// invented companies; no real job board, LinkedIn account or company is contacted (ADR 0016).
const expect = baseExpect.configure({ timeout: 15_000 });
test.describe.configure({ mode: "serial", timeout: 120_000 });
const FAKE_BOARDS = "http://127.0.0.1:11540";

test("follows job boards, ranks paid internships, prepares a resume and tracks the application", async ({
  signedIn: page,
  consoleErrors,
}, testInfo) => {
  test.skip(testInfo.project.name !== "desktop", "one owner shares the career data across projects");
  await page.request.post(`${FAKE_BOARDS}/_test/reset`);
  await page.goto("/career");
  await expect(page.getByRole("heading", { name: "Career", exact: true })).toBeVisible();

  // Start clean: earlier runs share the same owner.
  await page.getByRole("button", { name: "Erase career data" }).click();
  await page.getByRole("alertdialog").getByRole("button", { name: "Erase" }).click();
  await expect(page.getByRole("alertdialog")).toHaveCount(0);

  // Profile: import a Skills.csv from a LinkedIn export, then fill in the rest by hand.
  await page.getByRole("radio", { name: "Profile" }).click();
  await page.getByLabel("LinkedIn archive (.zip) or one of its CSV files").setInputFiles({
    name: "Skills.csv",
    mimeType: "text/csv",
    buffer: Buffer.from("Name\nPython\nPostgreSQL\nGit\n"),
  });
  await expect(page.getByText("Imported: skills.")).toBeVisible();
  await expect(page.getByLabel("Skills you really have (comma separated)")).toHaveValue("Python, PostgreSQL, Git");
  await page.getByLabel("Name", { exact: true }).fill("Asha Example");
  await page.getByLabel("Headline").fill("Computer Science student who builds data tools");
  const education = page.getByRole("group", { name: "Education" });
  await education.getByRole("button", { name: "Add" }).click();
  await education.getByLabel("School or college").fill("Example Institute of Technology");
  await education.getByLabel("Degree").fill("B.Tech, Computer Science");
  await education.getByLabel("End or expected").fill("2027");
  await page.getByRole("button", { name: "Save profile" }).click();
  await expect(page.getByText("Profile saved.")).toBeVisible();
  await expectAccessible(page);

  // Follow two companies' public boards.
  await page.getByRole("radio", { name: "Job boards" }).click();
  await page.getByLabel("Careers link or board name").fill("https://job-boards.greenhouse.io/tamarind");
  await page.getByRole("button", { name: "Follow", exact: true }).click();
  await expect(page.getByText("Following Tamarind Labs: 3 open roles.")).toBeVisible();
  await page.getByLabel("Careers link or board name").fill("kokum");
  await page.getByLabel("Board (if you typed a name)").selectOption("ashby");
  await page.getByLabel("Company name (optional)").fill("Kokum Design");
  await page.getByRole("button", { name: "Follow", exact: true }).click();
  await expect(page.getByText("Following Kokum Design: 1 open role.")).toBeVisible();

  // Ranked roles: the paid, best-matching internship first; the unpaid one last; silence is "not given".
  await page.getByRole("radio", { name: "Opportunities" }).click();
  const list = page.getByRole("list", { name: "Ranked opportunities" });
  // The default preference is internships only; "All roles" adds the senior role.
  const cards = list.locator(":scope > li");
  await expect(cards).toHaveCount(3);
  await page.getByRole("radio", { name: "All roles" }).click();
  await expect(list.getByRole("listitem", { name: "Senior Backend Engineer at Tamarind Labs" })).toBeVisible();
  await expect(cards).toHaveCount(4);
  await page.getByRole("radio", { name: "My preference" }).click();
  await expect(cards).toHaveCount(3);
  const swe = cards.first();
  await expect(swe).toHaveAccessibleName("Software Engineering Intern at Tamarind Labs");
  await expect(swe).toContainText("₹40,000 a month");
  await expect(swe).toContainText("6 months");
  await expect(swe).toContainText("Hybrid");
  await expect(swe).toContainText("Verified source");
  await expect(swe).toContainText("Eligibility: meets");
  await expect(swe).toContainText("not in your profile: React");
  await expect(swe.getByRole("link", { name: "Official application page" })).toHaveAttribute(
    "href",
    "https://careers.tamarind.example/jobs/9001",
  );
  await expect(cards.last()).toHaveAccessibleName("Data Analyst Intern at Tamarind Labs");
  await expect(cards.last()).toContainText("Unpaid");
  const design = list.getByRole("listitem", { name: "Product Design Intern at Kokum Design" });
  await expect(design).toContainText("₹30,000 a month");
  await expect(design.getByText("not given").first()).toBeVisible();
  await expectAccessible(page);

  // Track it and prepare a resume from the profile only.
  await swe.getByRole("button", { name: "Track application" }).click();
  await expect(swe).toContainText("Tracking: Discover");
  await swe.getByRole("button", { name: "Details and documents" }).click();
  await page.getByRole("button", { name: "Tailored resume" }).click();
  const editor = page.getByLabel("Text (edit the [CONFIRM: …] parts before you use it)");
  await expect(editor).toHaveValue(/# Asha Example/);
  await expect(editor).toHaveValue(/\[CONFIRM: email\]/);
  await expect(editor).not.toHaveValue(/React/);
  await page.getByRole("button", { name: "Research Tamarind Labs" }).click();
  await expect(page.getByText("invented company used only in JARVIS's automated tests")).toBeVisible();
  await page.getByRole("button", { name: "Close" }).click();

  // The owner approves, applies on the official page, marks it submitted and records the outcome.
  await page.getByRole("radio", { name: "Applications" }).click();
  const app = page.getByRole("listitem", { name: "Application: Software Engineering Intern at Tamarind Labs" });
  await expect(app).toContainText("Prepare");
  await expect(app.getByLabel("Move to").locator("option", { hasText: "Submitted (I applied)" })).toHaveCount(0);
  await app.getByLabel("Move to").selectOption("approve");
  await expect(app).toContainText("Approved. Apply yourself on");
  await page
    .getByRole("listitem", { name: "Application: Software Engineering Intern at Tamarind Labs" })
    .getByLabel("Move to")
    .selectOption("submit");
  const submitted = page.getByRole("listitem", { name: "Application: Software Engineering Intern at Tamarind Labs" });
  await expect(submitted).toContainText("Submitted");
  await submitted.getByLabel("Outcome").selectOption("interviewing");
  await expect(submitted).toContainText("Interviewing");
  await expectAccessible(page);
  expect(consoleErrors).toEqual([]);
});
