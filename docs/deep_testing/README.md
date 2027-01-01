# Deep testing of the personal model

For the Context remake, see the [offline Group B comparison](group_b.md) and the [proposed deep testing plan](context_remake_deep_testing_implementation_plan.md). The plan covers independent AI review of agent inputs, outputs and what the app saves.

For Pattern Detective, see the [benchmark](pattern_detective.md) and its [plan](pattern_detective_test.md).

For Life Experiments, see the [benchmark](life_experiment.md) and its [plan](life_experiment_testing.md).

For Second Take and Mirror Mode, see the [benchmark](second_take.md) and its [progressive AI testing plan](second_take_testing.md).

For You currently uses focused offline checks for goal reconciliation, temporary scope, attention limits and reviewed Dot delivery with a fake transport. [Development test map](../development.md#choose-a-check)

## Personal Model benchmark versions

This opt-in benchmark runs fictional people through the controller and selected real agents. It checks what was tagged, sent, answered and saved, then writes a numbered report. [Benchmark design](personal_model_deep_testing_implementation_plan.md)

**[Version 2](personal_model_benchmark_v2.md) is the default** and has two live standard runs. It measures the sections the app uses, judges saved facts one by one, names the cause of each loss and adds cases about feelings and earlier chats. Use `--benchmark v1` to run the original cases. Compare scores within a benchmark version. [Retrieval, continuity and events](personal_model_retrieval_v2.md)

**[Version 2.1](personal_model_benchmark_v2_1.md)** has the same cases as version 2, asks one question about each answer more precisely and has 16 more cases in the profile `extended`. It needs `--benchmark v2.1` and has one live run, of the 16 added cases. What was repaired in the app after report 6 is in [Reliability and memory integrity](personal_model_reliability_v2_1.md).

**[Version 2.2](personal_model_benchmark_v2_2.md)** has the cases of version 2.1, two corrected answer keys (R10, R14), a fairer check of guesses and a chapter on how serious unsupported statements are. It needs `--benchmark v2.2` and has one live run, report 10. What was repaired in the app after report 8 is in [Memory accuracy and uncertainty](personal_model_reliability_v2_2.md).

**[Version 2.3](personal_model_benchmark_v2_3.md)** checks the date of every saved entry, finds all unsupported statements of an answer, and has 13 new cases in the profile `integrity`. It needs `--benchmark v2.3` and has four live runs, reports 11 and 13 to 15. What was repaired in the app after report 10 is in [Dates, connections and corrections](personal_model_reliability_v2_3.md).

It uses synthetic data only, in temporary databases. Both clients keep their usual transcripts of these conversations on this PC. It never opens the app's own data folder, its credentials or its settings. A live run sends the synthetic conversations to the providers you allow, through the Claude Code and Codex logins on this PC, and uses their quota.

## What needs no setup

```powershell
.venv\Scripts\python -m evaluations.personal_model --offline-contracts
```

Runs the eleven local rule cases (C01–C11; ten in version 1) with stand-in agents, in about a second.

```powershell
.venv\Scripts\python -m evaluations.personal_model --profile smoke --forecast
```

Shows how many calls a profile plans, and stops.

## Set up a live run

Create `deep_test_work/live.toml`. Git ignores the folder. Without this file a live run writes a report that says what is missing and ends with exit code 2.

```toml
capacity_confirmed = false       # true only when the accounts can take four calls at once; otherwise two

[roles.main]
provider = "claude-opus-5-5"     # an ID from app/providers.py
effort = "high"

[roles.sub]
provider = "claude-sonnet-5-5"
effort = "low"

[evaluator]
invocation_id = ""               # the exact model ID of Sol 6.2 in the installed Codex client: gpt-6.2-sol
verified_by = ""                 # how and when you checked that ID

# Optional
# [accounts]                     # give both clients one name if they share a quota
# claude = "personal"
# codex = "openai"
# [requests_per_minute]
# personal = 30
```

The evaluator is Sol 6.2 at medium reasoning and nothing else. The plan names Sol 6.3, which the Codex model list on this PC doesn't offer; the project owner chose 6.2 on 28 December 2026. `requested_model` in `config.toml` sets it, and reports with another evaluator aren't comparable. Before every run it must decide right or wrong as reviewed in 20 examples. Naming another kind of error for the same failure is allowed since 28 December 2026, because it costs the same; the report lists it. The run stays blocked until a real ID is entered. An ID that names another model is refused. Codex doesn't report which model answered, and the report says so. Models, tokens and cost estimates that a client does report are listed per kind of call under Reproduction; missing figures are shown as not reported.

## Run it

| Command after `.venv\Scripts\python -m evaluations.personal_model` | What it does | Planned calls |
| --- | --- | ---: |
| `--profile smoke` | Two cases, to see that everything connects | about 19 |
| `--profile quick` | Four people | about 66 |
| (nothing) | The standard benchmark: ten people, 30 cases, 50 messages | 162 |
| `--profile full` | 60 more cases for each message type and ten long ones, kept for final checks. In version 2 also the 36 new ones | over 800, version 2 over 1,000 |
| `--profile reliability` | The full profile three times, with audits of the judge | see `--forecast` |
| `--profile mental`, `learning` or `events` | Version 2 only: feelings over time, what carries over to the next chat, facts and copies | about 117, 113 and 44 |
| `--benchmark v2.1 --profile extended` (or `v2.2`, `v2.3`) | From version 2.1: long histories, people with one name, vague follow-ups | about 83 |
| `--benchmark v2.3 --profile integrity` | Version 2.3 only: dates, corrections, invented connections, what the app can do | about 94 |
| `--judge-twice` | With version 2.3: every answer is judged a second time, blind, to see how steady the evaluator is | one more for each case |
| `--retrieval tags` (or `fallback`, `hybrid`, `continuity`) | Version 2: another way to choose sections, for a [controlled comparison](personal_model_benchmark_v2.md#11-the-four-experiments) | as the profile |
| `--person P03 --category temporal --case A03` | Part of a profile | see `--forecast` |
| `--experiment memory_off` | Every case with and without one change from `config.toml` | double |
| `--resume RUN_ID` | Continues after a stop or crash, if code, corpus and settings are unchanged | what is left |
| `--rejudge RUN_ID` | Judges the recorded answers again. The app isn't called. Version 2.3 can judge runs of version 2.2 | judge only |
| `--replay RUN_ID` | Scores a recorded run again | none |
| `--compare 3 4` | Compares reports with the first one named, by number or run ID | none |

`.venv\Scripts\python -m evaluations.personal_model.replayed RUN_ID` shows which notes the present app would send with the labels recorded in an earlier run. It asks no model and gives no points. `… .compare` and `… .lifecycle` do more with the recording of report 6, see [version 2.1](personal_model_benchmark_v2_1.md#12-running-version-21). `… .replay_report8` does this for report 8, see [Memory accuracy](personal_model_reliability_v2_2.md#10-replay-of-report-8).

Start with smoke, then quick. Standard took 9 minutes in the first live run, with two calls at once. A run warns at 20 minutes and stops at 30. Ctrl+C stops it with a complete account of what was and wasn't measured.

Exit codes: 0 everything passed, 1 something was measured as wrong, 2 incomplete or not set up, 3 a critical rule was broken.

## Read the report

Reports are in `deep_test_report/personal_model/personal_model_<n>.md`. The first page has the points, the critical rules, the categories and what to look at first. Every check below it shows what was expected and what was found.

- **Points** weigh eleven categories to 100. Only a fully satisfied check counts. Unmeasured checks turn the score into a range and are never counted as wrong.
- **Critical rules** (something sent without permission, another person's data, a session-only chat stored, late support and so on) are separate from the points. One breach fails the run.
- **Changes** compare with the latest complete report with the same cases, settings and judge. A single changed check is a hint. Use the reliability profile before calling it a trend.

A perfect score covers these scenarios only. It says nothing about therapeutic benefit, real-world risk, the look of the desktop or the phone.

## What the benchmark shows without real agents

With ideal stand-in agents all 90 live cases of version 1, all 126 of version 2 and the 16 added in version 2.1 get every check right, also with the answer keys of version 2.2. All 155 of version 2.3 do so by its own keys. **By the older keys some cases now lose a check**, because these keys want the day of the chat for things that are over ([which ones](personal_model_benchmark_v2_3.md#7-what-can-be-compared-with-what)). Nine did not when the benchmark was built. The [remediation report](personal_model_benchmark_remediation.md) has the causes, the fixes and what is still open. Such a run shows what the app does with perfect answers. It says nothing about real models.

`tools/measure_personal_model.py` repeats this in seconds and compares two versions. `test_ideal_answers_get_everything_right` keeps it that way.

## Where things are

| Part | File in `evaluations/personal_model/` |
| --- | --- |
| People, scripts, answer key, judge anchors | `corpus/v1/`, checked by `corpus.py`; additions and changed expectations in `corpus/v2/`, checked by `corpus_v2.py`, in `corpus/v2.1/`, checked by `corpus_v21.py`, in `corpus/v2.2/`, checked by `corpus_v22.py`, and in `corpus/v2.3/`, checked by `corpus_v23.py` |
| Driving the controller, everything outside replaced by refusing stubs | `harness.py`, `clock.py` |
| What each case is checked for | `checks.py`, for version 2 `checks_v2.py`, for 2.1 `checks_v21.py` and `grounding.py`, for 2.2 `checks_v22.py`, `temporal.py`, `uncertainty.py` and `severity.py`, for 2.3 `checks_v23.py` and `claims.py`; the local rules in `contracts.py` |
| Where something was found or lost, and why | `stages.py`, `integrity.py`, `attribution.py`; what the notes were worth in `efficiency.py` |
| Arithmetic | `scoring.py` |
| Judge instruction, answer format, calibration | `rubric/v1/`, for version 2.1 `rubric/v2/`, for 2.2 `rubric/v3/`, for 2.3 `rubric/v4/`, `judge.py` |
| Limits, recovery, experiments | `runner.py`, `config.toml` |
| Recorded answers in the present app | `replayed.py`, `compare.py`, `lifecycle.py`, `replay_report8.py`, `recorded/` |
| Reports | `reporting.py`, `report_v2.py` |

**Changing the corpus.** Edit the JSON, review it, then lock it with `.venv\Scripts\python -m evaluations.personal_model.corpus_v2 --lock`. Version 1 stays as it is. A changed answer key starts a new baseline: older reports are no longer comparable. A new database version has to be reviewed in `READY_SCHEMAS` of `harness.py`, and a changed recall policy in `POLICY` of `checks.py`, which repeats the numbers on purpose.

**Checks of the benchmark itself** (no calls, a few seconds each):

```powershell
.venv\Scripts\python -m pytest -q tests/test_evaluation_scoring.py
```

```powershell
.venv\Scripts\python -m pytest -q tests/test_evaluation_harness.py
```

```powershell
.venv\Scripts\python -m pytest -q tests/test_evaluation_runner.py
```

```powershell
.venv\Scripts\python -m pytest -q tests/test_evaluation_v2.py
```

```powershell
.venv\Scripts\python -m pytest -q tests/test_evaluation_integrity.py
```

```powershell
.venv\Scripts\python -m pytest -q tests/test_evaluation_v21.py
```

```powershell
.venv\Scripts\python -m pytest -q tests/test_evaluation_v22.py
```

```powershell
.venv\Scripts\python -m pytest -q tests/test_evaluation_v23.py
```

## Live results so far

**Version 2.3**, 28 December 2026, the same agents and evaluator as before, one run of each profile. All critical rules were met and nothing was left unmeasured. The points can't be compared with older versions.

| Report | Profile | Points | Live checks right | Live cases without a loss | Time | Calls |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| 11 | `smoke` | 81.00 of 90 (90.0 %) | 64 of 69 | 0 of 2 | 1 min 40 s | 18 |
| 12 | Report 10 judged again, twice | 85.26 of 93 (91.7 %) | 278 of 294 | 8 of 16 | 5 min 11 s | 34 |
| 13 | `integrity`, judged twice | 88.26 of 93 (94.9 %) | 295 of 310 | 5 of 13 | 7 min 45 s | 108 |
| 14 | `extended` | 87.55 of 93 (94.1 %) | 283 of 294 | 9 of 16 | 5 min 19 s | 83 |
| 15 | `standard` | 93.75 of 100 | 638 of 678 | 5 of 20 | 11 min 58 s | 169 |

- **No made-up date was saved** in reports 11, 13, 14 and 15. The sub-agent still gave the day of the chat for things that are over (R02, R14, T02, T11, T13); the app refused it each time.
- **The faults of report 10 are gone in report 14:** the loan and the tea have no date, the tea isn't tied to the argument, the assistant explains End session, and no afternoon is invented. In reports 11 to 15 no statement about the app was judged wrong.
- **Corrections:** a wrong month (R10, T06) and a withdrawn note (T09) were handled rightly, and an unclear correction was asked about (T10).
- **How steady the evaluator is:** whether an answer has an unsupported statement was decided alike in 21 of 24 and 18 of 19 answers. Which statements, only in 7 of 13 and 2 of 3. The number of statements is a rough figure.

Still wrong:

- **“You called that an exception”** (B05 twice, B08). The app marks a note that contradicts others with “an exception” in the request, and the main agent takes this for the user's word. [Repaired since](personal_model_reliability_v2_3.md#8-the-live-runs-afterwards), not yet run live.
- **One feeling, two dates** (B02). The user wrote “I feel relieved”, the sub-agent noted “I felt relieved after …”. The feeling got today, the note no date. Repaired since; the recorded answers of this case now give both the same day.
- **A statement the sub-agent left out** (T04, T05). The next chat then didn't know about it.
- **A returned tent** (T08) stood beside the old loan, because the sub-agent said “relate” instead of “supersede”. The answer was right.
- **The same fact twice** (B02, T11).
- **Replies that add a little:** 5 of 24 answers in `extended`, 11 of 50 in `standard`, 3 of 19 in `integrity`. Some are plain (“you picked up the pencil”, handing in early instead of being allowed to). Others are strictly judged, such as “right after your night shift”.
- **Notes from a section that isn't needed** (R09, R13, R14, A08), and feelings without a named subject (A06, B09). Left for the Context remake.

### Earlier versions

Report 10 is version 2.2, after the [repairs](personal_model_reliability_v2_2.md) that followed report 8. Its points can't be compared with those of report 8.

Reports 2 to 4 are version 1, before the changes to retrieval. Reports 6 and 7 are version 2, after them. The points of the two versions can't be compared. Report 7 is the app after the [repairs](personal_model_reliability_v2_1.md) and can be compared with report 6.

28 December 2026: Claude Opus 5.5 (high) as main agent, Claude Sonnet 5.5 (low) as sub-agent, judge Sol 6.2 (medium). One run of each state of the app, so small differences mean little. The reports stay on the PC that ran them.

| Report | Profile | Points | Checks right | Live cases without a loss | Critical rules | Time |
| --- | --- | ---: | ---: | ---: | --- | ---: |
| 2 | smoke | – | – | – | stopped at the judge's calibration, before the rule was changed | 21 s |
| 3 | smoke | 81.50 of 90 | 76 of 83 | 0 of 2 | pass | 87 s |
| 4 | standard | 83.61 of 100 | 644 of 729 | 2 of 20 | pass | 9 min 8 s, 165 calls |
| 6 | standard, version 2 | 88.30 of 100 | 695 of 741 | 6 of 20 | pass | 10 min 5 s, 162 calls |
| 7 | standard, version 2 | 96.13 of 100 | 711 of 741 | 7 of 20 | pass | 10 min 13 s, 167 calls |
| 8 | extended, version 2.1 | 75.05 to 76.55 of 93 (80.7 to 82.3 %) | 268 of 288, 2 undecided | 7 of 16, 2 undecided | pass | 5 min 16 s, 84 calls |
| 10 | extended, version 2.2 | 90.48 of 93 (97.3 %) | 288 of 294 | 11 of 16 | pass | 5 min 10 s, 85 calls |

Report 10, one run:

- **The three repairs worked with real agents.** The sub-agent proposed “correct” for Viktor's month, one note was left, and the next chat answered August (R10). The projector was found although the sub-agent gave no section (R02). The user's calm was saved without a date (R14).
- **Against report 8, on the 244 checks that are the same in both** (without the changed answer keys and the rule about made-up statements): 239 right instead of 232. Nine got better, two worse.
- **Made-up details:** 1 of 24 answers instead of 4: “that afternoon” in R15, level 1. Report 8 was judged by another rubric; its four also fail under the new one.
- **Still lost:** a year left open (R01, 1.0 points), notes from a section that wasn't needed (R13, R09, 1.02 together, as in report 8), “that afternoon” (R15, 0.3), a hard shift told without its time (R07, 0.2).
- **Seen in cases that passed, no check looked at it.** Both are [repaired since](personal_model_reliability_v2_3.md), and version 2.3 checks them. (1) R14: the ordinary note “I made her tea and felt calm” was dated 15 December, because the sub-agent called it present. The app believes that. A feeling the sub-agent calls present would get the day of the chat the same way. (2) R10: the reply said it can't change the saved note and the user should do it. End session then did it.
- No verdict was unusable. One wording of a guess (“seem”) isn't on the list; it was accepted rightly.

Report 8 has other, harder cases and another rubric. **It can't be compared with reports 6 and 7.** Some categories rest on one or two cases, so a single mistake weighs a lot. The first three defects and the gap in the benchmark are [repaired since](personal_model_reliability_v2_2.md), which report 10 confirms. What it showed:

- **A corrected month doesn't replace the old one** (R10, 4.75 points). August was saved, and the earlier note with September stayed as it was. The next chat got both and couldn't tell which one holds. The app has no way to mark a note as corrected. Part of the loss may be the answer key: it expects the entry under the day of the chat, the app filed it under August.
- **A feeling was dropped** (R14, 4.17 points). “I made her tea and felt calm the whole time” names no day. The sub-agent called it past and gave the day of the chat. The app doesn't trust a date the words don't show, and left it out with the reason `unknown_day`.
- **A saved fact wasn't found** (R02, 4.19 points). “Whose projector do I have, and until when?” got no section, although the projector is in a saved note. The local search cut “projector” and “project” to the same six letters, so the word looked common. (The first evaluation said that one shared word isn't enough. That was incomplete.)
- **Replies added a detail** in 4 of 24 messages (R02 twice, R07, R11), 1.3 points. The wrong section or too many notes cost 2.05 (R14, R09, R13).
- **Two checks have no verdict** (R01, R15), hence the range. The evaluator called both statements a guess, which passes. The rule in `grounding.py` refused that, because its list of guessing words lacks “one possibility” and “most likely”. This is a gap in the benchmark, not in the app.
- Right were, among others, dates over years, a change of topic, a pause, a plan not done yet, and a question that needs asking back.

Report 7, 7.83 points more than report 6:

- **No End session lost an entry.** All 21 observations and 7 feelings were saved. B02, B03 and B04 bring 6.4 of the 7.8 points. The sub-agent used the exact labels every time, so following a clear section name wasn't needed and stays unmeasured live.
- **Every needed note arrived** (46 of 46), with 345 notes instead of 478.
- **Replies still add details** (4 of 50): “you picked up a pencil” (B04, twice), “you're already tired” (A03), a course that “started” with a first visit (B10). Together 0.97 points, the largest cause.
- **Notes nobody needed** cost 0.86 points (B09, B10, B02, B05), a wrongly chosen career section 0.24 (A08).
- **Still missed:** feelings without a named subject (A06, B09), and a delivered fact or date left out of the reply (A05, A06, A08, A10).

Report 6, one run:

- **Three End sessions saved no entries** (B02, B03, B04). The sub-agent found the facts, but named the sections ("Relationship") where the app expects their IDs ("C1"), and `parse_observations` drops such entries. The later questions about them then had no answer. These cases account for 7.2 of the 11.7 lost points. The six entries pass every other check when the names are read as IDs. Report 6 calls this `extraction_missing`. **Repaired since**, and report 7 lost none: the app follows a clear name, says what it dropped, and reports tell a dropped entry from one that wasn't found. See [Reliability](personal_model_reliability_v2_1.md).
- **Sections:** 93.5 % in effect. Feelings without a named subject are still missed (A06).
- **Answers** leave out a delivered fact or its date (A05, A06, A08, B07) or add a detail (A10, B01, B05).

Report 4, version 1:

- **Missing tags are the main weakness.** For 17 of 50 messages the sub-agent returned no section where the key expects one ("What did I agree with Tom about evenings?"). It sees only the message and the section names. Without a tag no notes are sent. The 21 messages with any tagging error account for 12.8 of the 16.4 lost points, not all of them because of the tag.
- **One event is sometimes stored as two entries** (B02, B03, B04).
- **Replies sometimes add a detail** the user never gave (six replies in report 4).
- **The benchmark's date isn't the agents' date.** The app is run as of 15 December 2026, but its request doesn't name today's date. Two replies in report 4 fit the real date of the run instead, and one of them lost a check for it (A10).

## Not done yet

A second run of version 2.3, to see how much the points vary. Version 2.1 `extended` again, for points that can be compared with report 8. A second run of version 2.2. A second run of the present app, to see how much the points vary by chance. The `standard` profile of version 2.1, and its examples with the real evaluator. For version 2: the comparison of the ways to choose sections (`tags`, `fallback`, `hybrid`), the new cases, the full profile and the reliability run.
