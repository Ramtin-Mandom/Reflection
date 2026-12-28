# Reflection Android

Follow [root instructions](../AGENTS.md). Work here for requested Android changes or an approved [sync](../docs/mobile_app_synchornization.md). Check [feature parity](../docs/feature_parity.md) for scope and intentional PC-only operations.

- Use npm from `android-app/`. Check the Expo major in `package.json` before changing Expo, EAS or React Native APIs. Consult the matching [Expo SDK reference](https://docs.expo.dev/versions/v58.0.0/) for the affected API. Use `npx expo install` for Expo dependencies and config plugins for native changes. Keep generated native folders out of source control.
- Keep Expo Router files in `src/app/`, screen bodies in `src/screens/`, shared controls in `src/components/`, PC requests in `src/pc/client.ts` and session state in `src/state/reflection-store.tsx`. Keep login and fetched data in memory. The PC owns persistence, consent and model calls.
- Match the desktop outcome with touch controls. Preserve drafts, reading position, accessibility and recovery after a lost connection. Check older PC responses before relying on a new field.
- For code, lint changed files once, e.g. `npx eslint src/screens/talk.tsx`. Use `npx tsc --noEmit` once for changed types, shared contracts, cross-file changes or milestone integration. Run Expo Doctor only for dependency, SDK or config issues. Docs-only edits need no app checks. No automatic builds, uploads, publishing or E2E.
