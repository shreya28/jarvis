"use strict";
/**
 * Security rules for the JARVIS desktop window (ADR 0011). Pure functions, unit-tested without Electron.
 *
 * - The window only ever shows the JARVIS web app (JARVIS_URL, default http://127.0.0.1:3040).
 * - Any other http(s) link opens in the owner's default browser; every other scheme is refused.
 * - The only permission the JARVIS origin may get is the microphone (voice, Phase 4).
 */

const DEFAULT_URL = "http://127.0.0.1:3040";
const ALLOWED_PERMISSIONS = new Set(["media"]);

/** The JARVIS web app's origin. Only http(s) on this machine, or https elsewhere, is accepted. */
function appOrigin(raw) {
  const value = (raw || DEFAULT_URL).trim();
  let url;
  try {
    url = new URL(value);
  } catch {
    throw new Error(`JARVIS_URL is not a valid address: ${value}`);
  }
  const local = ["127.0.0.1", "localhost", "[::1]"].includes(url.hostname);
  if (url.protocol === "https:" || (url.protocol === "http:" && local)) return url.origin;
  throw new Error("JARVIS_URL must be https, or http on this machine (127.0.0.1 or localhost).");
}

/** Whether the window may navigate to `target` (same origin as the app only). */
function isAppUrl(target, origin) {
  try {
    return new URL(target).origin === origin;
  } catch {
    return false;
  }
}

/** What to do with a link that leaves the app: "external" (default browser) or "deny". */
function externalAction(target) {
  try {
    const url = new URL(target);
    return url.protocol === "https:" || url.protocol === "http:" ? "external" : "deny";
  } catch {
    return "deny";
  }
}

/**
 * Whether to grant `permission` to a request from `requestingUrl`. Media is granted only for audio (the
 * microphone), never the camera or the screen, and only to the JARVIS origin.
 */
function allowPermission(permission, requestingUrl, origin, details = {}) {
  if (!ALLOWED_PERMISSIONS.has(permission) || !isAppUrl(requestingUrl, origin)) return false;
  const types = Array.isArray(details.mediaTypes) ? details.mediaTypes : [];
  return types.length > 0 && types.every((t) => t === "audio");
}

/** BrowserWindow web preferences: the renderer has no Node, no remote content outside the app. */
function webPreferences(preloadPath) {
  return {
    preload: preloadPath,
    contextIsolation: true,
    sandbox: true,
    nodeIntegration: false,
    nodeIntegrationInWorker: false,
    webSecurity: true,
    allowRunningInsecureContent: false,
    spellcheck: false,
    devTools: process.env.JARVIS_DESKTOP_DEVTOOLS === "1",
  };
}

module.exports = { DEFAULT_URL, appOrigin, isAppUrl, externalAction, allowPermission, webPreferences };
