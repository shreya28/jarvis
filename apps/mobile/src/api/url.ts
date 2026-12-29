/**
 * Where the phone finds JARVIS (ADR 0018). Plain HTTP is allowed only to this device (127.0.0.1 / localhost,
 * used with `adb reverse`) and to the Android emulator's alias for the host computer (10.0.2.2). Any other
 * address must be HTTPS, so tokens never cross a network in the clear.
 */
const CLEARTEXT_HOSTS = new Set(["127.0.0.1", "localhost", "10.0.2.2"]);

export type UrlCheck = { ok: true; url: string } | { ok: false; reason: string };

export function checkServerUrl(input: string): UrlCheck {
  const trimmed = input.trim().replace(/\/+$/, "");
  if (!trimmed) return { ok: false, reason: "Enter the address of your JARVIS computer." };
  let url: URL;
  try {
    url = new URL(trimmed);
  } catch {
    return { ok: false, reason: "That is not a web address. It should look like http://127.0.0.1:8040." };
  }
  if (url.username || url.password) return { ok: false, reason: "Leave names and passwords out of the address." };
  if (url.search || url.hash) return { ok: false, reason: "Use just the address, without ? or #." };
  const host = url.hostname.replace(/^\[|\]$/g, "");
  if (url.protocol === "http:") {
    if (!CLEARTEXT_HOSTS.has(host)) {
      return {
        ok: false,
        reason:
          "Over Wi-Fi or the internet the address must start with https://. For USB, run adb reverse and use http://127.0.0.1:8040.",
      };
    }
  } else if (url.protocol !== "https:") {
    return { ok: false, reason: "The address must start with http:// or https://." };
  }
  const path = url.pathname.replace(/\/+$/, "");
  return { ok: true, url: `${url.protocol}//${url.host}${path}` };
}
