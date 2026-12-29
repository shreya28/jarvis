import * as Notifications from "expo-notifications";
import type { Notification } from "../api/types";
import { checkDueDate, isActiveRun, relativeTime, runStatusLabel } from "../lib/format";
import { announce, unannounced } from "../lib/notify";
// eslint-disable-next-line @typescript-eslint/no-require-imports
const { NETWORK_SECURITY_XML } = require("../../plugins/with-network-security");

const note = (id: string, read = false): Notification => ({
  id,
  level: "info",
  title: `Note ${id}`,
  body: null,
  source: "agents",
  link: null,
  read_at: read ? "2026-12-28T10:00:00Z" : null,
  created_at: "2026-12-28T10:00:00Z",
});

describe("notifications", () => {
  it("announces only unread items the phone has not seen, oldest first", () => {
    expect(unannounced([note("3"), note("2", true), note("1")], ["1"]).map((n) => n.id)).toEqual(["3"]);
    expect(unannounced([note("b"), note("a")], []).map((n) => n.id)).toEqual(["a", "b"]);
  });
  it("shows at most three and summarises the rest", async () => {
    await announce(["1", "2", "3", "4", "5"].map((i) => note(i)));
    const calls = (Notifications.scheduleNotificationAsync as jest.Mock).mock.calls;
    expect(calls).toHaveLength(4);
    expect(calls[3][0].content.body).toBe("2 more notifications are waiting.");
  });
});

describe("format", () => {
  it("checks typed due dates", () => {
    expect(checkDueDate("")).toEqual({ ok: true, value: null });
    expect(checkDueDate("2027-01-15")).toEqual({ ok: true, value: "2027-01-15" });
    expect(checkDueDate("15/01/2027").ok).toBe(false);
    expect(checkDueDate("2027-02-30").ok).toBe(false);
  });
  it("says relative times", () => {
    const now = Date.parse("2026-12-28T10:00:00Z");
    expect(relativeTime("2026-12-28T09:59:50Z", now)).toBe("just now");
    expect(relativeTime("2026-12-28T09:55:00Z", now)).toBe("5 minutes ago");
    expect(relativeTime("2026-12-28T12:00:00Z", now)).toBe("in 2 hours");
  });
  it("labels run states", () => {
    expect(runStatusLabel("waiting_approval")).toBe("Needs approval");
    expect(runStatusLabel("something_new")).toBe("something new");
    expect(isActiveRun("running")).toBe(true);
    expect(isActiveRun("completed")).toBe(false);
  });
});

describe("Android network security config", () => {
  it("refuses cleartext except to loopback and the emulator host", () => {
    expect(NETWORK_SECURITY_XML).toContain('<base-config cleartextTrafficPermitted="false" />');
    const domains = [...NETWORK_SECURITY_XML.matchAll(/<domain[^>]*>([^<]+)<\/domain>/g)].map((m: RegExpMatchArray) => m[1]);
    expect(domains.sort()).toEqual(["10.0.2.2", "127.0.0.1", "localhost"]);
  });
});
