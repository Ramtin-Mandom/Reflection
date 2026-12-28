# Reflection development

Work desktop first. Preserve the installed phone client's behavior while iterating. Implement Android features at an approved milestone or on explicit request. For a change affecting both platforms, update the affected row in [feature parity](docs/feature_parity.md). Leave it alone for desktop cosmetics and internal refactors. See [synchronization](docs/mobile_app_synchornization.md) for release work.

## Keep each change small

- Read the relevant code and the one guide you need from [docs](docs/README.md). Work within the requested milestone. Keep existing user edits. Update only the docs whose behavior, setup, design or decisions changed.
- Run PowerShell at the repository root. Use `.venv\Scripts\python -m app` with a disposable `REFLECTION_DATA_DIR` for synthetic use. See [setup and checks](docs/development.md) for build commands and a test map. For Android changes also read [android-app/AGENTS.md](android-app/AGENTS.md).
- Select the smallest meaningful check after a coherent change, e.g. `.venv\Scripts\python -m pytest -q tests/test_layout.py::test_panel_modes_by_width`. Add a focused regression case only for a missing behavior. When a changed feature crosses a boundary, exercise that path once with temporary storage or fakes. Preserve the old phone request and response shape when changing shared behavior.
- Reuse passing results until a relevant input changes. No routine full suites, builds, blanket lint, live services or repeated checks. Docs-only edits need link, path or example checks only. Run E2E only when explicitly asked. Report what ran, failures and material gaps.

## Boundaries

- Python 3.12, Tk/ttk and SQLite. Keep database access behind the controller. UI sends intents and renders plain text. Phone handlers use the existing bridge. Workers return results to the UI thread with cancellation, error and shutdown handling.
- Preserve visible content, selection, drafts, focus and scroll. Update the smallest affected region. Measure before adding caching or concurrency. See [frontend method](docs/frontend_method.md) for visual changes.
- Use synthetic examples and fixtures. Keep private data, credentials, exports, prompts and recordings out of Git and diagnostics. Preserve local defaults, explicit remote consent, Slack delivery safeguards and offline help. Formal End session sends nothing before its review and stays reversible. Session-only changes to persistent contexts and goals need an explicit save. Yapping skips routing and summary commits.
- Keep direct deletion, credential setup and files on PC. See the [known card exception](docs/feature_parity.md#destructive-cards) before touching phone proposals. Schedule Maxing is deferred. Use only its supported HTTP API, read-only first, with explicit in-app approval for any future writes. Never open its database.
