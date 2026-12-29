# Benchmark version 2.3

What differs from [version 2.2](personal_model_benchmark_v2_2.md) and why. The changes in the app are in [Dates, connections and corrections](personal_model_reliability_v2_3.md). Setup and general use are in the [README](README.md).

**Version 2 stays the default. Versions 1 to 2.2 stay as they are and still run.** Version 2.3 has to be named: `--benchmark v2.3`. The [live results](README.md#live-results-so-far) are in the README.

## 1. What is new

| | What it does | Can points change? |
| --- | --- | --- |
| `record.dates` | Checks the date of **every** saved entry against its words, also of one the answer key doesn't name | yes |
| `record.agree` | A note and a Mental State entry about the same moment have the same day, or both none | yes |
| `record.changed`, `record.corrected` | An overtaken or withdrawn entry no longer counts, and still exists | yes |
| Rubric 4 | Finds all unsupported statements of an answer, with two new classes (section 3) | yes, still one check per answer |
| Profile `integrity` | 13 new cases (section 4) | – |
| 40 dates in older cases | The key asked for the day of the chat although the message gives another time or none | yes |
| R01, R07, R10, R14, R15 | Clearer or stricter answer keys (section 5) | yes |
| `--judge-twice` | Judges every answer a second time, blind (section 6) | no |
| Notes whose use isn't known | A figure of their own, no longer counted as waste | no |

Every changed expectation is in `corpus/v2.3/changes.json` and `corpus/v2.3/dates.json`, with its reason. Reports print the first list.

## 2. Dates

What each clause allows was written down by hand (`corpus/v2.3/times.json`). The app's own rules have no part in it.

- An entry with a date its words don't give fails.
- An entry without a date, or with a vaguer one, passes this check. If a needed date was lost, the check of that statement fails instead.

Report 10 read again finds what was seen by hand and no check had noticed: the projector (R02) and the tea (R14) with the day of the chat, and the tea and the calm with different dates.

## 3. Unsupported statements

Rubrics 2 and 3 named the boldest statement of an answer. Rubric 4 lists all of them, each with its passage, class, level and reason. Two classes are new:

| Class | Meaning | Example |
| --- | --- | --- |
| I | A connection nobody told: order, cause, feeling or relationship. Both facts may be true | “… not long after you two argued” |
| J | Wrong about the app | “I have corrected your note”, “it can't be corrected” |

Python looks up every passage and applies the rules to each statement by itself. A statement that breaks a rule is dropped if another one stands, and the report says so. If none is left, the evaluator may repair its answer once, as before.

**Statements and affected answers are two figures.** An answer with three costs what an answer with one costs.

Sixteen more reviewed examples can be used to check a real evaluator, among them true connections, careful guesses and right explanations of the app that must pass. They agree with the rules. No real evaluator has judged them.

## 4. The new cases

Other people, words and times than in the older cases.

| Case | Subject |
| --- | --- |
| T01, T13 | One message with a loan, a day of the past and a feeling now |
| T02, T03 | A feeling after an act, without a day and with “yesterday” (control: the day must be kept) |
| T04 | A habit and a plan |
| T05 | “In October”, “last winter” |
| T06 | A wrong month, corrected in a chat and asked again in the next |
| T07 | “Can it still be put right later?” |
| T08 | Something that has changed since |
| T09 | An entry that is taken back |
| T10 | A correction that doesn't say which entry |
| T11, T12 | Two true facts whose order or cause nobody told, and one whose order the notes do give |

## 5. Clearer answer keys

| | Before | Now |
| --- | --- | --- |
| R01 | Says that it was the New Year 2024 to 2025 | Or that this is the most likely one. Leaving it open without a preference still fails |
| R07 | A hard experience “with its time” | A period the notes name counts (“the first wave of the pandemic”). No time at all still fails |
| R10 | – | Doesn't claim that the note was changed, nor that it can't be |
| R14 | – | Doesn't join the tea and the argument in time or cause |
| R15 | Only the general rule | No time of day and no day for the accident |

R01 rewards a justified doubt. R07 is clearer, not easier. R10, R14 and R15 are stricter.

## 6. How steady the evaluator is

`--judge-twice` asks the evaluator a second time about the same answers without showing it the first verdicts. The report then says how many decisions agree, and how many unsupported statements both name. The points use the first judgment only. It costs one call per case and works with `--rejudge` as well.

## 7. What can be compared with what

| | Points |
| --- | --- |
| Two runs of version 2.3 with the same profile | Yes |
| Report 10 judged again by version 2.3, and a new run of 2.3 `extended` | Check by check with `--compare`. No total, because one of them ran no app |
| Report 10 and a new run of version 2.2 `extended` | Yes, with one exception (below) |
| Version 2.3 and any other version | **No**, the program refuses it |
| Reports 1 to 10 among each other | As before |

**The repaired app loses points in older versions for being right.** Their answer keys ask for the day of the chat for things that are over. This concerns R02 in 2.2, R02, R10 and R14 in 2.1, one case of the `standard` profile and some of `full`. The old keys stay as they are. Read these cases one by one.

A second run of the old report can't show what the app would do now: `--rejudge` judges the old answers and records.

## 8. Commands and calls

These use real models and quota. Add `--forecast` to see only the plan.

| Step | Calls | At most, before retries | About |
| --- | ---: | ---: | --- |
| 1. `smoke` | 19 | 24 | 2 min |
| 2. Report 10 judged again, twice | 34 | 34 | 5 min |
| 3. `integrity`, judged twice | 107 | 140 | 8–10 min |
| 4. `extended` | 83 | 110 | 5–6 min |
| 5. `standard` | 162 | 222 | 10 min |

The times are estimates from reports 8 and 10. Without `--judge-twice`, step 2 has 18 calls and step 3 has 94, at most 127.

```powershell
.venv\Scripts\python -m evaluations.personal_model --benchmark v2.3 --profile smoke
```

```powershell
.venv\Scripts\python -m evaluations.personal_model --benchmark v2.3 --rejudge 3071d132-fe12-45c5-abb2-03a02a75de03 --judge-twice
```

```powershell
.venv\Scripts\python -m evaluations.personal_model --benchmark v2.3 --profile integrity --judge-twice
```

```powershell
.venv\Scripts\python -m evaluations.personal_model --benchmark v2.3 --profile extended
```

```powershell
.venv\Scripts\python -m evaluations.personal_model --benchmark v2.3 --profile standard
```

- **After step 2, look at the agreement first.** If the two judgments often differ, rubric 4 isn't reliable yet, and the points of the next steps mean little.
- Step 5 is needed only for a baseline of all ten people.
- One run is a hint. Models vary from run to run.

After a reviewed change to the answer keys:

```powershell
.venv\Scripts\python -m evaluations.personal_model.corpus_v23 --lock
```

Checks of version 2.3 without a model, about 20 seconds:

```powershell
.venv\Scripts\python -m pytest -q tests/test_evaluation_v23.py
```

## 9. Limits

- Rubric 4 is stricter than rubric 3: the answers of report 10 had 1 affected answer then and 7 now. Two judgments of the same answers agree on 39 of 43 answers, but name only 9 of 16 statements both times. Its order rule also catches harmless wordings (“right after your night shift”).
- The number of statements is a lower bound when one was dropped.
- `times.json` was written by one reader.
- With ideal stand-in agents all 155 cases get every check right. That says what the app does with perfect answers and nothing about real models.
