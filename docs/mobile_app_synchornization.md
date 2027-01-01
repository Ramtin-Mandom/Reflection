# Desktop-first Android synchronization

This is the development and release workflow. Live session updates use the PC's HTTP API separately. Desktop is the place to try and discard ideas. Keep the installed Android client usable throughout. Port approved outcomes in a batch when the desktop interaction has settled.

## What exists today

| Identifier | Source | Meaning |
| --- | --- | --- |
| Product milestone | [Roadmap](roadmap.md) | 0.2 in progress. Scope and readiness |
| Desktop application | [app/__init__.py](../app/__init__.py) and [pyproject.toml](../pyproject.toml) | Both declare 0.1.0. Check together for releases |
| Android application | [app.json](../android-app/app.json) and [eas.json](../android-app/eas.json) | Version 1.0.0, Android versionCode 1, local version source. Keep the package and signing identity stable. Increment the code for each published build |
| HTTP contract | [phone_server.py](../app/phone_server.py) | Existing `/api/...` routes have no API major or compatibility handshake |
| Session view `version` | `Bridge` and session long poll | A change counter for `since`, scoped to the running server |
| Context `version` | [phone_api.py](../app/phone_api.py) | An edit precondition. A stale write returns 409. Keep the draft and reconcile |
| SQLite schema | [db.py](../app/db.py) | PC storage migrations only. Schema 12 adds For You tables. |

These are source declarations. The [pair ledger](feature_parity.md#verified-pairs) tracks what actually worked together. Different application numbers are expected. Matching them cannot guarantee compatibility. No stable synchronized tag has been recorded yet.

For You, Second Take, Life Experiments and Pattern Detective currently live on the desktop. If an approved port affects their shared goals or sessions, preserve the older client's card, request and response behavior. Use the ledger to identify the relevant contracts. [Feature inventory](feature_parity.md#inventory)

## Contract map

Follow a request in either direction. The PC owns storage, validation, settings, model calls, remote consent, commits and undo. The phone owns touch interaction and in-memory presentation.

| Layer | Owner | Check when changing |
| --- | --- | --- |
| Screens and cards | [screens](../android-app/src/screens/), [proposal card](../android-app/src/components/proposal-card.tsx) | Loading, missing fields, keyboard, disabled actions, recovery |
| State | [reflection-store.tsx](../android-app/src/state/reflection-store.tsx) | Session identity, polling, disconnect and draft state |
| Client | [client.ts](../android-app/src/pc/client.ts) | Request paths, body shapes, defaults and response assumptions |
| Transport | [phone_server.py](../app/phone_server.py), [phone_auth.py](../app/phone_auth.py) | Route dispatch, authenticated access, errors, change signal |
| Semantics | [phone_api.py](../app/phone_api.py), [controller.py](../app/controller.py) | Saved sessions only, intent validation, revisions, single application of writes |
| Evidence | [HTTP tests](../tests/test_phone_server_integration.py) | Synthetic old-client request and actual response, including side effects |

## 1. Iterate on desktop

1. Implement the desktop behavior through the normal controller. Keep volatile presentation ideas inside the desktop UI. For a shared difference, update one [feature row](feature_parity.md) as Experiment or Gap. If an experiment is discarded, remove its pending work or record the decision.
2. Ask whether an installed client could see a new shape, meaning, enum, permission, error or side effect. Internal refactors and PC-only polish usually need no phone work. Shared business logic can change phone behavior even when HTTP routes stay identical.
3. Preserve previous callers. Prefer additive endpoints and optional inputs with old defaults. Keep old response fields, types, units, nullability and status codes. Check that old clients tolerate new values before emitting them. A partial write must retain fields an older client cannot supply.
4. Exercise the smallest changed boundary with synthetic data. For example, after changing context edits, send the previous `{body, version}` shape, verify omitted properties survive and check that stale edits still fail. Extend the existing HTTP test only if the assertion is missing. No routine APK build or mobile rewrite.

## 2. Freeze the approved scope

Record the approved IDs, target milestone and desktop commit. Keep deferred gaps and intentional exclusions visible. Use the previous verified pair as the baseline. For a first sync, compare both source trees and the current ledger directly. Never guess a release from a branch name.

For later cycles replace `LAST_SYNC` and `TARGET` with actual refs. Include uncommitted and untracked work in the inventory separately from what the target commit contains.

```powershell
git diff --stat LAST_SYNC TARGET -- app android-app/src tests
git diff LAST_SYNC TARGET -- app/phone_server.py app/phone_api.py android-app/src/pc/client.ts
git status --short
```

Check removals and renamed actions too. A difference found in Git is a candidate for review, not automatic approval to port.

## 3. Port once and verify the pair

Preserve outcomes, labels, privacy choices and recovery. Use mobile layouts, keyboard handling and confirmation dialogs. Follow [Android checks](../android-app/AGENTS.md). Choose cases by the changed surface.

| Pair | Required outcome for affected features |
| --- | --- |
| New PC + previously supported Android | Old requests work and preserve unseen data. Use the released request shape. |
| New Android + older supported PC | Missing optional fields or operations have a fallback. Hide unavailable actions before a write. |
| Target PC + target Android | Approved flows work, changes appear once, stale edits are handled and pending work can recover after reconnect. |
| Unsupported pair | Document the upgrade path. Do not claim automatic blocking unless the runtime enforces it. |

Recheck consent on the originating device if remote behavior changed. For interrupted sends, avoid replaying a write merely because the response was lost. An HTTP fixture verifies the API. A device check verifies touch, keyboard, app lifecycle and actual network behavior. Schedule the latter for the relevant release, with E2E only on explicit request.

## 4. Release and recover

Record actual version pairs, Git refs, approved IDs, checks, gaps and any unsupported client in [verified pairs](feature_parity.md#verified-pairs). Keep unverified ports marked Implemented. Update affected release instructions and roadmap status. Release the compatible PC addition first, then the client that uses it. A coordinated release can use one product milestone with independent binary versions. Tag, upload, sign or publish only when requested.

If a pairing fails, stop rollout and preserve the previous working path. Check schema compatibility before reverting a PC executable. Never downgrade a live database or overwrite new user data as a shortcut. Reproduce the failing direction with disposable fixtures and record the blocked ID.

## When a breaking change becomes necessary

**Future design.** First consider adding optional `supported_api_versions` and `capabilities` to the authenticated login response while keeping the existing fields. Treat an absent advertisement as the known legacy surface. Choose a mutually supported contract, gate optional features individually and enforce permission checks on the PC. If no safe contract exists, prevent unsafe actions and show which side needs updating. An old client cannot enforce fields it never reads. Keep its legacy routes working during migration or enforce a clearly communicated cutoff server-side. Retire an old path only after checking supported installations.

If Expo over-the-air updates are adopted later, their runtime version controls native build compatibility separately from the PC contract. No OTA deployment is required by this workflow.

Further reading includes [Google's API compatibility guidance](https://google.aip.dev/180), [Pact on supported releases](https://docs.pact.io/pact_broker/recording_deployments_and_releases) and [Expo runtime versions](https://docs.expo.dev/eas-update/runtime-versions/).
