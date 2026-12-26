"use strict";
const test = require("node:test");
const assert = require("node:assert/strict");
const s = require("../src/security");

const ORIGIN = "http://127.0.0.1:3040";

test("the app origin must be local http or https", () => {
  assert.equal(s.appOrigin(undefined), ORIGIN);
  assert.equal(s.appOrigin("http://localhost:3040/some/page"), "http://localhost:3040");
  assert.equal(s.appOrigin("https://jarvis.example.com"), "https://jarvis.example.com");
  assert.throws(() => s.appOrigin("http://jarvis.example.com"), /must be https/);
  assert.throws(() => s.appOrigin("file:///C:/jarvis/index.html"), /must be https/);
  assert.throws(() => s.appOrigin("not a url"), /not a valid address/);
});

test("navigation stays on the JARVIS origin", () => {
  assert.equal(s.isAppUrl("http://127.0.0.1:3040/agents", ORIGIN), true);
  assert.equal(s.isAppUrl("http://127.0.0.1:8040/api/v1/health", ORIGIN), false);
  assert.equal(s.isAppUrl("https://evil.example.com/?u=http://127.0.0.1:3040", ORIGIN), false);
  assert.equal(s.isAppUrl("javascript:alert(1)", ORIGIN), false);
});

test("other links go to the default browser, other schemes nowhere", () => {
  assert.equal(s.externalAction("https://github.com/"), "external");
  assert.equal(s.externalAction("http://example.com/"), "external");
  for (const bad of ["file:///C:/Windows/System32/calc.exe", "javascript:alert(1)", "ms-settings:", "smb://host/share", ""]) {
    assert.equal(s.externalAction(bad), "deny", bad);
  }
});

test("only the microphone, only for JARVIS", () => {
  const audio = { mediaTypes: ["audio"] };
  assert.equal(s.allowPermission("media", `${ORIGIN}/conversations`, ORIGIN, audio), true);
  assert.equal(s.allowPermission("media", `${ORIGIN}/`, ORIGIN, { mediaTypes: ["video"] }), false);
  assert.equal(s.allowPermission("media", `${ORIGIN}/`, ORIGIN, { mediaTypes: ["audio", "video"] }), false);
  assert.equal(s.allowPermission("media", `${ORIGIN}/`, ORIGIN, {}), false);
  assert.equal(s.allowPermission("media", "https://evil.example.com/", ORIGIN, audio), false);
  for (const p of ["geolocation", "notifications", "clipboard-read", "display-capture", "openExternal", "hid"]) {
    assert.equal(s.allowPermission(p, `${ORIGIN}/`, ORIGIN, audio), false, p);
  }
});

test("the renderer is isolated and sandboxed with no Node", () => {
  const prefs = s.webPreferences("/x/preload.js");
  assert.equal(prefs.contextIsolation, true);
  assert.equal(prefs.sandbox, true);
  assert.equal(prefs.nodeIntegration, false);
  assert.equal(prefs.nodeIntegrationInWorker, false);
  assert.equal(prefs.webSecurity, true);
  assert.equal(prefs.allowRunningInsecureContent, false);
  assert.equal(prefs.preload, "/x/preload.js");
});
