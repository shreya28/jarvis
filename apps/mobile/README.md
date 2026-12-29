# JARVIS companion (Android and iOS)

One React Native app built with Expo (Phase 17, [ADR 0018](../../docs/adr/0018-mobile-companions.md)). It has
no business logic of its own: every screen calls the JARVIS API on your computer, so the gateway, approvals,
audit log and rate limits apply exactly as they do on the desktop.

| Screen | What it does |
|---|---|
| Home | "Continue where you left off" (the latest conversation from any device), agents running, approvals waiting, overdue tasks, unread notifications |
| Chat | Your conversations; streamed replies; voice: tap the microphone, speak, tap again. A red "Listening" label shows while the microphone is on. Replies can be read aloud. |
| Tasks | Add tasks (with a due date and priority) and move them along: to do → doing → done |
| Memory | Search and add memories in the same store the desktop uses |
| Agents | Agent runs and their status, approvals (with the typed confirmation code for high-impact ones, and a confirm step), workspace projects and their runs |
| Inbox | The notification centre; mark read |
| Settings | Read replies aloud, background checks (off by default), fingerprint or face lock, unpair |

## Pairing (no password on the phone)

1. On the computer, open JARVIS → **Settings → Phones** → **Pair a phone**. A 10-character code appears. It works
   once and expires after 10 minutes.
2. Make the API reachable from the phone:
   - **USB or emulator** (recommended): `adb reverse tcp:8040 tcp:8040`, then use `http://127.0.0.1:8040`. The API
     stays on 127.0.0.1 and off your network.
   - **Wi-Fi**: only over HTTPS (for example your own reverse proxy or private network). The app refuses plain
     HTTP to anything but this device and the emulator's host alias (10.0.2.2).
3. In the app, enter the address, the code and a name for the phone, then **Pair**.

The phone keeps its own refresh token in the Android Keystore or iOS Keychain; the access token stays in memory.
Remove the phone any time in Settings → Phones (or "Sign out everywhere"); the app is signed out at once.

## Develop

```powershell
npm install
npm test            # Jest + React Native Testing Library
npm run typecheck
npx expo start      # needs a development build (expo run:android) because the app uses native modules
```

## Build an Android APK (side-loading, debug-signed)

Needs the Android SDK (`ANDROID_HOME`) and a JDK. Gradle downloads the NDK and CMake on the first build.

```powershell
npx expo prebuild --platform android --clean
cd android
.\gradlew.bat assembleRelease
```

The APK is in `android/app/build/outputs/apk/release/`. It is signed with the debug key, which is fine for your own
phone but not for a store. A store release needs your own signing key and Play Console account.

## iOS

**Not built.** iOS needs macOS and Xcode. On a Mac: `npx expo prebuild --platform ios`, open
`ios/JARVIS.xcworkspace` in Xcode and build, or use EAS Build with your Apple developer account. Nothing here
claims an iOS build has been made or tested.

## Not included

- Remote push notifications (Firebase Cloud Messaging / APNs): they need your own Firebase project and Apple
  developer account. Instead the app checks for notifications while it is open and, if you turn it on, in the
  background (the phone decides how often; 15 minutes at the earliest on Android).

Icons in `assets/` come from the Expo template (MIT, see `assets/LICENSE-expo-template.txt`).
