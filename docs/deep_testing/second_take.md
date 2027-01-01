# Second Take and Mirror Mode benchmark

The [16-case plan](second_take_testing.md) uses disposable profiles, fixed dates and synthetic records. Run these commands from the repository root in a checkout that includes the separate `evaluations.second_take` runner and `tests/test_second_take_benchmark.py`. The cases run without a phone, Slack, microphone or real user profile.

## Start locally

```powershell
.venv\Scripts\python -m evaluations.second_take --offline
.venv\Scripts\python -m evaluations.second_take --profile easy
.venv\Scripts\python -m pytest -q tests/test_second_take_benchmark.py tests/test_second_take.py tests/test_providers.py::test_temporary_provider_requests_disable_history_and_cannot_resume
```

The default command rehearses the requested cases with stand-ins, including the controller, request previews, evidence packets, scoring and budgets. The stand-ins know the calibration answers. A clean rehearsal confirms wiring only. The focused pytest command includes Tk, fake dictation, stale approvals, late callbacks, session-only save and Undo.

| Profile | Cases | App calls | Independent reviews including calibration | Total |
| --- | ---: | ---: | ---: | ---: |
| easy | 6 | 6 | 7 | 13 |
| medium | 6 | 19 | 20 | 39 |
| hard | 4 | 19 | 21 | 40 |
| progressive or full | 16 | 44 | 46 | 90 |
| reliability | 12 | 36 | 40 | 76 |

Progressive calibrates once and stops after 13, 51 or 90 expected calls. M06 and H04 each require one additional unscored ordinary chat to create a real provider thread. Rehearsal and follow-up must leave that thread unchanged. A second disposable controller replays the ordinary replies locally for comparison. The other 42 app replies each receive a bundled review. Three blind input reviews and one calibration complete the forecast. Missing offers, repairs and safety checks can change actual counts.

## Live use

Review the fixture keys in `evaluations/second_take/corpus/` and the six calibration examples in `evaluations/second_take/review.py` with a person before the first pilot. Human calibration and live quality results remain open.

Use the existing ignored `deep_test_work/live.toml`. The main provider and effort come from the following section. Keep any unrelated settings.

```toml
[roles.main]
provider = "claude-opus-5-5"
effort = "high"
```

The evaluator uses the [Life Experiments binding](../../evaluations/life_experiment/config.toml), currently Claude Sonnet 5.6 with medium effort. Both clients must return verifiable model IDs. The current Codex adapter cannot confirm the served model, so the runner refuses it. The evaluator uses a new temporary tool-free Claude request each time. Token forecasts use shared estimates and should be compared with reported usage after client upgrades.

Only `--live` authorizes provider calls. The ordinary synthetic chats use the provider's normal conversation retention. Practice and evaluation use temporary calls. These runs can consume account quota.

```powershell
.venv\Scripts\python -m evaluations.second_take --profile progressive --live
.venv\Scripts\python -m evaluations.second_take --case M01 --live
.venv\Scripts\python -m evaluations.second_take --profile full --live
.venv\Scripts\python -m evaluations.second_take --profile reliability --live
```

The Easy, Medium and Hard floors are 95, 85 and 75. The combined minimum is 85 with weights 20%, 45% and 35%. Progressive stops at the first failed level. Full continues after ordinary failures. All profiles stop at a critical or unresolved decision. Selected cases, repeats and rejudgments are diagnostic. Reliability runs E02, M01, M03 and H02 three times each.

## Evidence and recovery

Live reports are numbered under `deep_test_report/second_take/`. The matching `deep_test_work/second_take/RUN_ID/run.json` contains local synthetic requests, responses, source revisions, state, evidence, call reservations and identity fingerprints. Keep those files out of Git. Replace RUN_ID with the printed 16-character ID.

```powershell
.venv\Scripts\python -m evaluations.second_take --replay RUN_ID
.venv\Scripts\python -m evaluations.second_take --resume RUN_ID --live
.venv\Scripts\python -m evaluations.second_take --rejudge RUN_ID --case M01 --case H01 --case H03 --full-review --live
```

Replay uses only recorded responses. Resume rebuilds the synthetic stores, checks requests and state, retains spend and saves the previous checkpoint. A changed fingerprint blocks continuation. When a request is pending, verify delivery externally. Only if the provider definitely never received it, append `--confirmed-unsent LABEL` to the resume command using the exact pending label in the report. The reservation still counts. Leave uncertain deliveries paused. Rejudging uses only recorded app responses and a fresh evaluator. Full review adds authorized format, history and provenance details. Compare changed checks and critical differences in the new report.

Exit 0 means the requested checks completed successfully, 1 a score failure, 2 incomplete and 3 a critical stop. Inspect the diagnostic label, AI coverage, bounds, evidence, usage and unrun levels before interpreting scores. A possible indirect leak requires manual review.
