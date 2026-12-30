# Deep testing of the Context remake

An opt-in benchmark for the [Context remake](../blueprint/context_remake_plan.md). It plays fictional conversations through the real controller and follows each fact: which sections the sub-agent was offered, which it chose, which notes the main agent received, what it answered, what End session saved and what the next chat makes of it. A separate evaluator judges what needs judgment. Everything that can be counted is checked in Python.

It is built after its [plan](context_remake_deep_testing_implementation_plan.md), which holds the reasons. The [Group B comparison](group_b.md) stays as the quick offline check, and the [benchmark of the personal model](README.md) stays as it is. Points of the three can't be compared.

**The milestone is complete since 30 December 2026.** Broader live validation is put off, see [what is still open](#still-open). The compact choice of sections became the default after the [live comparison](#first-live-result).

**The one complete live run: 84.7 of 100 (report 3, `standard`).** All 40 cases finished and all nine critical rules were kept. The targets of 90 points and 95 % of the required facts were missed. Main agent Opus 5.5 (high), sub-agent Sonnet 5.5 (low), evaluator Sol 6.2 (medium). The run was paused once, at 16 of 40, because the evaluator's plan was used up. Reports 1 and 2 were short attempts whose points say nothing.

| Measured | Result |
| --- | --- |
| Required facts that reached the main agent | 53 of 77 (69 %) |
| Delivered facts used correctly | 48 of 53 (91 %) |
| Notes and feelings kept at End session | 24 of 24, with the right date 19 of 24 |
| Confirmed answers about the wrong person, major unsupported statements | 0 |
| Half of the replies within | 10 s |

What cost the points:

1. **The limit of 5 seconds for choosing sections.** The first choice took 4.0 seconds in the middle. The second one was cut off **35 of 35 times**, and the first one twice. 16 of the 24 missing facts were lost there. If every check that failed for this reason had held, the total would be 92.0. That is an upper bound, because a finished choice can still be wrong. Local word matches rescued 22 facts.
2. **The first menu says too little.** It shows ten general sections and that some have subsections, not which. Where the sub-agent picked a section without any notes (C06a, C06d, C08a), nothing was sent and the main agent said that it knew nothing.
3. **Lost days.** Five notes lost the day the user had said, although the sub-agent had returned the right one each time (C03b, C04d, C05a, C08c, C09c). It is the first finding in the table further down.
4. **What a date means.** The main agent took the date of a note for the day it was written and left the day of the event open (C04c, C04d, C10c). Its instructions only call it "a note's date".
5. **Overviews say more than the notes.** 15 of 25 failed the strict check, mostly for small additions. A clear one: "I hold my breath without noticing" became "I noticed I hold my breath" (C04d).

**Doubtful verdicts.** Seven failed checks look too strict or unfair: the action checks of C02a, C02d and C06c, the drawknife in C03b, and three overviews in C05a and C09c. For those three the evaluator wasn't shown the day a note was written down, which the author of the overview had. With all seven passed the total would be 85.3. The verdicts were left as they are. Since then the evaluator is shown that day.

**These figures describe the app before the [repairs of 29 December](#repaired-after-report-6).**

## Without any setup

```powershell
.venv\Scripts\python -m evaluations.context_remake --offline
```

Checks 20 local rules in about six seconds: upgrade and reopening, what may leave in each mode, closed notes and closed namesakes, deadlines and limits, branch sizes, partial and stale changes, Undo, interrupted saving, and whether planted faults get the right diagnosis. Every live run starts with them and stops if one fails.

```powershell
.venv\Scripts\python -m evaluations.context_remake --profile smoke
```

Without `--live` a profile only shows how many calls it needs. Nothing is sent.

## Live runs

A live run uses the same `deep_test_work/live.toml` as the [other benchmark](README.md#set-up-a-live-run) and the same lock, so the two never run at once. The evaluator is Sol 6.2 at medium reasoning. Before the first case it has to judge 20 reviewed examples as expected.

| Profile | Cases and configurations | Runs | Calls, expected / at most | Evaluator: calls, tokens | Evaluator budget | With `--full-review` |
| --- | --- | ---: | ---: | ---: | ---: | ---: |
| `smoke` | C02a, C04a, C08a, C10a | 4 | 52 / 103 | 19, 93,000 | 40, 250,000 | 39, 175,000 |
| `standard` (default) | All 40 cases, each in its own configuration | 40 | 321 / 644 | 101, 514,000 | 160, 1,000,000 | 248, 1,114,000 |
| `compare` | Eight cases in all five configurations, normal and deep | 80 | 503 / 1,033 | 153, 797,000 | 260, 1,600,000 | 418, 1,876,000 |
| `holdout` | The 16 sealed cases, `people` and `links`, normal and deep | 64 | 194 / 420 | 66, 344,000 | 200, 1,200,000 | 194, 857,000 |
| `reliability` | Eight cases three times, judged twice | 24 | 193 / 386 | 94, 487,000 | 200, 1,200,000 | 173, 852,000 |

The token figures are forecasts from the recorded requests of report 3 with today's rubric. Judging its 40 cases again live (report 5) took 101 calls and 493,291 tokens. "At most" counts every permitted selector call, one retry and one repair of each unreadable answer. The ceilings for all calls together are in [`config.toml`](../../evaluations/context_remake/config.toml). The estimate of minutes in the forecast rests on planning values and not on measurements.

All configurations choose sections as the app does, so compact by now; `staged` is `people` in two steps. Reports 1 to 6 were staged throughout, so a difference from them includes this change.

### Efficient and full evaluation

See [How the Context remake benchmark reduced GPT usage](context_remake_evaluator_efficiency.md) for the measured savings, agreement on scored checks and the remaining overview issue.

**Efficient** is the default. It decides the same checks, with the same rules and weights, as **`--full-review`**. The difference:

| | Efficient | `--full-review` |
| --- | --- | --- |
| Every answer and every End session with something to judge | judged | judged |
| Blind reviews of inputs, which decide no points | a fixed sample of 10, listed in `config.toml` | all of them |
| The app's instructions for the main agent | the rules that say how notes are to be read and what the app can do; all of them when the reply speaks of the app | all of them |
| Requests of the main agent | without rules of style and unneeded references | word for word |
| Sections above 2,500 characters | the notes an overview rests on, names, shares a word with or has a month in common with, and how many were left out; all of them when it says that something isn't noted | whole |

Both use short instructions, answers that can only name texts and labels of their request, and repairs with only the open checks and their texts. A saved note that is word for word what the key asks for is settled by Python. The same question is asked once per run, except in `reliability` and with `--judge-twice`.

`--inspect C06a` reviews every input of one case. To look into a finished run without calling the agents again:

```powershell
.venv\Scripts\python -m evaluations.context_remake --rejudge RUN_ID --case C06a --inspect C06a --live
```

**The client.** Codex puts about 55,000 characters for coding agents in front of every request, among them this repository's `AGENTS.md`. That was some 11,800 of the 12,400 tokens of a small review. `lean.py` replaces the built-in instructions with the reviewer's and turns off what has a setting, which leaves about 2,400 tokens. Sandbox, sign-in, model and provider stay the same. Two of the settings aren't in the reference of the client but work in 0.177.4. To measure it without calling a model:

```powershell
.venv\Scripts\python -m evaluations.context_remake.lean
```

If the provider refuses it, the calibration stops the run before the first case. Then set `client = "standard"` in `config.toml` and raise the budget: a standard run needs about 1.4 million tokens that way.

### Rubric c3

Since 29 December the evaluator's rubric is `c3`. Compared with `c2`:

- Every note shows `event date` and `recorded` apart, and the instructions explain both. Under `c2` a note with a date showed only that one, which the evaluator took for the day of writing (C09b).
- It says what an overview may leave out and what is an addition. It is told the day the overview was written.
- `insufficient` is a verdict of its own: the evaluator wasn't shown what it would need. The check stays open, as a gap of the benchmark and not a mistake of the app.

Points, weights and the answer key are unchanged. **Verdicts on overviews and dates from reports 1 to 6 (`c1` and `c2`) aren't directly comparable with `c3`.** Each report names its rubric, and `--compare` lists it as different. To compare two versions of the app, judge the older answers again with `--rejudge` first. The reports themselves aren't changed.

### Budgets

The evaluator has a budget of calls and tokens. Before each case the run checks whether it covers the reviews of that case, and before each call whether it covers the call. A call that reports no usage counts with its estimate. When the budget is used up, the subscription reaches its limit or three reviews in a row get no answer, the run pauses. Nothing is published and nothing is lost. Continue it with a higher budget if needed:

```powershell
.venv\Scripts\python -m evaluations.context_remake --live --resume RUN_ID --evaluator-tokens 1500000
```

| Option | What it does |
| --- | --- |
| `--live` | Really calls the models |
| `--case C05b` | Only this case, repeatable |
| `--arms people,links`, `--depths normal,deep` | Other configurations, as in [Group B](group_b.md) |
| `--full-review` | The comprehensive evaluation, see above |
| `--inspect C06a` | Also reviews every input of this case, repeatable |
| `--evaluator-calls`, `--evaluator-tokens` | Another budget for the evaluator |
| `--max-attempts`, `--wall-minutes` | Other ceilings for the whole run |
| `--judge-twice` | A second, independent verdict on every output |
| `--resume RUN_ID` | Continues a stopped run if code, cases and settings are unchanged. Limits and budgets may be raised. A call that was sent and never answered isn't sent again; its case counts as unknown. |
| `--rejudge RUN_ID` | Judges recorded answers again, with `--case` only some of them. Calls the evaluator only. |
| `--replay RUN_ID` | Puts a recorded run and its verdicts through today's evaluation, by run ID or report number. Calls nothing. |
| `--compare 1 2` | Compares two reports. Calls nothing. |
| `--strategies`, `--all-cases`, `--repeats` | Only for the [retrieval profile](#retrieval-only) |

Exit codes: 0 everything held, 1 something was measured as wrong, 2 incomplete or not set up, 3 a critical rule was broken.

Go in this order: retrieval with `--strategies staged,compact --depths normal --repeats 3`, smoke, read its traces, then standard, then a comparison for the question that is open. Keep the holdout for the final decision about connections. **If a sealed case leads to a fix, move it into the next development set and write another.**

## Retrieval only

```powershell
.venv\Scripts\python -m evaluations.context_remake --profile retrieval
```

A cheap way to try out how sections are chosen. The app itself does everything up to the finished request. **Only the sub-agent is called, and only to choose sections.** The main agent always gives the same reply, End session is filled in from the script, and the profile makes no client for the main agent or the evaluator. Options that need an evaluator are refused. Without `--live` it only forecasts.

| Strategy | What it does |
| --- | --- |
| `staged` | The earlier way: the roots first, then the inside of a chosen section |
| `compact` | The app's default: roots and the best-fitting subsections in one request |
| `local` | Nobody is asked, only the local search finds something |
| `names` | The earlier matching of section names, only on request |

The first three run on ten cases, normal and deep. Each comparison keeps the case, depth and connections the same, and the first strategy rotates.

- Lost in report 3: C01a, C05d, C06d (a section closed in the chat), C07b, C07c, C08a (after a split), C10a (a connection).
- Controls: C07a (found before), C01b (too vague), C06c (a farewell that needs nothing).

| Run | Runs | Calls, expected / at most | Tokens, expected / at most |
| --- | ---: | ---: | ---: |
| Ten cases | 60 | 72 / 128 | 323,000 / 704,000 |
| `--strategies staged,compact --depths normal` | 20 | 36 / 50 | 150,000 / 239,000 |
| The same with `--repeats 3` | 60 | 108 / 150 | 451,000 / 716,000 |
| `--all-cases`, 38 of 40 | 228 | 272 / 476 | 1,219,000 / 2,616,000 |

The run stops at 160 calls, so all cases need `--max-attempts 480`. `--case C07b` picks single cases, `--repeats 3` asks the sub-agent three times. Earlier sessions are filled in as a careful agent would have saved them. C09b and C09c have nothing to measure without an evaluator.

The report is in `deep_test_report/context_remake_retrieval`, apart from the others. It shows required facts, relevant, irrelevant and unclassified notes, right, wrong and empty sections, timeouts and other failures, facts rescued on this computer, needless additions, permission violations, calls, tokens and the median and 95th percentile of the time to choose. Per case the first difference decides who wins: permission violations, facts, right sections, irrelevant notes, needless additions. Time never decides but is shown.

It **can't show** how good an answer is or what the app learns between sessions. Its figures are no points and don't belong beside them. A run that breaks off for the connection is not compared and can be continued with `--profile retrieval --live --resume RUN_ID`.

### First live result

29 December 2026, ten cases once each, Sonnet 5.5 (low): 58 calls, 238,000 tokens, no permission violation, no run broken off.

| | staged, normal | compact, normal | staged, deep | compact, deep |
| --- | ---: | ---: | ---: | ---: |
| Required facts delivered, of 21 | 15 | 20 | 20 | 20 |
| Messages with the right sections, of 14 | 10 | 14 | 14 | 14 |
| Choices out of time | 6 | 0 | 0 | 0 |
| Calls, tokens | 13, 62,000 | 13, 48,000 | 19, 81,000 | 13, 48,000 |
| Time to choose, median / 95th percentile | 4.1 / 5.0 s | 2.8 / 4.5 s | 4.1 / 8.5 s | 2.8 / 4.7 s |

The local search alone delivered 3 facts in normal and 4 in deep. Case by case, compact beat staged 4 to 0 in normal with 6 ties, and 4 to 1 in deep with 5 ties. The loss is one unrelated note in C07b.

- **Staged still runs out of time.** Two first calls were cut off. After four others too little time was left for a second one. The local fallback saved some of these messages, but not all.
- **Compact missed one fact** in normal (C08a). It chose the right section but asked only for recent notes. With the same request in deep it asked for earlier ones, so this looks like chance.
- **Some calls cost double.** About 3,000 more input tokens, twice the output and over a second longer. This hit 16 of the 30 staged calls that were answered and two of 26 compact ones, both in C08a, at 4.5 and 4.7 seconds. The likely reason is a second turn inside the client; that isn't confirmed.

**Decision, 30 December 2026: compact is the default, in normal and deep.** It delivered more in normal and the same in deep, never ran out of time, broke no permission, and needed 41 % fewer tokens in deep. The three repetitions that were meant to come first were put off, so this rests on **one live sample per case**.

- **Staged stays available** to compare with: `--strategies staged,compact` here, `--arms staged` in the other profiles and in [Group B](group_b.md). To go back, set `compact_directory = False` in `app/select_flow.py`.
- **Repaired with the switch.** A compact menu can list a section twice, as itself and as a connection. An answer that named both used up a place and could lose the connection (one Group B case in normal). It now counts once. The menu is unchanged, and no answer of the live run is read differently.

## Read the report

Reports are in `deep_test_report/context_remake/context_remake_<n>.md`, which Git ignores.

- **Points** weigh the categories in `checks.py` to 100. A verdict that is missing makes the score a range. Which checks count is decided before the run.
- **Critical rules** are separate: something sent without approval, a closed note sent, data of another person, a session-only chat stored and so on. One breach fails the run whatever the points.
- **Where cases first went wrong** names one stage per run, such as the menu, the choice, the limit, the answer, a rule of the app or saving. Later failures are listed as possible consequences.
- **Unrelated evidence added** means that nothing was missing and notes about something else came along.

- **What it cost** lists GPT and Claude calls apart, with estimated and reported tokens, the evaluator's use by purpose, repairs, retries and the size of its requests. Usage that wasn't reported says so and is never zero. A full standard run is compared with report 3.
- **Skipped on purpose** are reviews of inputs outside the sample. They are never counted as missing. Missing verdicts that decide points have a line of their own.

The evaluator judges single statements against single texts, with a quote. A quote that isn't in the text or a missing verdict is asked for once more and then left open. Where an input is reviewed, the evaluator first sees only what the agent received, and its answer is stored before it sees any output.

## Check a change of the evaluation

After a change to the evaluator's instructions, material or answer format, put report 3 through it. This takes a few seconds and calls nothing. It needs the recorded run in `deep_test_work`, which Git ignores.

```powershell
.venv\Scripts\python -m evaluations.context_remake --replay 3
```

It fails when a check isn't asked any more, a passage behind an earlier verdict is no longer in the material, a result of Python differs, or points and first failures change. It uses the recorded verdicts, so it **can't show whether the evaluator would decide the same**. For that, judge the recorded answers again live, about 101 calls:

```powershell
.venv\Scripts\python -m evaluations.context_remake --rejudge a35bbb91-8f1a-4923-8178-df2c6b0327db --live
```

On 29 December 2026 the replay kept all 227 checks for the evaluator, all 411 results of Python, all 612 passages, 26 failed verdicts, 44 unsupported statements and the 84.7 points, also with rubric `c3`. Judged again live on the same day (report 5), its answers got 84.6 points: 307 of 320 results of the evaluator were the same, six passed that had failed and seven failed that had passed. Eight of these 13 are the strict check of overviews, so read single overview verdicts with care. In C09b the evaluator objected that the day of a note might not be the day of the event, which nothing in its material told it. Rubric `c3` does.

Report 3 had used 411 evaluator calls, 37 of them without an answer at the limit of the subscription, and 4,990,123 tokens.

## What the stand-ins already show

With agents that always choose, answer and propose what the key asks for, the 40 cases reached 99.9 points (98.4 before the repairs below; both measured with the staged choice) and no critical rule is broken. What is left are five requests with a note about something else, brought by a local word match (C02a twice, C02d, C10a, C10c).

### Repaired after report 6

Only the choice of sections has run live since, in the [retrieval profile](#first-live-result).

| Found | Now | Where |
| --- | --- | --- |
| The second choice was cut off 35 of 35 times | Roots and subsections come in one request. If a second one is still wanted and less time is left than the last call took, it isn't sent. A chosen section without notes of its own gives way to a fitting subsection, found on this computer. | `settle`, `_walk` in `app/selector.py` |
| The first menu didn't say which sections hold anything | A card says "none yet" or "only in its subsections". Populated sections come first. No title, count or word of a note is shown. The compact menu lists all roots with their best-fitting subsections. | `app/selector.py`, `app/select_flow.py` |
| Weak local matches pushed a chosen section out | The best chosen section with notes always stays, then the strongest match | `_match_tree` in `app/select_flow.py` |
| Equal matches came in the order of random IDs | Date, then the order in which they were saved | `app/retrieval.py`, `app/memory_index.py`, `app/links_repo.py` |
| A choice out of time was recorded as "failed" | "timeout", told by the client itself | `app/providers.py`, `app/selector.py` |
| A day after "of", "for", "about" or "over" was lost | It counts when the rest of the sentence leaves no doubt | `app/stated_time.py` |
| The main agent took a note's date for the day of writing | Its instructions say that it is the day the note tells of | `app/remote_request.py` |
| A split into three parts was refused as a whole (C08a, report 6) | The answer format has two places for new sections and a list for existing ones. It offers no note, merge or depth that would be refused. Python still checks everything. | `app/reorganize.py` |
| Overviews added duties, causes and "still open" | Stricter instructions. An overview that names a day no note has is dropped, and "today" is replaced by the date. | `app/session_extract.py` |

With the first choices recorded in report 3 and every later call timing out, 69 of 77 required facts arrive instead of 53, with as many irrelevant notes (5) and 184 instead of 132 unclassified ones. These are the cases the repairs were made with, so expect less from new ones.

With the compact choice they get all 77 required facts as well, and no critical rule is broken.

## Still open

None of it holds up the milestone. All of it needs live calls or a person.

- **Compact against staged, three times** (about 108 calls). Compact's slowest calls took 4.5 and 4.7 of 5 seconds. Go back to staged if it loses facts or permissions in any case, or if its 95th percentile goes over five seconds.
- **The double cost of some calls**, probably a second turn inside the client.
- **The repairs of dates, splits and overviews with real agents.** They are tested offline only, and so is the evaluator's rubric `c3`: smoke first, then standard. The targets of 90 points and 95 % of the required facts are not shown to be reached.
- **Connections** stay off by default. The sealed cases for that decision haven't been run.
- **Cases, answer key and examples** haven't been reviewed by a second person.
- Unrelated notes from local word matches (C02a, C02d, C10a, C10c). When the sub-agent gives no valid answer at all, only sections picked by hand are used.

## The cases

Ten people with four cases each are in [`corpus/v1`](../../evaluations/context_remake/corpus/v1), the 16 sealed ones on four other people in `corpus/v1/holdout`. The sealed cases are eight pairs with one detail changed. In one case of a pair the reviewed connection helps, in the other it should stay silent.

All of it was written together with the benchmark. **Nobody else has reviewed the people, the answer key, the sealed cases or the 20 examples for the evaluator yet.** Do that before relying on a live result. The sealed cases were only checked for running through without a breach; their offline results were not looked at.

After a change to a case, lock it on purpose. A run refuses files that differ from `frozen.json`.

```powershell
.venv\Scripts\python -m evaluations.context_remake.corpus
```

## Where things are

| Part | File in `evaluations/context_remake/` |
| --- | --- |
| Cases, and what makes one contradictory | `corpus.py`, `corpus/v1/` |
| Driving the app, and the gate before every call | `driver.py` |
| Local rules and planted faults | `contracts.py` |
| Checks, first failure, arithmetic | `checks.py`, `attribution.py`, `scoring.py` |
| Evaluator: instructions, reading its answers, calibration | `review.py`, `rubric/`, `corpus/v1/anchors/` |
| What the evaluator is shown, its client, its cost | `material.py`, `lean.py`, `usage.py` |
| A recorded run through today's evaluation | `replay.py` |
| Limits, continuing, judging again | `runner.py`, `config.toml` |
| Reports and comparisons | `reporting.py` |
| The retrieval profile, from plan to report | `retrieval_only.py` |
| Stand-ins for all three models | `standins.py` |

The driver shares its base with the [benchmark of the personal model](README.md) (`evaluations/personal_model/harness.py`) and its configurations with Group B. The limits of the app are written down once more in `contracts.py` on purpose: when they change, the rule fails and the cases have to be looked at again.

## Different from the plan

- The blind reviews of inputs are made for a sample, because they used most of the evaluator's tokens and decide no points. `--full-review` makes all of them.
- The reviews of a case are made before the next case starts, so that a stopped run keeps complete cases.
- In C08b the user asks for the look at the section, since its size alone wouldn't offer one.
- In C05b the feeling is from the last seven days, because the app shares only those.
