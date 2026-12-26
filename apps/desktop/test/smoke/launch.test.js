"use strict";
/**
 * Launches the real Electron app (Playwright's Electron driver) against a stand-in JARVIS page served on
 * 127.0.0.1, and checks the window's security and the emergency stop. Run: npm run test:smoke
 */
const test = require("node:test");
const assert = require("node:assert/strict");
const http = require("node:http");
const path = require("node:path");
const { _electron: electron } = require("@playwright/test");

const PAGE = `<!doctype html><meta charset="utf-8"><title>JARVIS stand-in</title>
<p id="stops">0</p><a id="out" href="https://example.com/">out</a>
<script>
  window.__stops = 0;
  window.jarvisDesktop && window.jarvisDesktop.onEmergencyStop(() => {
    window.__stops += 1; document.getElementById("stops").textContent = String(window.__stops);
  });
</script>`;

function serve() {
  return new Promise((resolve) => {
    const server = http.createServer((req, res) => {
      res.writeHead(200, { "Content-Type": "text/html; charset=utf-8" });
      res.end(PAGE);
    });
    server.listen(0, "127.0.0.1", () => resolve(server));
  });
}

test("the desktop window is isolated, locked to JARVIS and has an emergency stop", async () => {
  const server = await serve();
  const origin = `http://127.0.0.1:${server.address().port}`;
  const app = await electron.launch({
    args: [path.join(__dirname, "..", "..")],
    env: { ...process.env, JARVIS_URL: origin, JARVIS_DESKTOP_TEST: "1" },
  });
  try {
    const page = await app.firstWindow();
    await page.waitForSelector("#stops");
    assert.equal(new URL(page.url()).origin, origin);

    // The page sees only the bridge: no Node, no Electron, no require.
    const seen = await page.evaluate(() => ({
      bridge: Object.keys(window.jarvisDesktop || {}).sort(),
      isDesktop: window.jarvisDesktop && window.jarvisDesktop.isDesktop,
      frozen: Object.isFrozen(window.jarvisDesktop),
      require: typeof window.require,
      process: typeof window.process,
      electron: typeof window.electron,
    }));
    assert.deepEqual(seen.bridge, ["isDesktop", "onEmergencyStop", "platform"]);
    assert.equal(seen.isDesktop, true);
    assert.equal(seen.frozen, true);
    assert.equal(seen.require, "undefined");
    assert.equal(seen.process, "undefined");
    assert.equal(seen.electron, "undefined");

    const prefs = await app.evaluate(({ BrowserWindow }) => {
      const w = BrowserWindow.getAllWindows()[0];
      const p = w.webContents.getLastWebPreferences();
      return { contextIsolation: p.contextIsolation, sandbox: p.sandbox, nodeIntegration: p.nodeIntegration };
    });
    assert.deepEqual(prefs, { contextIsolation: true, sandbox: true, nodeIntegration: false });

    // Leaving the JARVIS origin is refused in the window (the link would open in the default browser,
    // which the test intercepts so nothing opens on this PC).
    await app.evaluate(({ shell }) => {
      global.__opened = [];
      shell.openExternal = async (url) => void global.__opened.push(url);
    });
    await page.evaluate(() => (window.location.href = "https://example.com/"));
    await page.waitForTimeout(500);
    assert.equal(new URL(page.url()).origin, origin);
    assert.deepEqual(await app.evaluate(() => global.__opened), ["https://example.com/"]);

    // Camera and screen are never granted; the microphone only to JARVIS.
    const video = await page.evaluate(async () => {
      try {
        await navigator.mediaDevices.getUserMedia({ video: true });
        return "granted";
      } catch (err) {
        return err.name;
      }
    });
    assert.notEqual(video, "granted");

    // The emergency stop reaches the page (which then calls POST /api/v1/computer/stop).
    await app.evaluate(() => global.__jarvisEmergencyStop());
    await page.waitForFunction(() => window.__stops === 1);
  } finally {
    await app.evaluate(({ app: a }) => {
      a.isQuitting = true;
    });
    await app.close();
    server.close();
  }
});
