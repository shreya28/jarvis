import { expect as baseExpect, expectAccessible, test } from "./fixtures";

// Checkpoint 16 (browser part, report generation): create a project, find a paper, save it with its source, read its
// open-access full text, keep a verified quote (an invented one is refused), compare, cite, generate a report that
// is labelled as AI interpretation with its citations checked, and export it. The research services are
// tests/fake_research.py on 11550 with invented papers; the model is the scripted stand-in on 11500 (ADR 0017).
const expect = baseExpect.configure({ timeout: 20_000 });
test.describe.configure({ mode: "serial", timeout: 150_000 });

test("researches a question and writes a cited, labelled report", async ({ signedIn: page, consoleErrors }, testInfo) => {
  test.skip(testInfo.project.name !== "desktop", "one owner shares the research data across projects");
  await page.goto("/research");
  await expect(page.getByRole("heading", { name: "Research", exact: true })).toBeVisible();

  // Start clean: earlier runs share the same owner.
  await page.getByRole("button", { name: "Erase all research data" }).click();
  const erase = page.getByRole("alertdialog");
  await expect(erase.getByRole("button", { name: "Erase" })).toBeDisabled();
  await erase.getByLabel("Type ERASE RESEARCH DATA to confirm").fill("ERASE RESEARCH DATA");
  await erase.getByRole("button", { name: "Erase" }).click();
  await expect(page.getByRole("alertdialog")).toHaveCount(0);

  await page.getByLabel("Title").fill("Urban water");
  await page.getByLabel("Research question").fill("How does rainwater harvesting affect water use in Chennai?");
  await page.getByRole("button", { name: "Create" }).click();
  await expect(page.getByRole("heading", { name: "Urban water" })).toBeVisible();
  await expectAccessible(page);

  // Find a paper: every result says which service returned it.
  await page.getByRole("radio", { name: "Search" }).click();
  await page.getByLabel("Search terms").fill("rainwater harvesting");
  await page.getByRole("button", { name: "Search", exact: true }).click();
  const hit = page.getByRole("listitem").filter({ hasText: "Rainwater harvesting in Chennai households" });
  await expect(hit).toContainText("OpenAlex");
  await expect(hit).toContainText("Kavya Raman, Arjun Iyer");
  await expect(hit).toContainText("Open access");
  await hit.getByRole("button", { name: "Add source" }).click();
  await expect(hit.getByRole("button", { name: "Added" })).toBeDisabled();
  await expectAccessible(page);

  // Back in the project: the source is verified at OpenAlex; read its open-access PDF.
  await page.getByRole("radio", { name: "Projects" }).click();
  const source = page.getByRole("listitem").filter({ hasText: "[1]Rainwater harvesting in Chennai households" });
  await expect(source).toContainText("✓ Returned by OpenAlex");
  await expect(source).toContainText("abstract only");
  await source.getByRole("button", { name: "Read full text" }).click();
  await expect(source).toContainText("full text stored");

  // A finding must be word for word.
  await page.getByLabel("Exact quote").fill("Harvesting halved water use everywhere");
  await page.getByRole("button", { name: "Save finding" }).click();
  await expect(page.getByText(/^Not saved: that exact text is not in this source/)).toContainText("word for word");
  await page.getByLabel("Exact quote").fill("Harvesting reduced municipal water use by 18 percent");
  await page.getByRole("button", { name: "Save finding" }).click();
  await expect(page.getByText("“Harvesting reduced municipal water use by 18 percent”")).toBeVisible();
  await expect(page.getByText(/Source \[1\] · .* · verified/)).toBeVisible();

  // Compare, gaps and citations come from stored fields, not a model.
  await page.getByRole("button", { name: "Compare sources" }).click();
  await expect(page.getByRole("table")).toContainText("Rainwater harvesting in Chennai households");
  await page.getByRole("button", { name: "Find gaps" }).click();
  await expect(page.getByText(/remains unclear and needs further research/)).toBeVisible();
  await page.getByRole("button", { name: "Bibliography" }).click();
  await expect(page.getByText("Raman, K., & Iyer, A. (2025). Rainwater harvesting in Chennai households.", { exact: false })).toBeVisible();

  // Generate: the scripted model cites [1], a missing [7] and an invented quote; JARVIS labels and checks it.
  await page.getByLabel("Write a").selectOption("summary");
  await page.getByRole("button", { name: "Generate" }).click();
  await expect(page.getByRole("radio", { name: "Documents" })).toHaveAttribute("aria-checked", "true");
  await expect(page.getByText(/^AI interpretation · ollama:/).first()).toBeVisible();
  await expect(page.getByText(/removed citation\(s\) to missing source\(s\): \[7\]/)).toBeVisible();
  await expect(page.getByText(/1 quote\(s\) not found in their source/)).toBeVisible();
  await expect(page.getByText("(quote not found in source 1)", { exact: false })).toBeVisible();
  await expect(page.getByText("A further study agrees [7]")).toHaveCount(0);
  await expectAccessible(page);

  // Export as Word: a real .docx download.
  const download = page.waitForEvent("download");
  await page.getByRole("button", { name: "Word (DOCX)" }).click();
  expect((await download).suggestedFilename()).toMatch(/\.docx$/);

  // A document written by hand is labelled as yours.
  await page.getByRole("button", { name: "New" }).click();
  await page.getByLabel("Title").fill("Field notes");
  await page.getByLabel(/^Text \(Markdown/).fill("# Field notes\n\n- Visited 40 homes in Velachery\n");
  await page.getByRole("button", { name: "Save" }).click();
  await expect(page.getByRole("heading", { name: "Field notes" })).toBeVisible();
  await expect(page.getByText("Written by you").first()).toBeVisible();
  // The refused (not word-for-word) finding is the one expected error response.
  const refused = "Failed to load resource: the server responded with a status of 422 (Unprocessable Entity)";
  expect(consoleErrors.filter((e) => e === refused)).toHaveLength(1);
  expect(consoleErrors.filter((e) => e !== refused)).toEqual([]);
});
