# Development and focused checks

Run PowerShell at the repository root. For symptoms start with [debugging](debugging.md). For a desktop feature that will reach Android, record only the affected [parity row](feature_parity.md) until the [sync milestone](mobile_app_synchornization.md).

## Local setup

Use an existing environment when available. For a new Windows checkout with Python 3.12 and Tk installed, run once.

```powershell
py -3.12 -m venv .venv
.venv\Scripts\python -m pip install pytest pyinstaller pillow sounddevice faster-whisper
```

For a synthetic desktop profile, run this in a fresh terminal and close the terminal afterwards. The directory persists for debugging. Keep it outside the repo. Profile isolation does **not** disable installed clients, Credential Manager or network access. Use fakes for integration checks.

```powershell
$env:REFLECTION_DATA_DIR = Join-Path $env:TEMP ("reflection-" + [guid]::NewGuid())
.venv\Scripts\python -m app
```

See the [user guide](../README.md#running-the-app) for the agents' sign-in and [Android setup](../android-app/README.md#run-it) for the phone. Neither is required for ordinary Python unit tests.

## Choose a check

Start with one relevant test node or a small file. Use a name filter only when it clearly selects the behavior. Zero collected tests means the selector needs correcting. These are alternatives.

```powershell
.venv\Scripts\python -m pytest -q tests/test_layout.py::test_panel_modes_by_width
.venv\Scripts\python -m pytest -q tests/test_session_commit.py -k undo
.venv\Scripts\python -m pytest -q tests/test_phone_server_integration.py::test_contexts_from_the_phone_with_edit_conflicts
```

Integration tests share the fake agents in `tests/fakes.py`. Each entry below is a file stem under `tests/test_*.py`. Pick only the affected item. The right column gives a boundary to exercise **if changed**. Select a matching case in that file. A marker alone can select many unrelated files.

| Changed behavior | Focused checks | Boundary, when applicable |
| --- | --- | --- |
| Docking, input, appearance, review | `layout`, `composer_keys`, `palette`, `theme_styles`, `summary_page` | Verify only the affected width, keyboard action or state visually |
| Settings, history and prompts | `approaches`, `controller_approach`, `domain`, `context`, `prompts`, `timefmt` | `controller_integration` for persistence or prompt snapshots |
| Reply handling and offline help | `reply_text`, `safety` | `controller_integration` for failed or stopped replies |
| Request routing, card parsing | `router`, `proposals` | `requests_integration` for dispatch |
| Remote consent, continuation and tools | `remote_request`, `providers` | `remote_integration` for preview, retry or resume |
| Agent roles, permission for the sub-agent, recall | `recall` | `agents_integration` for sends and consent, `agents_window` for Settings and review dialogs |
| Context history and Mental State | `personal_repo`, `mental_repo` | `agents_window` for the pages |
| Topic chat | `yapping` | `yapping_integration` for style, remote or close |
| Sessions, contexts, goals, migrations | `sessions_repo`, `contexts_repo`, `goals_repo`, `db_migration` | `controller_integration` for affected stored behavior |
| End session, undo and manual fallback | `session_extract` for checks, `session_commit` for storage, `summary_page` | `session_flow` for review, retry, stop, second round, session-only and privacy |
| Export, deletion, restore | `export_data`, `export_format` | `controller_integration` for scoped delete, backup or restore |
| Slack and microphone | `slack_dot` or `dictation` | `dot_flow` for Slack delivery. Audio fakes are in `dictation` |
| Phone account, API and shared actions | `phone_auth` for credentials | `phone_server_integration` for the affected HTTP operation |

- **Docs and instructions** — Check changed links, referenced paths, examples and consistency. Validate changed skill metadata. Skip app checks.
- **Implementation** — Batch related edits. Reuse a passing result if neither its code nor inputs changed. A boundary case can be the only check for a boundary-only fix. Add missing regression coverage without duplicating existing cases. Remove an old test only after checking inputs, fixtures, failure modes and assertions against retained coverage.
- **Android** — Follow [the Android instructions](../android-app/AGENTS.md) for touched files. PC-only edits do not require npm. For a PC API change, cover the existing client's behavior with the matching HTTP case even when the port is deferred.
- **Escalation** — Expand to direct dependents for a shared invariant, a failure or an explicitly requested release check. Avoid full suites by default. E2E requires an explicit request. Report selectors, results and unverified behavior. A skipped GUI case does not verify rendering.

## Occasional operations

| When needed | Command from the repo root |
| --- | --- |
| Walk through the personal model with a fictional profile and scripted agents | `.venv\Scripts\python tools\demo_personal_model.py` |
| Compare agent schedules with scripted durations. `--live` uses real providers and your subscription | `.venv\Scripts\python tools\benchmark_agents.py` |
| Measure request routing with synthetic messages | `.venv\Scripts\python tools\eval_requests.py` |
| Regenerate bundled artwork after editing [masters](../logos/README.md) | `.venv\Scripts\python tools\prepare_assets.py` |
| Requested Windows executable | `.venv\Scripts\pyinstaller --noconfirm Reflection.spec` → `dist\Reflection.exe` |
| Explicit local worker experiment | Follow [Claude instructions](../CLAUDE.md). The wrapper is `bash tools/delegate.sh LABEL --task-file worker_tasks/x.md --tests tests/test_x.py --out app/x.py` |
| Aggregate existing local worker metrics | `.venv\Scripts\python tools\worker_report.py` |

Keep raw worker output in ignored `worker_logs/`. No desktop linter is configured. Real model evaluations, hardware checks and packaging are separate tasks.
