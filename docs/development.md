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
| Choosing sections and notes, local search, earlier chats, date and time | `retrieval`, `evidence`, `memory_index`, `rare_words` for telling words, `continuity`, `clock` | `grounding` for what the requests say, `agents_integration` for sends and consent |
| Tree of contexts, automatic background | `tree_repo`, `selector` | `automatic` for sends, consent and closed contexts, `links` for connections with both ways of choosing, `tree_page` for the page |
| People, occasions, periods and what rests on a note | `entity_repo` | `people_flow` for End session and Undo, `people_page` for the page |
| Splits, merges and connections between contexts | `organize`, `links` | `people_page` for the cards |
| Patterns: counting, cards, review and investigation | `patterns` for rules, storage and lookup | `pattern_flow` for requests, recovery, Undo and chats, `pattern_page` for the page |
| Life experiments: counts, storage, summaries, chains and discoveries | `experiment_rules`, `experiments` | `experiment_chat` for cards, invitations, results in chats and visits, `experiments_page` for the page |
| Second Take and Mirror Mode | `second_take` | `providers::test_temporary_provider_requests_disable_history_and_cannot_resume` for the temporary client arguments |
| For You and proactive check-ins | `proactive` | Pick the case for live owner state, temporary scope, schema migration, shared attention, the chat return, or fake Slack delivery |
| Agent roles, permission for the sub-agent, recall | `recall` | `agents_integration` for sends and consent, `agents_window` for Settings and review dialogs |
| Context history and Mental State | `personal_repo`, `mental_repo`, `stated_time` for times in the user's words, `happened` for when something happened, `undated_feelings` for feelings without a date | `agents_window` for the pages |
| The [deep testing benchmark](deep_testing/README.md) itself, with stand-in agents | `evaluation_scoring` | `evaluation_harness` for the driver, contracts and judge, `evaluation_runner` for limits, recovery and reports, `evaluation_v2` for the cases, checks and causes of version 2, `evaluation_integrity` for what became of a statement and its notes, `evaluation_v21`, `evaluation_v22` and `evaluation_v23` for versions 2.1 to 2.3 |
| The [Group B benchmark](deep_testing/group_b.md) itself | `group_b` | — |
| The [Context remake benchmark](deep_testing/context_remake.md) itself, with stand-in agents | `context_remake` | `context_remake_run` for the command, reports, continuing and judging again, `context_remake_retrieval` for the retrieval profile, `context_remake_usage` for efficient mode, budgets and the replay |
| The [Pattern Detective benchmark](deep_testing/pattern_detective.md) itself, with stand-in agents | `pattern_evaluation` | `context_remake` when a shared part changed |
| The [Life Experiments benchmark](deep_testing/life_experiment.md) itself, with stand-in agents | `experiment_evaluation` | `pattern_evaluation` when a shared part changed |
| The [Second Take benchmark](deep_testing/second_take.md) itself, with stand-in agents | `second_take_benchmark`, when the separate runner is present | Check preview and provider isolation only when those inputs change |
| Topic chat | `yapping` | `yapping_integration` for style, remote or close |
| Sessions, contexts, goals, migrations | `sessions_repo`, `contexts_repo`, `goals_repo`, `db_migration` | `controller_integration` for affected stored behavior |
| End session, undo and manual fallback | `references` for labels and names, `session_extract` for checks, `events` for grouping and copies, `corrections` for what the user corrects or takes back, `session_commit` for storage, `summary_page` | `session_flow` for review, retry, stop, second round, session-only and privacy |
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
| Compare context selection before and after a change, with all benchmark cases and stand-in agents (seconds, nothing sent) | `.venv\Scripts\python tools\measure_personal_model.py --out result.json --compare earlier.json` |
| Compare the tree, people and connections with the earlier choice of contexts, with stand-in agents (about ten seconds, nothing sent) | `.venv\Scripts\python -m evaluations.group_b` |
| Measure the pattern lookup with 100 to 10,000 made-up patterns (about a minute, nothing sent) | `.venv\Scripts\python -m evaluations.pattern_detective.lookup` |
| Check the local rules of the Pattern Detective benchmark (about ten seconds, nothing sent) | `.venv\Scripts\python -m evaluations.pattern_detective --offline` |
| Check the local rules of the Life Experiments benchmark (about 15 seconds, nothing sent) | `.venv\Scripts\python -m evaluations.life_experiment --offline` |
| Check the local rules of the Context remake benchmark (about five seconds, nothing sent) | `.venv\Scripts\python -m evaluations.context_remake --offline` |
| Measure the local search and whole requests with 100 to 10,000 made-up entries (about a minute, nothing sent). `--old` for the choice of notes before version 2.1 | `.venv\Scripts\python tools\measure_memory_load.py` |
| Give the recorded answers of one benchmark run to five states of the app, or follow three statements from the chat to the next one (nothing sent) | `.venv\Scripts\python -m evaluations.personal_model.compare` or `.venv\Scripts\python -m evaluations.personal_model.lifecycle` |
| Give the original recorded answers of benchmark report 8 to the present app (nothing sent) | `.venv\Scripts\python -m evaluations.personal_model.replay_report8` |
| Regenerate bundled artwork after editing [masters](../logos/README.md) | `.venv\Scripts\python tools\prepare_assets.py` |
| Requested Windows executable | `.venv\Scripts\pyinstaller --noconfirm Reflection.spec` → `dist\Reflection.exe` |
| Explicit local worker experiment | Follow [Claude instructions](../CLAUDE.md). The wrapper is `bash tools/delegate.sh LABEL --task-file worker_tasks/x.md --tests tests/test_x.py --out app/x.py` |
| Aggregate existing local worker metrics | `.venv\Scripts\python tools\worker_report.py` |

Keep raw worker output in ignored `worker_logs/`. No desktop linter is configured. Real model evaluations, hardware checks and packaging are separate tasks.
