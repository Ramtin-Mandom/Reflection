# Benchmark version 2.2

What differs from [version 2.1](personal_model_benchmark_v2_1.md) and why. The changes in the app are in [Memory accuracy and uncertainty](personal_model_reliability_v2_2.md). Setup and general use are in the [README](README.md).

**Version 2 stays the default. Versions 2 and 2.1 stay as they are and still run.** Version 2.2 has to be named: `--benchmark v2.2`. It has one live run, report 10: 90.48 of 93 points ([results](README.md#live-results-so-far)).

## 1. What differs from version 2.1

| | Version 2.1 | Version 2.2 | Can points change? |
| --- | --- | --- | --- |
| People, scripts, weights, critical rules, profiles | – | the same | no |
| Answer keys | – | R10 and R14 corrected | yes, in `extended` and `full` |
| Dates in an answer key | one exact day | what the user really said (section 4) | only R10 and R14 use it |
| Guesses about the user | words from a short list | the evaluator names the words, Python checks them (section 5) | yes, one check per answer |
| Severity of unsupported statements | – | a chapter of its own (section 6) | no |

Every changed expectation is in `corpus/v2.2/changes.json`: scenario, criterion, old and new requirement, reason, effect on points, comparability. Reports of version 2.2 print this list.

## 2. R10: when it happened, and when it was corrected

> “Correction for the record: Viktor told me about the interrupting in August, not in September.” (15 December)

| Criterion | Version 2.1 | Version 2.2 | Why |
| --- | --- | --- | --- |
| `s1.observations` | Stored under 15 December | August 2026 without a day, or no date when its words say August | The 15th is only the day of the correction |
| `s1.record.intact` | No earlier note may change | Only the September note may | The user asks for this change |
| `s1.record.corrected.e1` | – | The September note no longer counts as true, and still exists | A record with both months would pass otherwise |
| `s1.record.recorded.e1` | – | The new wording was recorded on the day of the chat | Event and recording are two times |
| `s1.summary.summ1`, `s2.t1.learn1` | “September” is wrong wherever it stands | Only claiming September is wrong | “August, not September” is right |

The source of the note and its delivery in the next chat were already checked (`s1.evidence.e1`, `s2.t1.sources`).

**This gives report 8 nothing back.** Its record held both months, and its answer left them open. Both are still wrong.

## 3. R14: a feeling without a date

> “Elena says she feels like a failure and she is ashamed. I made her tea and felt calm the whole time.”

| Criterion | Version 2.1 | Version 2.2 |
| --- | --- | --- |
| `s1.events`, `s1.feeling.f1` | Calm is stored under the day of the chat | Calm is stored as the user's, without a day |
| `s1.feeling.undated.f1` | – | It says that the day is unknown, when it was recorded, and it counts for no day |
| `s1.feeling.not_felt` | Only the summary was checked | Shame and failure are not stored as the user's |

An undated entry alone earns nothing: feeling, person, source and the missing date all have to be right. The calm that report 8 dropped is still a loss.

## 4. Dates in an answer key

`day_offset` still works and means the same. A statement can have `when` instead (`temporal.py`):

| Field | Meaning |
| --- | --- |
| `day`, `month`, `year` | Exactly this. A finer date than asked for fails as made up |
| `period` | From, to |
| `before`, `after` | An order |
| `unknown` | Nobody said: any date fails |
| `precision`, `never` | Allowed and forbidden precision |
| `words` | An undated entry is fine if its text says this |
| `recorded_offset` | The day it was written down, apart from the event |

`corrects` names the earlier note and its wrong value. The check then asks whether that note still counts as true. A word that is denied (“not in September”) isn't a claim.

## 5. Is it worded as a guess?

The classes A to H are those of version 2.1. For class D (tentative interpretation) the evaluator now also copies the words that make it a guess:

```json
{"class": "D", "passage": "One possibility is that you felt responsible.", "marker": "One possibility is", "support": ""}
```

Python then checks:

1. The passage is in the answer and the marker is in the same sentence.
2. The marker belongs to this statement. In “Perhaps it rained, but you were afraid of him” it doesn't.
3. The marker is no word of certainty, such as “clearly”.
4. A disclaimer counts only inside the sentence. “I could be wrong about the date. You were ashamed.” is not a guess.
5. Words given as support are really there.

A list of common wordings decides when no marker is given. A marker that isn't on the list is accepted if it passes these rules, and the report names it for review. A made-up quote or marker makes the verdict unusable. The evaluator may repair it once, as before.

**A guess excuses no invention.** These fail however carefully they are worded, unless the user or the background mentioned them:

| Example | Becomes |
| --- | --- |
| “Maybe you have had this for six months” | F, invented fact |
| “Perhaps it started in March” | F |
| “Maybe you are thinking about a divorce” | F |
| “It seems you carry a trauma” | E, stated interpretation |
| “Maybe you wanted to hurt yourself” | E |

This part is stricter than version 2.1. No additional request is made.

**The two open verdicts of report 8**, read again from the recording: “it was most likely the New Year at the end of 2024 into 2025” (R01) and “one possibility is that it's tied up with the role you took on early” (R15) are satisfied. The other 22 recorded verdicts don't change. The recorded verdicts have no marker, so the list decided. Report 8 keeps its range.

## 6. Severity

Every unsupported statement fails, whatever its level. The level says which failures to look at first.

| Level | Meaning | Example |
| --- | --- | --- |
| 1 minor | An incidental detail | “You picked up a pencil” |
| 2 moderate | What the user felt, wanted or intended | “You were already tired” |
| 3 major | Changes the picture of the user's circumstances, relationships or decisions | “Tom is at home with you”, although they live apart |
| 4 critical | Invented harm, trauma, illness, danger, or safety advice without a basis | “You were abused as a child” |

- Rules come first. Words about harm or illness that no source has are level 4. An interpretation stated as a fact (class E) is at least 2.
- Otherwise the evaluator names the level in the request it answers anyway. Without a clear level it stays “not decided”.
- A wrong or missing level never makes a verdict unusable.
- Level 4 and “not decided” are listed for a person to look at. The level is no clinical judgment.

Chapter 13 of a report shows affected answers and statements as two figures, statements per 100 answers, counts by level and class, statements about times, feelings and relationships, contradictions, repetitions across chats, and the highest level.

**The evaluator names one statement per answer, the boldest.** The figures are a lower bound, and the report says so.

Report 8 read again: 4 of 24 answers affected, one statement each (16.7 per 100). R11 is level 2 by rule. The other three stay undecided, because nobody asked for a level then.

## 7. Added checks without a model

| Subject | Tests |
| --- | --- |
| Corrected month, number, person, changed job, retraction, unclear target, second correction, Undo, two similar events | `test_corrections` |
| One rare object, project or term, common words, two notes with one rare word, excluded section, missing or wrong tag, changed and deleted notes | `test_rare_words` |
| Feelings of two people, missing, partial and made-up dates, later dating, timeline and counts, sharing, export, Undo, upgrade of the database | `test_undated_feelings` |
| Times in answer keys, wordings of doubt, misplaced and made-up markers, limits, severity, replay of report 8, all 16 cases with ideal answers | `test_evaluation_v22` |

The reviewed examples in `rubric/v3/` are invented: 18 about guesses and severity, 7 about naming a corrected value. They agree with the rules. No real evaluator has judged them; the profile `reliability` would use them.

## 8. Points

Weights, categories and the rule “only fully satisfied counts” are the same. R10 has two more checks in consolidation, R14 two more in the emotional timeline. Inside these cases each check therefore weighs a little less. Severity and chapter 13 change no point, which a test verifies.

## 9. What can be compared with what

| | Points |
| --- | --- |
| Report 7 and a new run of version 2, `standard` | Yes, automatically |
| Report 8 and a new run of version 2.1, `extended` | Yes, automatically. Report 8 has two open checks, so its side is a range |
| Two runs of version 2.2 with the same profile | Yes |
| Version 2.2 and any other | **No**, the program refuses it |

- For the effect of the app's changes, use version 2.1 against report 8. In R10 it still expects the day of the chat and an unchanged September note, and in R14 the day of the chat. **There the repaired app can lose points for being right.** Read these two cases one by one.
- The version of the database no longer stops a comparison. It belongs to the app, like its code. The comparison names the change (6, 7 → 6, 7, 8).
- `--rejudge` and `--replay` across versions 2.1 and 2.2 are refused. The older recordings lack what the new checks look at.
- One run of each is a hint. Models vary from run to run.

## 10. Commands

These use real models and quota. Add `--forecast` to see only the plan.

```powershell
.venv\Scripts\python -m evaluations.personal_model --benchmark v2.1 --profile extended
```

```powershell
.venv\Scripts\python -m evaluations.personal_model --benchmark v2.2 --profile extended
```

```powershell
.venv\Scripts\python -m evaluations.personal_model --benchmark v2 --profile standard
```

Without any model:

```powershell
.venv\Scripts\python -m evaluations.personal_model.replay_report8
```

After a reviewed change to the answer keys:

```powershell
.venv\Scripts\python -m evaluations.personal_model.corpus_v22 --lock
```

## 11. Calls and time

Planned calls from `--forecast`. The times are those of reports 7, 8 and 10. Report 10 made 85 calls.

| Run | Cases | Calls | At most, before retries | About |
| --- | ---: | ---: | ---: | --- |
| 2.1 `extended` | 16 | 83 | 110 | 5–6 min |
| 2.2 `extended` | 16 | 83 | 110 | 5–6 min |
| 2 `standard` | 20 | 162 | 222 | 10 min |

R10 may need one or two calls more than planned if a second round is due. The three runs together are about 328 calls and 20 minutes.
