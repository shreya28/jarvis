# ADR 0011 — Computer use: controlled browser and desktop automation, and the Electron desktop app

- **Status:** Accepted (2026-12-26, Phase 10)

## Context

Phase 10 asks JARVIS to perform real computer operations: browser and desktop automation, screenshot
analysis, UI element recognition, keyboard and mouse interaction, terminal operations, file management,
application launching and workflow automation. It names Playwright, Windows UI Automation, controlled desktop
automation, accessibility interfaces and isolated execution environments, and requires the loop
OBSERVE → UNDERSTAND → PLAN → EXECUTE → VERIFY with an observable result for every action. The L1–L4 tiers
apply, and the "never" list (no bypassing authentication or CAPTCHAs, no OTPs, no banking credentials, no
unrestricted shell, nothing destructive without approval) is binding. The roadmap also puts the Electron
desktop app here. Checkpoint 10: open applications, navigate websites, create files, run terminal commands
and verify the results.

The PC is the owner's own machine, in use while JARVIS runs. Automation that grabs the keyboard, or acts on
a window the owner is typing in, would be dangerous.

## Decision

1. **Computer use is off until the owner turns it on** (Settings → Computer use). Every computer tool refuses
   while it is off. A **Stop** control (web page, desktop app tray and global shortcut) ends the session at
   once: the browser closes, owned windows are released, and further actions are refused until the owner
   starts again. A session also ends after 10 minutes without actions.
2. **The Browser and Desktop agents become live**, with real tools that go through the permission gateway
   like every other agent tool (no separate path):

   | Tool | Level | Notes |
   |---|---|---|
   | `browser_open`, `browser_observe` | L1 | http/https only; the page is read, nothing on it is pressed |
   | `browser_click`, `browser_type`, `browser_press` | L2, **raised** to L3/L4 by what is clicked | see 4 |
   | `desktop_launch` | L2 | allow-listed apps only |
   | `desktop_observe` | L1 | owned windows only |
   | `desktop_click`, `desktop_type`, `desktop_keys` | L2 | owned windows only |
   | `desktop_close` | L3 | may discard unsaved work |
   | `computer_list_files`, `computer_read_file` | L1 | inside the computer folder |
   | `computer_write_file` | L2 | |
   | `computer_delete_file` | L3 | |
   | `computer_run_command` | L3 | Phase 8 allow-listed runner, in the computer folder |

3. **OBSERVE → UNDERSTAND → PLAN → EXECUTE → VERIFY.**
   - **Observe:** the agent calls an observe tool. It returns structured UI: for a page, the URL, title, visible
     text and numbered interactive elements (role, label, value); for a window, its UI Automation tree with
     numbered controls. A screenshot is taken and kept for the owner.
   - **Understand and plan:** the model reads the structured observation and picks one action. The local 3B
     model cannot see images, so "screenshot analysis" means UI Automation and accessibility data, with the
     screenshot as evidence for the owner. A vision model can use the screenshot later; this is not claimed now.
   - **Execute:** through the gateway.
   - **Verify:** every action tool observes again afterwards and can check an `expect` condition (text present,
     URL contains, a control's value, a window title, a file's contents, a command's exit code). The result says
     `verified: true/false` with the evidence. Every action is stored with its before and after state, the
     decision and the verification, and shown live on the Computer page.
4. **Risk is judged on the real target, at the moment of acting.** Before the gateway decides, a browser
   click is classified by the element it would press (its label and type, the form it submits):
   - **L4:** pay, buy, order, checkout, transfer, donate.
   - **L3:** submit, send, post, publish, delete, remove, confirm, apply, sign up, unsubscribe.
   - **L2:** everything else.

   The element's label is added to the arguments, so the approval shows exactly what will be pressed and is
   bound to it. If the page changed and the element no longer matches, the action is refused. Typing into
   password fields is always refused, and so is typing text that looks like an OTP, PIN, card or account
   number. A page that shows a CAPTCHA or a sign-in wall stops the agent with "needs you".
5. **Isolation.**
   - **Browser:** headless Chromium via Playwright in a fresh, temporary profile, so the owner's cookies and
     sign-ins are never available. Downloads are off. Playwright runs on its own thread and event loop
     (psycopg needs a selector loop on Windows; Playwright needs a proactor loop).
   - **Desktop:** JARVIS controls only windows it opened itself. After launching an allow-listed app it records
     the new top-level window that appears (a window that existed before does not count). If the app opens
     inside an existing window, as tabbed Notepad can, JARVIS reports that and does not touch it.
   - **Input:** it uses UI Automation patterns (Value, Invoke, Toggle) aimed at a specific control, not global
     keystrokes. Key presses are sent only when the owned window is in the foreground, and only from an
     allow-list (no Windows-key shortcuts, no Ctrl+Alt+Del).
   - **Files and commands:** these live in the computer folder (`JARVIS_COMPUTER_ROOT`, default
     `data\computer`), using the workspace path rules and command runner. **Not a sandbox**, as in Phase 8.
6. **Allow-list of apps:** `JARVIS_COMPUTER_APPS` (default: Notepad, Calculator, Paint). Tests add a small
   WinForms test window so they never disturb the owner's own apps.
7. **Electron desktop app** (`apps/desktop`):
   - **Window:** loads the local JARVIS web app (`JARVIS_URL`, default `http://127.0.0.1:3040`) with
     `contextIsolation`, `sandbox`, `nodeIntegration: false` and `webSecurity`.
   - **Navigation and permissions:** navigation is locked to that origin, and `window.open` is denied; other
     http(s) links open in the default browser. Permissions are denied except the microphone for the JARVIS
     origin.
   - **Preload:** exposes only `isDesktop`, `platform` and the emergency-stop event.
   - **App behaviour:** single instance, a tray menu (Show, Stop computer use, Quit), a global shortcut to show
     JARVIS (Ctrl+Shift+Space) and a global emergency stop (Ctrl+Shift+F12). It does not start the API.
   - **Packaging:** an installer is not built in this phase.
8. **Platforms:**
   - **Browser automation:** Windows, and Linux CI.
   - **Desktop automation:** Windows only; elsewhere it reports "not available on this system".

## Consequences

- JARVIS can act, but only inside clear fences: its own browser profile, its own windows and its own folder.
  It will not take over the owner's open apps or signed-in sites. Doing so would need a different, explicit
  design.
- Tests that use the desktop open real windows on the PC (the test window, closed afterwards).
- Small local models may plan poorly; every action is still checked, verified and visible, and the owner can
  stop it at any moment.

## Alternatives rejected

- **Pixel-based clicking from screenshots:** fragile, and it cannot tell what a button does. UI Automation and
  accessibility data are exact.
- **Driving the owner's own Chrome profile:** it would expose every signed-in account.
- **pywinauto:** larger and slower to start. `uiautomation` is a thin, maintained wrapper over the same
  Windows API (Apache-2.0).
- **A VM or Windows Sandbox for every session:** the right long-term isolation, but it needs Windows Pro or
  Hyper-V and much more RAM than this PC has free. Recorded as future work.
