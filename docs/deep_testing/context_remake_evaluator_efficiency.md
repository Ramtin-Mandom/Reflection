# How the Context remake benchmark reduced GPT usage

The efficient evaluator used **90.1% fewer reported GPT tokens** to grade the same 40 recorded cases. It made fewer requests and sent less material per request. All 40 cases, the scoring weights and the nine critical rules stayed in place.

See the [benchmark guide](context_remake.md) for setup and the [original testing plan](context_remake_deep_testing_implementation_plan.md) for the questions the evaluator answers.

## What we measured

Report 3 ran the app and the original evaluator. Report 5 ran the efficient evaluator on **the same saved conversations and app results**, with zero new Claude calls. This isolates the difference in evaluation from variation in the app's replies.

| GPT evaluator measure | Report 3 | Report 5 |
| --- | ---: | ---: |
| Blind input review attempts | 308 | 10 |
| Output grading and calibration attempts | 103 | 91 |
| All GPT attempts | 411 | 101 |
| Reported tokens for blind input reviews | 3,599,538 | 41,561 |
| Reported tokens for grading and calibration | 1,390,585 | 451,730 |
| Total reported GPT tokens | 4,990,123 | 493,291 |
| Average reported tokens per attempt | 12,141 | 4,884 |
| Calibration examples correct | 20/20 | 20/20 |
| Benchmark score | 84.7/100 | 84.6/100 |

Report 5 saved **310 GPT attempts and 4,496,832 reported tokens**. About 79% of the token savings came from the input-review stage. These figures include cached input. They measure reported token traffic, not the percentage of a subscription restored. Report 3 also included interrupted attempts, so a future run may save a different amount.

Report 6 tested the shorter workflow on four fresh smoke cases. It used 19 GPT calls and 95,553 GPT tokens, plus 42 Claude calls. It provides a separate check that the workflow runs end to end. The 90.1% comparison comes from reports 3 and 5.

## Where the savings came from

### 1. Sample diagnostic reviews

The original evaluator looked at each selection menu, each main request and each comparison or organization request before seeing the corresponding output. These blind reviews help explain whether an agent had enough information. They carry no points.

The standard run now uses [ten fixed diagnostic inputs](../../evaluations/context_remake/config.toml) covering several kinds of decisions. In report 5 it sampled 10 of 182 inputs and deliberately skipped 172. Report 3's 308 attempts include repeat requests. Every scored answer and relevant End session result still goes through evaluation. The smaller sample cannot describe the answerability of all 69 requests.

### 2. Reduce the fixed cost of each GPT request

Each review starts a fresh conversation so one verdict cannot influence the next. The original Codex client also supplied coding instructions, project guidance and tool descriptions each time. The project's initial measurements attributed about 11,800 tokens of a small 12,400-token review to that setup.

The benchmark's [lean client](../../evaluations/context_remake/lean.py) supplies the reviewer's instructions directly and omits unrelated coding context. The measured fixed overhead fell to roughly 2,400 tokens in that client version. The app's own provider adapter, account, model, reasoning effort and sandbox stay unchanged. Recheck the local preview after client upgrades because some settings depend on the installed version.

### 3. Send the evidence once

[Material preparation](../../evaluations/context_remake/material.py) removes repeated references and irrelevant style instructions, keeps the conversation evidence needed to judge claims, and includes the full app instructions when a reply discusses app behavior. End session checks refer to saved notes by label so several questions can share one copy.

When earlier section notes exceed 2,500 characters, efficient review retains cited notes and those that share significant wording with the overview. This can miss evidence expressed through a paraphrase. Inspect the full material before treating a disputed omission as an app failure.

### 4. Prevent avoidable retries

[Review schemas](../../evaluations/context_remake/review.py) constrain the evaluator to labels and evidence IDs supplied in that request. Python validates citations and handles exact wording matches. If a response needs repair, the second request includes only unresolved checks and the evidence they need. A valid unfavorable verdict stands.

Report 5 needed no repairs. Python settled nine checks directly. No cached verdict was reused in that run, so reuse did not account for the measured improvement.

## What changed in quality

The reports agree on 307 of 320 evaluator-related rows. **24 rows were never reached in either run.** Excluding those gives a more useful measure of agreement on scored rows.

| Scored rows | Same result | Agreement |
| --- | ---: | ---: |
| Overview checks | 14/22 | 63.6% |
| All other checks | 269/274 | 98.2% |
| Combined | 283/296 | 95.6% |

These are repeatability figures. Agreement cannot establish which verdict is correct. Eight of the 13 changes involve overviews. In C09b the reviewer read the date beside a note as possibly the recording date, even though the stored field describes the event. C02a in report 6 exposed the same ambiguity.

The next evaluator change should label event time and recording time explicitly, retain unknown or partial dates, and check that necessary evidence survived shortening. Recheck the affected examples before spending another full run. Record any rubric change separately so the original measurements remain reproducible.

## Choose the least expensive check that answers the question

Run these commands from the repository root. They make **no live model calls**.

```powershell
# Forecast the standard run and its limits.
.venv\Scripts\python -m evaluations.context_remake --profile standard

# Check local behavior with stand-ins.
.venv\Scripts\python -m evaluations.context_remake --offline

# Replay saved verdicts against the current evaluator preparation and scoring.
.venv\Scripts\python -m evaluations.context_remake --replay 3

# Compare the instruction overhead of the two Codex clients locally.
.venv\Scripts\python -m evaluations.context_remake.lean
```

Replay needs the saved run in `deep_test_work`. It can detect lost evidence and changed scoring, but it cannot predict how GPT would judge a revised prompt.

For an approved live investigation, use `--rejudge` with `--case` to grade only selected recorded cases. Add `--inspect` for all blind inputs in a particular case. Use `--full-review` when the question concerns material that efficient review omitted. That option restores comprehensive evidence coverage while retaining the current client and schema improvements.

[Usage accounting](../../evaluations/context_remake/usage.py) tracks evaluator calls and tokens separately. The standard efficient defaults are 160 evaluator attempts and 1,000,000 evaluator tokens. Missing usage reserves an estimate against the budget and remains flagged in the report. Keep the original numbered reports under `deep_test_report/context_remake/` for comparison.
