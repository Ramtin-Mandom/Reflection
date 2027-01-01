# Reflection · Android app

Reflection on a phone, built with Expo (SDK 58), TypeScript and Expo Router. It is a client of the Reflection desktop app: it logs in to the PC's phone server (Settings → Phone access → **Start phone server** on the PC) and works on the sessions, contexts and goals stored there. Replies come from the main agent chosen on the PC (Claude or Codex) when the session is set to **Remote**, sent by the PC after any required phone review. The PC no longer runs a local model: a message sent as **Local model** is refused and nothing is sent. Approved sources and destination can reuse consent. The phone stores nothing: the login and everything it fetched are kept in memory and forgotten when the app closes.

[PC setup](../README.md#phone-access) · [Development instructions](AGENTS.md) · [Feature parity](../docs/feature_parity.md) · [Milestone synchronization](../docs/mobile_app_synchornization.md)

The PC is developed first. Android receives approved changes in batches. The current HTTP API has no automatic build negotiation. Check compatible behavior before relying on a new field.

## Screens

- **Login**: the PC address the desktop app shows (for example `192.168.1.20:8765`), the username and the password.
- **Talk**: the session in progress. A new session starts with a choice of **Formal** or **Yapping** (topics for fun: a style instead of a feeling and an approach, and **Close session** writes nothing). In a formal session, pick a feeling (Depressed, Tired, Lost, Sad, Ready) and write; the PC answers. **Session options** sets where replies come from (the local model or the remote provider), the depth (Light, Standard, Deep), the reflection approach or yapping style, and the session's contexts. A remote send that needs review shows the exact request first, with **Send** and **Cancel**, and any context, goal or earlier-conversation block can be left out. Cards under a reply (a goal or context change, a note, a notice) have the same buttons as on the PC; a note can be edited before saving, and a new goal without a context gets one chosen here. A message for Dot shows where it stands. **Rename session** is under Session options. **Stop** stops a reply, **End session** commits it on the PC, and **Help** opens the help card. The transcript follows the PC with long polling, so a reply or a change made on the PC shows up by itself.
- **Sessions**: the PC's saved sessions by name. Tap one to continue it on Talk, or choose **New session**.
- **Goals**: active goals with their milestones (tap to mark met or not met), latest note and contexts; **New goal**, **Add milestone**, **Add note** and **Complete goal** once every milestone is met; Achievements; and contexts with **New context** and **Edit**. Direct deletion controls stay on the PC. See the card exception below.
- **Summary**: End session for the session on Talk, then the summary the PC wrote and what changed, with **Undo changes to contexts and goals**, **Continue session** and **New session**.
- **Settings**: the PC's default reflection approach and local model, the remote provider's status, the account, and **Log out**.

A message with a danger cue (the same check as `app/safety.py`, in `src/utils/safety.ts`) gets **Open Help** under its reply. See "Phone access" in the main `README.md` for setup and security notes.

See [UI design](../docs/UI%20design.md) and [artwork](../logos/README.md) for shared visuals.

## Not on the phone yet

These work in Reflection on the PC but not in the phone app. Some are left out on purpose, because they delete data or touch credentials and files. The others are not built yet.

Left out on purpose:
- Direct controls for deleting sessions, goals, milestones, notes and contexts. **Exception** — chat cards can confirm a goal deletion or accept milestone removal. This is an [open policy discrepancy](../docs/feature_parity.md#destructive-cards).
- Session-only chats. The phone sees saved sessions only.
- Settings that hold credentials or touch files: Phone access, Send to Dot, remote providers, dictation, the data folder, export, backup and restore.

Not built yet:
- **Mental State**, the desktop context history and People tools, **Patterns**, **Life Experiments**, **Second Take** and **Mirror Mode**, and the **For You** reminder and weekly review workspace. Existing phone milestone edits still update the shared goal that For You reads on the PC. [Feature parity](../docs/feature_parity.md#inventory)
- **Write without a reply** (journal entries). The phone can show them but not write them.
- **Retry** and **Edit message** for a message that got no reply. The phone says to retry it on the PC.
- **What was sent** for a remote-assisted turn.
- **Adjust…** on a suggested new goal or goal change. On the phone you can accept or dismiss it, edit a note, or pick a new goal's contexts.
- **Send to Dot** again, editing a message for Dot, or copying it for Slack. The phone only shows whether it was sent.
- Editing a goal (title, outcome, contexts), pausing, closing or pinning it, and editing a milestone's wording.
- The full note history on the Progress page. The phone shows each goal's latest note.
- On the Summary page: **Write the summary myself** and **End without a summary** when the summary failed. The phone can only start it again.
- Reviewing and editing memories.
- Voice dictation. Use the phone keyboard's microphone instead.

## Run it

From this folder in PowerShell:

```powershell
npm ci
npx expo start --lan --go
```

Open **Expo Go** on an Android phone on the same Wi-Fi and scan the QR code, or press `a` to open it on a running Android emulator. (`npm run android` builds and runs the native app instead.)

The app talks plain HTTP to the PC on your Wi-Fi or Tailscale. Android blocks that by default in installed builds, so `app.json` turns on `usesCleartextTraffic` through `expo-build-properties`.

## Release build

The app's identity is in `app.json`:
- Android package `app.reflection.phone`. Change it before the first Play Store upload if you want another; after that it is fixed.
- `version` 1.0.0, and `android.versionCode` 1. Raise `versionCode` for every new build you publish.
- The config blocks external storage and draw-over-apps permissions and disables Android backup. Confirm the merged manifest when preparing a release.

**With EAS Build** (recommended; needs a free Expo account, and builds in Expo's cloud):

```powershell
npx eas-cli login
npx eas-cli build --platform android --profile preview
```

The `preview` profile in `eas.json` makes an installable APK; download it from the link EAS prints, copy it to the phone and open it to install (allow installing from that source). The first build asks to create the Expo project and an Android signing key, which EAS keeps for you so every update is signed with the same key. For the Play Store, `--profile production` makes an app bundle (AAB), and `npx eas-cli submit --platform android` uploads it.

**On this computer** (needs the Android SDK and JDK 17; `npm run prebuild:android` generates the `android/` folder, which is not committed):

```powershell
npm run prebuild:android
cd android
.\gradlew.bat assembleRelease
```

On Windows this currently fails with `ninja: error: mkdir(...): No such file or directory`. The native C++ build of react-native-reanimated, react-native-worklets and react-native-screens writes object files whose paths are longer than Windows' 260-character limit, about 300 characters even from a folder like `C:\r`. The SDK's bundled CMake 3.22 and Ninja can't create them, and a mapped drive (`subst`) doesn't help because Node resolves it back to the real path. It works on macOS, Linux or WSL. The APK is then `android/app/build/outputs/apk/release/app-release.apk`, signed with that machine's debug key: fine for your own phone, but every update must be signed with the same key.

## Checks

Use [the check rules](AGENTS.md) for the affected files only. For example, run `npx eslint src/screens/talk.tsx` after changing the Talk screen. Run `npx tsc --noEmit` once for cross-file behavior or type changes. Reserve Expo Doctor for SDK, dependency or configuration issues. Builds and submissions above are release operations.

## Layout

- `src/app/` routes only: `login.tsx`, `(tabs)/index.tsx` (Talk), `(tabs)/sessions.tsx`, `(tabs)/goals.tsx`, `(tabs)/summary.tsx`, `(tabs)/settings.tsx`, `help.tsx` (modal). The tabs redirect to the login screen when logged out.
- `src/pc/client.ts` requests to the PC's phone server
- `src/state/reflection-store.tsx` the login, the session on Talk (followed by long polling) and the fetched goals, in memory
- `src/screens/` screen bodies
- `src/components/` button, chip, text field, feeling picker, card under a reply (`proposal-card.tsx`), tab bar
- `src/utils/confirm.ts` a yes/no question (Android dialog, or the browser's in the web build)
- `src/data/settings.ts` feelings and depths
- `src/utils/safety.ts` the danger check and help text
