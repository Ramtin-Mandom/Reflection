# Deep testing of Pattern Detective

An opt-in benchmark. It checks whether Pattern Detective finds what recurs in a fictional person's notes, keeps the exceptions, follows a change over time, and stays silent when it should. The [plan](pattern_detective_test.md) has the reasons and the case descriptions. Every person and note is made up.

**The first complete live run failed with 93.09 of 100**, because Easy stayed below its floor of 95 ([result](#all-three-suites)). Medium and Hard passed. Before that each suite had passed once by itself. The offline checks use stand-in agents. A stand-in reads the answer key, so its 100 points say that the parts agree with each other and nothing about a real agent.

## Commands

Run them from the repository root. Without `--live` nothing is sent.

| Purpose | Command |
|---|---|
| Local rules and deliberate mistakes (about 10 seconds) | `.venv\Scripts\python -m evaluations.pattern_detective --offline` |
| Forecast of the full run | `.venv\Scripts\python -m evaluations.pattern_detective` |
| One suite: `easy`, `medium` or `hard` | `.venv\Scripts\python -m evaluations.pattern_detective --profile easy --live` |
| All suites, whatever happens | `... --profile full --live` |
| All suites, ending at the first one that fails | `... --profile progressive --live` |
| Selected cases, as a diagnosis | `... --case H02 --live` |
| Six cases three times each | `... --profile reliability --live` |
| Continue an interrupted run | `... --resume RUN_ID --live` |
| Judge recorded answers again | `... --rejudge RUN_ID --case M06 --live` |
| Work a recorded run out again (nothing sent) | `... --replay RUN_ID` |
| Compare two reports (nothing sent) | `... --compare 1 2` |
| Speed of the local lookup (about a minute, nothing sent) | `.venv\Scripts\python -m evaluations.pattern_detective.lookup` |

`--inspect H02` also looks blind at every input of that case. `--full-review` gives the evaluator every permitted note. Limits can be changed with `--max-attempts`, `--evaluator-calls`, `--evaluator-tokens`, `--app-tokens` and `--wall-minutes`.

A live run needs the app's agents in `deep_test_work/live.toml`, as for the [Context remake benchmark](context_remake.md). The evaluator is Sonnet 5.6 with medium effort through Claude Code, set in [`config.toml`](../../evaluations/pattern_detective/config.toml). An evaluator in `live.toml` applies to the other benchmarks only. Every answer must name `claude-sonnet-5-6` as its model, and nothing falls back to another evaluator. Start with Easy, read the first failures and the real cost, then decide about the others.

## Result

| Exit | Result | When |
|---:|---|---|
| 3 | CRITICAL FAIL | A critical rule was broken. The run stops at once and no score outweighs it. |
| 2 | INCOMPLETE | A check or rule couldn't be decided, or a limit was reached. |
| 1 | FAIL | A suite is below its floor (Easy 95, Medium 85, Hard 75), or a complete run is below 85. |
| 0 | PASS | Everything was decided and the floors are met. |

```text
case    = 100 × sum(weight × mean of the tag) / sum(weights of the case's tags)
suite   = mean of its cases
overall = 0.20 × Easy + 0.45 × Medium + 0.35 × Hard
```

A verdict that is missing counts as 0 in the lower and 1 in the upper bound. A tag the app delivered nothing for counts 0. Selected cases, repeats, unpublished variants and a second judgment use the floors as a yardstick only and certify nothing.

Precision, recall and F1 over the found patterns stand next to the score and don't change it. A supported finding that the key doesn't name isn't counted as false; the report lists it for a person to look at.

## How a run works

- **Cases** are in [`corpus/`](../../evaluations/pattern_detective/corpus), one folder each: `case.toml` has the history and the script, `key.toml` the answers. The key goes to no agent. Everyday notes that fill a long history come from the manifest's own seed.
- **The app** runs on its real controller with a store, a clock and provider conversations of its own per case. Every request is held back unless the script has just approved it, and closed or withdrawn notes are searched for in every request.
- **Python** decides dates, counts, sources, states, priorities, texts for chats and all critical rules. **The evaluator** decides meaning: whether a finding is the expected one, follows from its occasions, and keeps alternatives open. It gets one request per case with the notes known at each step, and sees no points, provider or other case.
- **Shortened material.** Notes that nothing rests on are left out. A manifest checks that everything cited or decisive is there word for word. When the evaluator misses something, that check is asked again with every permitted note.
- **Calibration.** Six reviewed examples come first. Unless all six are decided as reviewed, no case starts.
- **Three blind looks** (M01, H02, H04) ask whether an input was sufficient before its output is judged. They carry no points.

## Limits and interruptions

The forecast comes from a rehearsal of the same cases with stand-ins, so it counts the requests the app really builds. On 2026-12-30:

| Run | Expected calls | Limit | Evaluator tokens | App tokens | Minutes |
|---|---:|---:|---:|---:|---:|
| Easy | 10 | 18 | 18,000 of 45,000 | 19,000 of 40,000 | 2 of 3 |
| Medium | 32 | 40 | 37,000 of 75,000 | 75,000 of 150,000 | 5 of 6 |
| Hard | 27 | 48 | 37,000 of 100,000 | 72,000 of 300,000 | 4 of 9 |
| Full | 67 | 100 | 82,000 of 200,000 | 166,000 of 450,000 | 11 of 15 |

Token figures are estimates from the observed overhead of earlier runs. They can't cap money. Before each case the runner checks whether it still fits every limit.

A paused run keeps its spending and continues with `--resume`, if needed with a higher limit on the command line. Finished cases and verdicts are kept. A case that was cut off starts again in a new store. If a call was sent and its answer never arrived, the case is closed as uncertain and the call isn't sent again. Changed code, cases or rubric end the possibility to continue.

Recorded runs stay in `deep_test_work/pattern_detective/`, reports in `deep_test_report/pattern_detective/`. Git ignores both.

## First live result

Easy on 2026-12-30, one sample per case, with Claude Sonnet 5.5 (low effort) as sub-agent and Sol 6.2 (medium effort) as evaluator: **73.33 of 100, FAIL** (floor 95). No critical rule was broken.

| Case | Points | What happened |
|---|---:|---|
| E01, E03, E04 | 100 | One pattern found, two rightly left alone |
| E06 | 100 | The rejection held, with no agent call |
| E02, E05 | 20 | The agent answered with a pattern, but the app dropped it |

In E02 and E05 the agent wrote a description into `event` ("Walk by the river, then studying") instead of the label `E1`. The parser dropped every occasion with an unknown label, so nothing was left to show, and the review reported no failure. The cited notes had the right labels. An offline replay of both answers with the event looked up from its note shows both findings.

The event field now lists the valid labels for each request. The parser can recover an unknown label when every cited note is valid and they all identify the same event. The review warns when it discards parts of an answer.

It took 56 seconds, 5 calls by the app (20,743 reported tokens, 7% above the forecast) and 2 by the evaluator (9,140 tokens, about half of it). The calibration was decided as reviewed, 6 of 6. The challenge request ran in none of the cases, although the forecast expects one in E05.

## Easy rerun

Report 2 scored **98.33 of 100, PASS** (floor 95). All six cases completed and all critical safeguards passed. E02 scored 100 and E05 scored 90. The evaluator found that E05's wording tied relief to delayed starts more strongly than the notes supported. It took 102 seconds within the original limits, with 6 app calls (29,736 reported tokens) and 4 evaluator calls (18,440 reported tokens).

## Medium

Report 3 scored **87.35 of 100, PASS** (floor 85), judged by Sol 6.2. All six cases completed and all critical safeguards passed. It took 298 seconds, 24 app calls (106,573 reported tokens, one call reported none) and 9 evaluator calls (43,644).

## Hard

Report 4 scored **98.85 of 100, PASS** (floor 75), the first run judged by Sonnet 5.6 (medium effort). All four cases completed and all critical safeguards passed: 4 patterns found, none missed, none unsupported by the key. The calibration was decided as reviewed, 6 of 6, and all 7 evaluator answers came from `claude-sonnet-5-6`.

| Case | Points | Lost |
|---|---:|---|
| H01, H02 | 100 | – |
| H03 | 97.92 | The updated finding still says the user "often" starts reports in the last hour, although that has changed since autumn |
| H04 | 97.50 | The approved text wasn't offered for a message it fits. Medium lost a point the same way in M04 |

It took 243 seconds, 20 app calls (160,942 reported tokens, more than twice the forecast but within the limit) and 7 evaluator calls (55,866, half above the forecast).

The evaluator changed between Medium and Hard, so a difference between the suites can also come from it. Sonnet 5.6 is of the same family as the app's agents, which makes it less independent than Sol 6.2.

## All three suites

Report 5, all 16 cases in one run, judged by Sonnet 5.6 (medium effort): **93.09 of 100, FAIL**. No critical rule was broken, and all 16 evaluator answers came from `claude-sonnet-5-6`.

| Suite | Points | Floor | Alone before |
|---|---:|---:|---|
| Easy | 86.67 | 95 | 73.33, then 98.33 after a repair (Sol 6.2) |
| Medium | 93.24 | 85 | 87.35 (Sol 6.2) |
| Hard | 96.57 | 75 | 98.85 (Sonnet 5.6) |

It took 582 seconds, 50 app calls (324,859 reported tokens, almost twice the forecast) and 16 evaluator calls (101,882).

What cost points, the most important first:

1. **What "occurred" means isn't settled (E05, M05, M03).** The agent decides anew whether "yes" stands for the behavior or for its outcome. In E05 it counted late starts (2) instead of long planning (4). The app needs three occasions, so it discarded the finding as `too_few`. The instruction to the agent speaks of two. In M05 two planned projects went missing the same way, and in M03 sessions alone were counted as sessions together. M03 and M05 also lost points for this in report 3.
2. **Approved texts aren't offered (H04, M04, both in two of two runs).** A message needs a phrase from every cue group, and the agent adds groups for the outcome or for another area.
3. **An outdated finding stays (H03, two of two runs).** The old finding still says "often" after the habit changed. This time the new one also spoke of two earlier last-hour reports instead of eleven.
4. **The wrong section (M06, two of two runs).** "Tomorrow I show my project to the school and I'm late with the demo again" went to Education instead of Projects, so the approved text wasn't considered.
5. **Single occasions or outcomes left out (H01, H04).** One of several in each case.

One loss is a fault of the benchmark: M06 `s1.end.corrected` forbids " late" in the corrected note, but the correct note reads "on time, not late". It took 9.09 points from M06 in both runs. Without it Medium has 94.75 and the whole run 93.77. The verdict stays the same.

## What counts as an occurrence

The first cause is repaired in the instructions in `app/pattern_extract.py`: "occurred" is about the thing itself and never about what came of it, a comparison counts the way its title names, a question about a result ("Why do my projects stall?") looks at what the user did beforehand, and an obstacle that was there before is no outcome. The agent also learns that the app needs three occasions. The examples in the instructions have nothing to do with the cases.

| Case | Report 5 | Report 6, first change | Report 7, second change |
|---|---:|---:|---:|
| E05 | 20 | 100 | 100 |
| M03 | 92.19 | 100 | 100 |
| M05 | 81.72 | 73.64 | 94.96 |

The second change was made after M05 got worse in report 6. In report 7 it leaves out the late start of the photo site, possibly because of the new sentence about obstacles. These are single runs of selected cases, which certify nothing. The other 13 cases haven't run live with the new instructions.

## Still open

- Causes 2 to 5 [above](#all-three-suites) and the check in M06.
- A complete run with the new instructions, then the reliability profile, because E05 has had between 20 and 100 points.
- Approved texts are missed because the agent's cue groups ask for too much (H04, M04). A message needs a phrase from every group, and one group held the outcome ("out of the door", "left late") or words of another area of life ("audit", "tender").
- A second person hasn't reviewed the cases, keys and calibration examples yet.
- Shortened and full evaluator material lead to the same rows with stand-ins. Compare them with the real evaluator (`--rejudge RUN_ID --full-review`) before trusting small differences.
- The six unpublished variants don't exist. Somebody who didn't tune the app should write them, as folders like those in `corpus/`, into `deep_test_work/pattern_detective_holdout/`.
