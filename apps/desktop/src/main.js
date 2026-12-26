"use strict";
/**
 * JARVIS desktop shell (Phase 10, ADR 0011).
 *
 * A secure window around the JARVIS web app (it does not bundle or start the API or web server: run them as
 * README "Run locally" explains). Context isolation, a sandboxed renderer and no Node in the page; navigation
 * is locked to the JARVIS origin. A tray icon and a global shortcut give an emergency stop for computer use.
 */
const path = require("node:path");
const { app, BrowserWindow, Menu, Tray, globalShortcut, nativeImage, session, shell } = require("electron");
const security = require("./security");

const ORIGIN = security.appOrigin(process.env.JARVIS_URL);
const SHOW_SHORTCUT = "CommandOrControl+Shift+Space";
const STOP_SHORTCUT = "CommandOrControl+Shift+F12";

let win = null;
let tray = null;

// One JARVIS window per user session.
if (!app.requestSingleInstanceLock()) {
  app.quit();
}

app.on("second-instance", () => show());

app.enableSandbox();

function show() {
  if (!win) return;
  if (win.isMinimized()) win.restore();
  win.show();
  win.focus();
}

function emergencyStop() {
  // The page asks the API to stop (it holds the owner's session); the window comes forward so the owner sees it.
  if (!win) return;
  win.webContents.send("jarvis:emergency-stop");
  show();
}

function createWindow() {
  win = new BrowserWindow({
    width: 1280,
    height: 860,
    minWidth: 380,
    minHeight: 600,
    title: "JARVIS",
    backgroundColor: "#0b0d12",
    autoHideMenuBar: true,
    webPreferences: security.webPreferences(path.join(__dirname, "preload.js")),
  });

  const contents = win.webContents;
  contents.setWindowOpenHandler(({ url }) => {
    if (security.externalAction(url) === "external" && !security.isAppUrl(url, ORIGIN)) {
      void shell.openExternal(url);
    }
    return { action: "deny" };
  });
  contents.on("will-navigate", (event, url) => {
    if (security.isAppUrl(url, ORIGIN)) return;
    event.preventDefault();
    if (security.externalAction(url) === "external") void shell.openExternal(url);
  });
  contents.on("will-attach-webview", (event) => event.preventDefault());
  contents.on("did-fail-load", (_e, code, description, url) => {
    if (code === -3) return; // aborted navigation
    const html = `<!doctype html><meta charset="utf-8"><title>JARVIS</title><body style="font:15px system-ui;background:#0b0d12;color:#e6e8ee;padding:48px">
<h1 style="font-size:20px">JARVIS is not running</h1><p>Could not open ${ORIGIN} (${description}).</p>
<p>Start the API and web app (README, "Run locally"), then press Ctrl+R.</p></body>`;
    void contents.loadURL(`data:text/html;charset=utf-8,${encodeURIComponent(html)}`);
    console.error(`JARVIS: failed to load ${url}: ${description}`);
  });

  win.on("close", (event) => {
    // Closing the window keeps JARVIS in the tray; Quit is in the tray menu.
    if (!app.isQuitting) {
      event.preventDefault();
      win.hide();
    }
  });

  void win.loadURL(ORIGIN);
}

function createTray() {
  const icon = nativeImage.createFromPath(path.join(__dirname, "tray.png"));
  tray = new Tray(icon.isEmpty() ? nativeImage.createEmpty() : icon);
  tray.setToolTip("JARVIS");
  tray.setContextMenu(
    Menu.buildFromTemplate([
      { label: "Show JARVIS", click: show },
      { label: "Stop computer use now", click: emergencyStop },
      { type: "separator" },
      {
        label: "Quit",
        click: () => {
          app.isQuitting = true;
          app.quit();
        },
      },
    ]),
  );
  tray.on("click", show);
}

app.whenReady().then(() => {
  const ses = session.defaultSession;
  ses.setPermissionRequestHandler((wc, permission, callback, details) => {
    callback(security.allowPermission(permission, wc.getURL(), ORIGIN, details));
  });
  ses.setPermissionCheckHandler((wc, permission, requestingOrigin) => {
    return permission === "media" && requestingOrigin === ORIGIN;
  });
  Menu.setApplicationMenu(null);
  createWindow();
  createTray();
  globalShortcut.register(SHOW_SHORTCUT, show);
  globalShortcut.register(STOP_SHORTCUT, emergencyStop);
});

app.on("will-quit", () => globalShortcut.unregisterAll());
app.on("window-all-closed", (event) => event.preventDefault());

// For tests only: expose the stop so the smoke test can trigger it without a global key press.
if (process.env.JARVIS_DESKTOP_TEST === "1") {
  global.__jarvisEmergencyStop = emergencyStop;
}
