import { expect as baseExpect, expectAccessible, test } from "./fixtures";

// Voice runs against the API's scripted, test-only voice engines (JARVIS_VOICE_FAKE, refused outside
// JARVIS_ENV=test) and Chromium's fake microphone. The transcript is always "What time is it?" and the
// "speech" is a short tone, so these check the wiring, not recognition quality.
const expect = baseExpect.configure({ timeout: 30_000 });
test.describe.configure({ timeout: 120_000 });

async function setVoicePrefs(page: import("@playwright/test").Page, prefs: Record<string, unknown>) {
  const token = (await (await page.request.post("/api/v1/auth/refresh")).json()).access_token as string;
  const res = await page.request.patch("/api/v1/settings", {
    data: prefs,
    headers: { Authorization: `Bearer ${token}` },
  });
  expect(res.status()).toBe(200);
}

test.afterEach(async ({ page }) => {
  await setVoicePrefs(page, { speak_replies: "voice", voice_auto_send: true, wake_word_enabled: false });
});

test("push-to-talk sends what was said and reads the reply aloud", async ({ signedIn: page, consoleErrors }) => {
  await setVoicePrefs(page, { speak_replies: "voice", voice_auto_send: true, wake_word_enabled: false });
  await page.goto("/conversations");
  await page.getByRole("button", { name: "New conversation" }).click();

  const mic = page.getByRole("button", { name: "Speak a message" });
  await mic.click();
  // The microphone is visibly on while recording.
  const indicator = page.getByRole("button", { name: /Microphone on, recording/ });
  await expect(indicator).toBeVisible();
  await expect(page.getByRole("button", { name: "Stop recording and send" })).toHaveAttribute("aria-pressed", "true");

  await page.waitForTimeout(1200); // "speak" for a moment
  const spoken = page.waitForResponse((r) => r.url().endsWith("/api/v1/voice/speak") && r.status() === 200, {
    timeout: 60_000,
  });
  await page.getByRole("button", { name: "Stop recording and send" }).click();
  await expect(indicator).toBeHidden();
  await expect(page.getByText("What time is it?").locator("visible=true").first()).toBeVisible();
  await expect(page.getByText("The tool says it is")).toBeVisible();
  await spoken;
  expect(consoleErrors).toEqual([]);
});

test("with auto-send off the transcript lands in the message box", async ({ signedIn: page }) => {
  await setVoicePrefs(page, { voice_auto_send: false, speak_replies: "never" });
  await page.goto("/conversations");
  await page.getByRole("button", { name: "New conversation" }).click();
  await page.getByRole("button", { name: "Speak a message" }).click();
  await expect(page.getByRole("button", { name: "Stop recording and send" })).toBeVisible();
  await page.waitForTimeout(1200);
  await page.getByRole("button", { name: "Stop recording and send" }).click();
  await expect(page.getByRole("textbox", { name: "Message JARVIS" })).toHaveValue("What time is it?");
});

test("an accidental tap explains itself instead of sending", async ({ signedIn: page }) => {
  await page.goto("/conversations");
  await page.getByRole("button", { name: "New conversation" }).click();
  await page.getByRole("button", { name: "Speak a message" }).click();
  await page.getByRole("button", { name: "Stop recording and send" }).click();
  await expect(page.getByText(/That was too short/)).toBeVisible();
  await expect(page.getByRole("button", { name: /Microphone on/ })).toBeHidden();
});

test("Escape cancels a recording without sending", async ({ signedIn: page }) => {
  await page.goto("/conversations");
  await page.getByRole("button", { name: "New conversation" }).click();
  await page.getByRole("button", { name: "Speak a message" }).click();
  await expect(page.getByRole("button", { name: /Microphone on/ })).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(page.getByRole("button", { name: /Microphone on/ })).toBeHidden();
  await expect(page.getByRole("button", { name: "Speak a message" })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Message JARVIS" })).toHaveValue("");
});

test("settings show voice engines and the wake word opens a hands-free recording", async ({
  signedIn: page,
  isMobile,
}) => {
  test.skip(isMobile, "wake-word streaming is a desktop feature in this phase");
  await page.goto("/settings");
  await expect(page.getByRole("heading", { name: "Voice" })).toBeVisible();
  await expect(page.getByText("Speech to text (scripted test engine)")).toBeVisible();
  await expectAccessible(page);

  await page.getByRole("switch", { name: /Wake word/ }).click();
  await expect(page.getByRole("button", { name: /Microphone on, listening for the wake word/ })).toBeVisible();
  // The scripted detector "hears" the wake word after one second of audio: JARVIS opens the chat and listens.
  await expect(page).toHaveURL(/\/conversations/);
  await expect(page.getByRole("button", { name: /Microphone on, recording/ })).toBeVisible();
  await page.waitForTimeout(1200);
  await page.getByRole("button", { name: "Stop recording and send" }).click();
  await expect(page.getByText("The tool says it is")).toBeVisible();

  // One click turns the microphone off everywhere.
  const pill = page.getByRole("button", { name: /Microphone on/ });
  if (await pill.isVisible()) await pill.click();
  await expect(page.getByRole("button", { name: /Resume wake word listening/ })).toBeVisible();
});
