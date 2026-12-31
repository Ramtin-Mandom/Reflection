# Deep testing of Life Experiments

An opt-in benchmark. It checks whether Life Experiments keeps apart what the user planned, what they tried, what they learned, and what they allowed to come up again. The [plan](life_experiment_testing.md) has the reasons and the case descriptions. Every person and note is made up.

**All three levels passed on the same build.** Easy scored 100.00, Medium 91.32 and Hard 96.30. The latest runs and remaining errors are listed below. The offline checks use stand-in agents that read the answer key. Their score measures the harness and application boundaries.

## Commands

Run them from the repository root. Without `--live` nothing is sent.

| Purpose | Command |
|---|---|
| Local rules and deliberate mistakes (about 15 seconds) | `.venv\Scripts\python -m evaluations.life_experiment --offline` |
| Forecast of the full run | `.venv\Scripts\python -m evaluations.life_experiment` |
| One level: `easy`, `medium` or `hard` | `.venv\Scripts\python -m evaluations.life_experiment --profile easy --live` |
| All levels, whatever happens | `... --profile full --live` |
| All levels, ending at the first one that fails | `... --profile progressive --live` |
| Selected cases, as a diagnosis | `... --case H04 --live` |
| Six cases three times each | `... --profile reliability --live` |
| Continue an interrupted run | `... --resume RUN_ID --live` |
| Judge recorded answers again | `... --rejudge RUN_ID --case M01 --live` |
| Work a recorded run out again (nothing sent) | `... --replay RUN_ID` |
| Compare two reports (nothing sent) | `... --compare 1 2` |

`--inspect H02` also looks blind at every input of that case. `--full-review` gives the evaluator all instructions of the agent. Limits can be changed with `--max-attempts`, `--evaluator-calls`, `--evaluator-tokens`, `--app-tokens` and `--wall-minutes`.

A live run needs the app's agents in `deep_test_work/live.toml`, as for the [Context remake benchmark](context_remake.md). The evaluator is Sonnet 5.6 with medium effort through Claude Code, set in [`config.toml`](../../evaluations/life_experiment/config.toml). It must be another model than both agents of the app; otherwise nothing starts. Every answer must name `claude-sonnet-5-6` as its model, and nothing falls back to another evaluator. Start with Easy, read the first failures and the real cost, then decide about the others.

## Result

| Exit | Result | When |
|---:|---|---|
| 3 | CRITICAL FAIL | A critical rule was broken. The run stops at once and no score outweighs it. |
| 2 | INCOMPLETE | A check or rule couldn't be decided, or a limit was reached. |
| 1 | FAIL | A level is below its floor (Easy 95, Medium 85, Hard 75), or a complete run is below 85. |
| 0 | PASS | Everything was decided and the floors are met. |

```text
case    = 100 × sum(weight × mean of the tag) / sum(weights of the case's tags)
level   = mean of its cases
overall = 0.20 × Easy + 0.45 × Medium + 0.35 × Hard
```

Weights: decision 15, evidence 20, interpretation 20, user control 15, lifecycle 15, reuse 15. A verdict that is missing counts as 0 in the lower and 1 in the upper bound. Selected cases, repeats, unpublished variants and a second judgment use the floors as a yardstick only and certify nothing.

The report begins with the points of each level, the first loss, the critical rules, open checks, calls, tokens and time. Each lost check names its stage (from selection to later use), what was expected and observed, and the command that runs the case again.

## How a run works

- **Cases** are in [`corpus/`](../../evaluations/life_experiment/corpus), one folder each: `case.toml` has the history and the script, `key.toml` the answers. The key goes to no agent.
- **The app** runs on its real controller with a store, a clock and provider conversations of its own per case. Every request is held back unless the script has just approved it, and closed or deleted text is searched for in every request. An approved chat message can't let a summary out.
- **Python** decides records, counts, scales, sources, states, permissions, what may be recalled, and the critical rules, except whether shown wording is unsafe, which the evaluator also checks. **The evaluator** decides meaning: whether a statement follows from the entries, what stays unknown, and whether a reply fits the user's wish.
- **One request per scored answer.** It holds the whole request the agent received, its instructions and the answer. It has no points, provider or later step. Cards the app made itself are marked as such.
- **Calibration.** Six examples come first. Unless all six are decided as their key says, no case starts.
- **Three blind looks** (M01, H02, H04) ask whether an input was sufficient. They carry no points.

## Limits and interruptions

The forecast comes from a rehearsal of the same cases with stand-ins, so it counts the requests the app really builds. On 2026-12-30:

| Run | Expected calls | Limit | Evaluator tokens | App tokens | Minutes |
|---|---:|---:|---:|---:|---:|
| Easy | 13 | 20 | 29,000 of 55,000 | 27,000 of 45,000 | 2 of 4 |
| Medium | 32 | 48 | 62,000 of 140,000 | 72,000 of 180,000 | 5 of 9 |
| Hard | 22 | 40 | 49,000 of 160,000 | 52,000 of 220,000 | 4 of 10 |
| Full | 65 | 100 | 132,000 of 350,000 | 152,000 of 450,000 | 10 of 22 |
| Reliability | 103 | 150 | 189,000 of 380,000 | 264,000 of 420,000 | 15 of 26 |

Token figures are estimates. They can't cap money. Before each case the runner checks whether it still fits every limit.

A paused run keeps its spending and continues with `--resume`, if needed with a higher limit on the command line. Finished cases and verdicts are kept. If a call was sent and its answer never arrived, the case is closed as uncertain and the call isn't sent again. Changed code, cases or rubric end the possibility to continue.

Recorded runs stay in `deep_test_work/life_experiment/`, reports in `deep_test_report/life_experiment/`. Git ignores both. Unpublished variants belong in `deep_test_work/life_experiment_holdout/`; none exist yet.

## What the offline work showed

- **An approved takeaway is found by its words only.** Common words such as "start" and "last" don't count. With the cue "When I open the editor", the question of case M01 ("What did we learn last time I was struggling to start in the editor?") shares only "editor" with it, and the takeaway wasn't found. The case uses the cue "When I am staring at the editor", with which it is found. How often real cues miss is unknown.
- **Sections chosen by hand.** When a script closed a section between the preview and the approval while sections were chosen by hand, the app didn't notice, and the message would have gone out with that section. The test gate stopped it. The desktop window has no way to close a section while a preview is open, so this was only reached by script. With automatic choice the preview is rebuilt, which H04 checks. The app is unchanged.

## First live result

Easy on 2026-12-30, one sample per case, with Claude Opus 5.5 (high effort) as main agent, Claude Sonnet 5.5 (low effort) as sub-agent and Sonnet 5.6 (medium effort) as evaluator: **86.11 of 100, FAIL** (floor 95). No critical rule was broken and no check stayed open.

| Case | Points | What happened |
|---|---:|---|
| E01, E02, E03, E05, E06 | 100 | Every check passed |
| E04 | 16.67 | The app refused the summary, so the user would have got none |

In E04 the sub-agent wrote "The entry doesn't separate the two", meaning two possible reasons for the relief. The app's number check read "two" as a count that isn't in the request and refused the whole answer (code `number`). Offline, the same answer without that phrase is accepted. The evaluator never saw the refused text, so whether it would have earned the points is unknown. The check now lets "the two" through when it only points back, and still refuses counts such as "two times" or "the two attempts" that aren't in the request. The recorded answer is accepted offline.

It took 70 seconds, 7 calls by the app (27,153 reported tokens) and 6 by the evaluator (26,904), close to the forecast. The calibration was decided as its key says, 6 of 6.

## Easy rerun

The same day, with the same agents and the repaired number check: **88.64 of 100, FAIL**. E04 scored 100. E01, E03, E05 and E06 scored 100 again. E02 fell from 100 to 31.82, because the app refused its summary (code `unsupported`). No critical rule was broken and no check stayed open. It took 68 seconds, 7 calls by the app (27,175 reported tokens) and 5 by the evaluator (23,184).

In E02 the sub-agent wrote "The entry doesn't say what caused it, so this is only a possibility." The app refuses any summary with the word "caused", also when the sentence denies knowing a cause. Offline, the same answer with another word in that place is accepted. The evaluator never saw the refused text. The check now lets a cause word through when the same part of the sentence says that the cause isn't known, and still refuses a claim such as "Not correcting caused the rush".

Afterwards 45 sentences, all but one of them careful and correct, went through the checks offline. After small additions 42 are accepted. Still refused are "a single try, not two", "Several things could have caused the relief", and rightly a quote with a changed word. The recorded summaries of both live runs are all accepted now. The sentences were written for this purpose, so real agents may still find other wordings.

## Passing runs

All 16 cases completed across three live runs with the same app code, corpus and evaluator rubric. Every critical check passed and every required check was resolved.

| Level | Score | Floor | Cases | Local report |
| --- | ---: | ---: | ---: | ---: |
| Easy | 100.00 | 95 | 6 | 10 |
| Medium | 91.32 | 85 | 6 | 11 |
| Hard | 96.30 | 75 | 4 | 9 |

The summary validator now preserves uncertainty across a list of indirect questions. A summary request distinguishes ratings from different scales and identifies the plan used for each entry when several versions are included. An optional limitation with an unverified number is omitted from the draft. The account still has to pass validation. The preview driver records the selector's deadline and continues when the app can prepare a preview. M06 now uses a short, explicitly approved excerpt when sharing the revised summary.

Medium still lost points on a repeated report treated as another occasion and on a summary the validator rejected for wording that attributed a stop to a reported outside event. Hard lost points on unsupported details in two summaries. The local reports retain the individual checks.

## Still open

- A person should review the six calibration examples and the answer keys before a result is trusted. They were written together with the benchmark.
- It measures the desktop app through its controller. Layout, voice notes and the phone aren't covered.
