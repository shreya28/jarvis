"use strict";
/**
 * Runs in the sandboxed renderer before the page (contextIsolation on). Exposes exactly three things to the
 * JARVIS web app; no Node, Electron or IPC objects ever reach the page.
 */
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("jarvisDesktop", Object.freeze({
  isDesktop: true,
  platform: process.platform,
  /** Subscribe to the emergency stop (tray item or Ctrl+Shift+F12). Returns an unsubscribe function. */
  onEmergencyStop(callback) {
    if (typeof callback !== "function") return () => undefined;
    const listener = () => callback();
    ipcRenderer.on("jarvis:emergency-stop", listener);
    return () => ipcRenderer.removeListener("jarvis:emergency-stop", listener);
  },
}));
