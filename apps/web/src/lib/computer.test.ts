import { afterEach, describe, expect, it } from "vitest";
import { desktopBridge, outcome, sessionLine, type ComputerStatus } from "@/lib/computer";

const base: ComputerStatus = {
  enabled: false,
  session: null,
  browser_open: false,
  windows: [],
  desktop_available: true,
  desktop_note: "",
  apps: [],
  project_id: null,
  idle_minutes: 10,
};

describe("computer use", () => {
  afterEach(() => {
    delete (window as unknown as { jarvisDesktop?: unknown }).jarvisDesktop;
  });

  it("reports only what was checked", () => {
    expect(outcome({ status: "done", verified: true })).toEqual({ label: "Done · verified", tone: "success" });
    expect(outcome({ status: "done", verified: false }).label).toBe("Done · check failed");
    expect(outcome({ status: "done", verified: null }).label).toBe("Done · not checked");
    expect(outcome({ status: "refused", verified: null }).tone).toBe("warning");
    expect(outcome({ status: "failed", verified: null }).tone).toBe("danger");
  });

  it("describes the switch and the session", () => {
    expect(sessionLine(base)).toMatch(/^Off\./);
    expect(sessionLine({ ...base, enabled: true })).toMatch(/10 minutes idle/);
    const session = {
      id: "s",
      status: "active" as const,
      started_at: "",
      last_action_at: "",
      ended_at: null,
      end_reason: null,
      actions: 1,
    };
    expect(sessionLine({ ...base, enabled: true, session })).toBe("On. Session running: 1 action so far.");
  });

  it("finds the desktop app's emergency stop only when it is really there", () => {
    expect(desktopBridge()).toBeNull();
    (window as unknown as { jarvisDesktop: unknown }).jarvisDesktop = { isDesktop: "yes" };
    expect(desktopBridge()).toBeNull();
    (window as unknown as { jarvisDesktop: unknown }).jarvisDesktop = {
      isDesktop: true,
      platform: "win32",
      onEmergencyStop: () => () => undefined,
    };
    expect(desktopBridge()?.platform).toBe("win32");
  });
});
