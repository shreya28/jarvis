# Phase 10 — Computer use & desktop app

- **Status:** ✅ Complete (2026-12-26)
- **Version:** 0.10.0
- **Design record:** [ADR 0011 — computer use through two gated agents, off by default, with evidence for every action](../adr/0011-computer-use.md)

## Implemented

| Requirement (spec) | What was built |
|---|---|
| Browser automation (Playwright) | Browser Agent tools `browser_open`, `browser_observe`, `browser_click`, `browser_type`, `browser_press`, `browser_back` on JARVIS's own headless Chromium: a fresh profile per owner (none of the owner's cookies or sign-ins), downloads off, service workers blocked. |
| Desktop automation (Windows UI Automation) | Desktop Agent tools `desktop_launch`, `desktop_observe`, `desktop_click`, `desktop_type`, `desktop_keys`, `desktop_close`. Only allow-listed apps (`JARVIS_COMPUTER_APPS`: Notepad, Calculator, Paint), only windows JARVIS opened itself (an app that reuses an existing window is refused), actions through UIA patterns (Invoke, Toggle, SelectionItem, ExpandCollapse, Value); no blind clicks at coordinates. |
| Screenshot analysis · UI element recognition | Each observation numbers the interactive elements (browser: role, label, value, form membership; desktop: control type, name, automation id, value, available actions) and takes a screenshot. The model reads the structured observation; the screenshot is evidence for the owner. **Not built:** vision-model analysis of the screenshot image. |
| Keyboard and mouse interaction | Typing into a numbered field; pressing elements; key presses from an allow-list (single keys, Ctrl+A/C/V/X/Z/Y/S/F/N/B, Shift+Tab). Windows-key and Alt shortcuts are refused; desktop keys go only to JARVIS's own window when it is in front. |
| Terminal operations · file management | `computer_run_command`, `computer_list_files`, `computer_read_file`, `computer_write_file`, `computer_delete_file` in a per-owner **Computer** workspace project: Phase 8 versions, timeline and command allow-list (no shell, no chaining). |
| Application launching | `desktop_launch` (argv without a shell, allow-list only). |
| Workflow automation | Multi-step agent runs: the planner gives the Browser or Desktop Agent a task; the agent works step by step (up to 12 tool rounds per turn). |
| Isolated execution environments | Browser: fresh headless profile per owner. Desktop: only owned windows. Files/commands: the Computer project folder with the Phase 8 runner (allow-listed, minimal environment; **not a sandbox**, labelled so). **Not built:** a VM or Windows Sandbox for desktop actions. |
| The AI understands the screen and selects actions · OBSERVE → UNDERSTAND → PLAN → EXECUTE → VERIFY | The agents' instructions require the loop; every action tool observes again afterwards and evaluates an optional `expect` (text shown or absent, address, title, field value, exit code, file content). Results say *verified*, *check failed* or *not checked*. |
| Every action has an observable result | `computer_actions` records every call (done, failed, refused) with arguments, level, the state afterwards, the checks and a screenshot; the Computer page shows them live. |
| Permission tiers L1–L4 | L1 observing and reading; L2 typing, ordinary presses, writing a file, opening an allowed app; L3 submitting, sending, deleting, closing a window, running a command (approval); L4 paying, ordering, transferring (approval plus a typed code). Presses are judged on the real element by an `assess` hook before the gateway decides; the label is bound into the approval and checked again when acting. The Desktop Agent is capped at L3. |
| Never bypass authentication / CAPTCHAs / OTP | Sign-in and CAPTCHA pages are flagged as blockers and handed back; JARVIS refuses to type into password, OTP, PIN and card fields (by type, label, `autocomplete` and content). |
| Never store banking credentials | Nothing is typed into credential fields; sensitive text is refused by the security policy before it reaches the browser or the log. |
| Never unrestricted shell commands | Commands only through the Phase 8 allow-list, always L3 (approval every time). |
| Never destructive actions without approval | Delete, close and submit are L3; payments are L4. |
| Electron shell · secure preload · context isolation · sandboxed renderer | `apps/desktop`: `contextIsolation`, `sandbox`, no `nodeIntegration`; the preload exposes a frozen `jarvisDesktop` (`isDesktop`, `platform`, `onEmergencyStop`) only; navigation locked to `JARVIS_URL`; other links open in the default browser; only the microphone is granted, only to JARVIS. |
| Native Windows integrations | Tray (Show, Stop computer use now, Quit), single instance, Ctrl+Shift+Space to show, Ctrl+Shift+F12 emergency stop. **Not built:** installer, auto-start, notifications through Windows. |
| Owner control | Computer use is **off until the owner turns it on**; **Stop now** (and the desktop app's stop) turns it off at once, ends the session, closes the browser and releases windows; sessions end after 10 minutes idle. Chat never gets computer tools. |

## Checkpoint 10 — open applications, navigate websites, create files, run terminal commands, verify results

All against the real API and database, real Chromium and real Windows UI Automation; the agents' decisions are
scripted so the test checks JARVIS, not a model's skill.

1. **Opening an application** (`test_checkpoint_10_desktop_agent_opens_an_app_creates_a_file_and_runs_a_command`,
   Windows): the Desktop Agent launches the test window (`tests/fixtures/testpad.ps1`, TEST-ONLY), the title check
   passes; it types "Checkpoint 10" (check: the field holds it) and presses "Copy to status" (check: "Status:
   Checkpoint 10" is shown).
2. **Creating a file**: it writes `hello.py` in the Computer project; the file is read back from disk and the check
   "file contains hello from JARVIS" passes.
3. **Running a terminal command**: `python hello.py` waits for approval (L3); after approval it runs, exit code 0,
   output "hello from JARVIS", check passed. All five actions are recorded as verified.
4. **Navigating a website** (`test_checkpoint_10_browser_agent_navigates_fills_and_verifies` and
   `e2e/computer.spec.ts`): the Browser Agent opens a local page, types "Buy milk", presses "Add note" (check
   "Saved: Buy milk" passes); pressing "Send message" in a form becomes an L3 approval naming that button; after
   approval the page is "Sent". In the browser test the owner turns computer use on, the run completes, the
   Computer page shows three verified actions with their checks and a screenshot, and **Stop now** turns it off.
5. **Payments**: pressing "Pay ₹500 now" becomes an L4 approval that needs the typed code
   (`test_checkpoint_10_payments_need_the_typed_code`).

Desktop actions on the owner's real apps (Notepad, Calculator, Paint) use the same code path; the automated tests use
the test window because Windows 11 Notepad and Calculator are Store apps whose windows and process names vary by
version. Opening Notepad itself was not part of the automated run.

## Tests

| Suite | Total | Passed | Failed | Notes |
|---|---|---|---|---|
| API pytest (not live) | 289 | 288 | 0 | 1 skipped (symlink test needs Windows Developer Mode; runs on CI). +23 computer-use tests (`tests/test_computer.py`, 4–5 min on their own: real Chromium and real UI Automation). Full run 8 min 54 s. An earlier full run stalled for about 40 minutes with the process idle and no output while the PC had about 1.6 GB of RAM free; it was stopped and the rerun completed. Cause not identified; recorded, not hidden. |
| API live (Ollama, voice, backup) | 4 | — | — | Not re-run in Phase 10 (last run Phase 9: 4/4). |
| Web vitest | 82 | 82 | 0 | +3 computer use (outcome labels never claim more than was checked, session line, desktop bridge detection) |
| Desktop shell `node --test` | 5 | 5 | 0 | URL, navigation and permission rules; isolated sandboxed renderer |
| Desktop shell Electron smoke (local) | 1 | 1 | 0 | Real Electron 45 window: frozen three-key bridge, no Node in the page, navigation locked, link handed to the default browser (intercepted), camera refused, emergency stop reaches the page |
| Playwright E2E, full run | 83 | 80 | 1 | 2 skipped by design; +2 (Checkpoint 10 × desktop/mobile). The failure: mobile `agents.spec` sign-in got HTTP 500 after 1.1 min from the web server's proxy; the API log has no 5xx at all. Re-run of `agents.spec.ts`: 7/7 passed. Load-related (low RAM), as in Phase 9. |
| `next build` | 1 | 1 | 0 | `/computer` added |
| ruff · ruff format · mypy (strict, Windows and `--platform linux`) | 94 files | clean | 0 | |

## Errors found and fixed

1. `check_url` turned `javascript:alert(1)` into `https://javascript:alert(1)` instead of refusing it (found by the
   new policy test); schemes without `//` are now refused, and invalid ports too.
2. Agents stopped after 4 tool rounds, which a computer-use task (launch, type, press, write, run) exceeds; the
   retry then saw its first action as "already done". Agents now have a per-agent limit (computer agents 12).
3. Chromium took 20–60 s to shut down on this PC, which made **Stop** slow. Headless Chromium now runs without the GPU
   and the stop drops the session at once while Chromium finishes closing in the background; app shutdown waits
   with a time limit per step.
4. `mss.mss` is deprecated in mss 10; the code uses `mss.MSS` when present.
5. CI's dependency audit flagged Pillow 13.0.0 (CVE-2026-137940, no fixed release yet). Pillow was only used to encode
   desktop screenshots, so it was removed: mss encodes the PNG itself. The desktop checkpoint now also checks that
   each desktop action's screenshot is a real PNG served to its owner. 23/23 computer-use tests passed again.

## Known issues and limits

- Screenshots are evidence for the owner; the model does not look at the image (no vision model in this phase).
- Desktop control: Windows only, allow-listed apps only, windows JARVIS opened only. Store apps that reuse a
  running window (for example a second Calculator) are refused rather than controlled.
- The command runner is allow-listed but **not a sandbox** (as in Phase 8). No VM isolation for desktop actions.
- The desktop app has no installer or code signing; run it with `npm start`.
- Electron's window smoke test runs locally (it needs a display); CI runs the security unit tests.
- A real local-model (Ollama 3B) computer-use run was not tried; small models may choose wrong elements, in which
  case the checks fail visibly rather than the action being claimed.

## Security status

- Computer use off by default; chat excluded; every action through the central gateway with the level judged on the
  real target; approvals bound to the target's label; L4 needs a typed code.
- No credentials typed, stored or logged; long typed text is shortened in the action log; screenshots stay on this
  PC (git-ignored `data/`) and are served only to their owner.
- Electron: isolated, sandboxed renderer without Node, frozen minimal bridge, navigation and permissions locked.
- No new secrets or keys. The test window (`testpad.ps1`) and `JARVIS_COMPUTER_TEST_APP` are refused outside
  `JARVIS_ENV=test`.
