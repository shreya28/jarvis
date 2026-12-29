# Phase 17 — Mobile companions

| | |
|---|---|
| Status | ✅ Android built and tested (release APK, unit/component tests, emulator smoke test) · ⛔ iOS blocked (needs macOS and Xcode) |
| Version | 0.17.0 |
| Decision record | [ADR 0018](../adr/0018-mobile-companions.md) |
| App | [`apps/mobile`](../../apps/mobile/README.md) |

One Expo (React Native) app for Android and iOS. It holds no business logic: every screen calls the same JARVIS
API as the web app, so the permission gateway, approvals, audit log and rate limits apply unchanged.

## Environment

| Need | Available here | Result |
|---|---|---|
| Android SDK, emulator | SDK at `%LOCALAPPDATA%\Android\Sdk`, AVD Pixel_8 (Android 15, x86_64) | Android built and tested here |
| JDK | Android Studio's JBR | used for Gradle |
| macOS + Xcode | **none** (Windows only) | **iOS not built and not tested** |

## Implemented

| Requirement (spec) | What was built |
|---|---|
| Secure authentication | One-time pairing code from Settings → Phones (10 characters, 10 minutes, hash stored, a new code cancels the old one, 10 failures per address in 15 min then 429, audit + notification). The phone gets its own session lineage: refresh token in the request body (never a cookie), kept in Android Keystore / iOS Keychain via expo-secure-store; access token only in memory. Rotation with reuse detection ends the device. Remove a phone from the web, or unpair from the phone; "Sign out everywhere" ends phones too. Optional fingerprint/face lock that relocks after 60 s away. |
| Transport | Plain HTTP only to 127.0.0.1, localhost and 10.0.2.2 (Android network security config + iOS ATS local networking); everything else HTTPS. USB/emulator via `adb reverse` keeps the API on 127.0.0.1. |
| Chat | Conversations from every device, streamed replies over SSE, tool activity, errors keep your draft. |
| Voice interaction | Tap to start, tap to stop (red "Listening" label while the microphone is on), transcribed by the local Whisper endpoint, replies read aloud with local Piper when turned on. Microphone and playback never run in the background. |
| Notifications | Local notifications for new JARVIS notifications while open (every 30 s) and, if you turn it on, a background check (Android decides the interval, 15 min at the earliest). Inbox with mark read. **Remote push (FCM/APNs) not built**: it needs your own Firebase and Apple developer accounts. |
| Memory synchronisation | Search and add memories in the same store; nothing cached on the phone. |
| Task management | Add with due date and priority, move to do → doing → done. |
| Project monitoring | Workspace projects and their agent runs. |
| Agent execution status | Runs with status, agents, result or error; approvals with level, confirm step, and the typed code for high-impact actions. |
| Cross-device continuity | Home shows "Continue where you left off" (latest conversation from any device), running agents, waiting approvals, overdue tasks and unread notifications. |
| Shared backend logic | API changes are only pairing/device endpoints (`/api/v1/devices`); the app reuses existing endpoints. |
| Web | Settings → **Phones**: pair a phone (code with countdown and instructions), list phones, remove with confirmation. Sessions list shows "Pixel (JARVIS app on Android)". |

## Checkpoint 17

| Step | Result |
|---|---|
| `expo prebuild -p android` + `gradlew assembleRelease` (x86_64, arm64-v8a) | **BUILD SUCCESSFUL** (first build 37 min 51 s including the NDK 27.1 download; rebuild 32 min 25 s) |
| APK | `io.github.shreya28.jarvis` 0.17.0, target SDK 36, 40 MB, signature verified (APK Signature Scheme v2, Android debug key) |
| Merged manifest | `allowBackup=false`, network security config present (cleartext only to 127.0.0.1, localhost, 10.0.2.2); 12 permissions: INTERNET, RECORD_AUDIO, POST_NOTIFICATIONS, USE_BIOMETRIC, USE_FINGERPRINT, MODIFY_AUDIO_SETTINGS, VIBRATE, ACCESS_NETWORK_STATE, RECEIVE_BOOT_COMPLETED, WAKE_LOCK, FOREGROUND_SERVICE (WorkManager for background checks) and the app's own receiver permission. 21 library permissions (Firebase push, install referrer, launcher badges) are blocked. |
| Emulator smoke test (Android 15 emulator, x86_64, release APK against the test-mode API) | **Passed, 2026-12-29.** Installed; paired with a one-time code typed on the phone; Home showed live counts (2 unread); Tasks showed the seeded task ("Submit lab record", High, due 2026-12-31); Agents loaded; a chat message went to the API and the scripted test model's reply streamed back; the API listed the phone as an active Android device. Reinstalling the update kept the pairing (token in the Keystore survived). Not exercised on the device: voice recording, notifications, biometric lock, approvals, unpair (these are covered by unit/component tests and the web E2E). |
| Defect found and fixed | On Android 15 (edge to edge) the header drew under the status bar: React Native's `SafeAreaView` pads only on iOS. Fixed by padding by the status bar height on Android; rebuilt (16 min 39 s) and re-checked on the emulator. `react-native-safe-area-context` was tried first and dropped: its native build exceeds Windows' 260-character path limit in this folder. |
| iOS | **Not built** (no macOS). |

## Tests

| Suite | Total | Passed | Failed | Notes |
|---|---|---|---|---|
| API `tests/test_devices.py` | 14 | 14 | 0 | pairing, one-time use, expiry, throttling, rotation and reuse, browser tokens refused, removal, unpair, sign out everywhere |
| API full suite (local, split into parts) | 462 collected | see notes | 0 confirmed | First 251 tests: 245 passed, 2 skipped, 2 failed and 2 errors under memory pressure (`test_conversations_api`, `test_finance`, `test_computer` desktop window, `test_forge` Redis timeout); all 4 pass when rerun alone. Next 73 (mail → phase2): all passed. The last ~150 (platform → workspace) **could not be completed locally**: Docker Desktop stopped responding with 0.2 GB RAM free; CI ran the full suite: 453 passed, 0 failed. |
| API ruff / format / mypy | 151 files | clean | 0 | |
| Mobile Jest + React Native Testing Library | 31 | 31 | 0 | 5 suites: URL rules, SSE, client (refresh, sign-out, offline, unpair, streaming), notifications and format, screens |
| Mobile `tsc --noEmit` | | clean | 0 | |
| Mobile `npm audit --omit=dev --audit-level=high` | | passes | 0 | 3 moderate; high advisories only in test tooling (jsdom via jest-expo) |
| Web Vitest | 123 | 123 | 0 | adds devices client and user-agent label tests |
| Web `tsc`, ESLint | | clean | 0 | |
| Web E2E `e2e/devices.spec.ts` | 1 | 1 (CI, desktop) | 0 | not run locally |
| **CI run 52511714348** (commit 4608de0) | 7 jobs | 7 | 0 | API 453 passed / 9 skipped (live checks); mobile 31/31; Android `assembleRelease` succeeded on ubuntu (APK uploaded as an artifact); E2E 98 passed / 9 skipped; web, desktop, secret scan green |

## Known issues and limits

- **Emulator only**: tested on an Android 15 emulator, not yet on a physical phone; voice, notifications, biometric lock and approvals were not exercised on the device. The bottom gesture bar overlaps the lower edge of the tab bar slightly (labels stay clear).
- The local API suite was not completed in one run on this machine (memory pressure); CI is the full-suite evidence.

- **iOS is blocked**: no macOS here. The code is shared and the iOS config (bundle id, microphone and Face ID texts, ATS) is set, but nothing claims an iOS build. On a Mac: `npx expo prebuild -p ios`, then build in Xcode or with EAS Build.
- The APK is signed with the debug key (fine for side-loading your own phone; a store release needs your signing key and Play Console account).
- Remote push notifications are not built (need your Firebase / Apple accounts). Background checks only run when the phone allows and JARVIS is reachable.
- Over Wi-Fi the app needs HTTPS in front of the API (your reverse proxy or private network); not set up here.
- `npm audit`: high advisories are in test-only tooling (jsdom via jest-expo); the app's own dependencies have no high ones.
