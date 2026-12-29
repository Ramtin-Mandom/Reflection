# Personal model: reliability and memory integrity (version 2.1)

What was changed in the app after [report 6](README.md#live-results-so-far), why, and what is known so far. How it is measured is in [Benchmark version 2.1](personal_model_benchmark_v2_1.md). How sections are found is still described in [Retrieval, continuity and events](personal_model_retrieval_v2.md).

**Sections 1 to 13 were checked offline.** No model was asked. The live run that followed is in [section 14](#14-the-live-run-afterwards). Four kinds of evidence are kept apart:

| Kind | What it can show |
| --- | --- |
| Tests | What a rule does with a given input |
| Replay | What the present app does with the answers recorded in report 6 |
| Rebuilt inputs | Recorded answers that were changed by hand, or invented ones, to try cases report 6 doesn't have |
| Live run | Whether real answers get better. One run, report 7 |

## 1. What report 6 showed

One standard run: 88.30 of 100 points, no critical rule broken. The recording was read again, answer by answer:

- The sub-agent returned 20 observations. 14 were saved. **The app dropped the other six**, two each in B02, B03 and B04. Those three sessions kept nothing. The points lost with them are 7.22 of 11.70.
- All seven reports of feelings were saved.
- 478 notes were sent with 50 messages (13,997 tokens). The answer key needs 30 of them, 16 are useful, 48 are allowed background, 10 don't belong and 374 are older notes about which the key says nothing. 425 of the 478 were sent because a short section went out whole.

## 2. Why the entries were lost

| Defect | Cause |
| --- | --- |
| Six observations dropped | The request offered the sections as `{"C1": "Relationship"}`. The sub-agent wrote `"Relationship"` where the label was expected. `parse_observations` compared with the labels only and dropped the whole observation, without counting it |
| Nobody noticed | The job counted as successful, and the summary page showed the same as when there was nothing to save |
| The report blamed the sub-agent | The benchmark saw no entry and called it `extraction_missing` |

The instruction asked for labels, but the answer format allowed any text.

## 3. Following a reference

[`app/references.py`](../../app/references.py) follows every reference in a model's answer. It looks only in the list that was frozen with the request, never in the database.

1. The exact label (`C1`).
2. The label with other capitals or spaces (` c1`).
3. For sections only: the exact name, if exactly one offered section has it.
4. For sections only: the name without differences in capitals, spaces or Unicode form, if exactly one has it.

Anything else is refused with a reason: unknown, ambiguous, not offered to this request, or none given. There is no search for similar names, no “nearest” section and no fallback to the only one. If a label of one section is the name of another, it is ambiguous. New requests avoid labels that a section is called.

If an observation names one known and one unknown section, it is saved in the known one and the user is told.

## 4. Answer formats that name the labels

`references.allowed` builds the answer format of each request from the labels in that request: `"sections": {"enum": ["C1", "C2"]}`. The same is done for messages, goals, milestones, new and earlier entries, and tags. Above 100 labels, or with none, the field stays free text.

The format is a help, not the protection. A client may not enforce it, so the answer is checked again in any case. The instruction now says to copy the label and never the name.

The format of the main reply stays fixed, because a resumed conversation keeps its format.

## 5. What became of each part of an answer

[`app/validation.py`](../../app/validation.py) counts for every job what came, what was kept, corrected or left out, and why. Reasons are fixed codes such as `unknown_section_reference`, `quote_not_found` or `duplicate_observation`. The result is stored with the commit as codes and numbers, without any wording, names or prompts.

- **Lost and left out are different.** Someone else's words, a repeat, something sensitive or something the user had refused is left out on purpose. Everything else is a loss.
- **If every observation is lost**, the job counts as failed. The page offers **Try again** and the ending without it, as with an unanswered call. An answer that is empty and valid is a success.
- **The review and the summary page say it in a sentence**, for example “2 observations could not be linked to a section and were not saved.”
- **Commit, repeat and Undo** work as before. A section deleted in the meantime is counted instead of silently missing.

## 6. Which references are followed how

| Reference | In | Rule | Why |
| --- | --- | --- | --- |
| Section of an observation | End session | Label, or one clear name | The user reviews the result, and an entry in a named section can't end up elsewhere |
| Section tags | Every message | Label, or one clear name. One unknown tag makes the whole answer unusable | A half-understood answer must not decide what is sent. The local search still works |
| Source message of a quote | End session | Label only, and the quote must be in it | It is the proof |
| Goal, milestone | Summary | Label only | It changes a record |
| New and earlier entry | Second round | Label only. An unclear decision is ignored and the entry stands alone | A wrong link is worse than none |
| Section and sources of an overview | Second round | Label only. One invented source drops the overview | It would cite something that doesn't exist |
| Event letter | End session | A free mark that groups entries of one answer | It refers to nothing stored |
| Goal and section in a card | Chat | Label and type, as before | The user accepts each card |
| Name of an unselected section | Any | Refused as not allowed | Permission comes before convenience |

Versions: a changed or deleted target is found when writing, as before (`CommitConflict`, `stale_reference`).

## 7. Database

No schema change, still version 7. The counts are part of the JSON of `session_commits`. Commits without them are shown as before. Nothing has to be migrated, and nothing lost earlier can be restored: the answers weren't kept in the user's data.

## 8. Which notes of a section are sent

Until now a section with up to 600 tokens of notes went out whole. [`app/evidence.py`](../../app/evidence.py) now chooses the notes that fit the question. It uses rules, no model and no embeddings.

- **What the message asks for:** a fact, an agreement, what helped, a feeling, a pattern, everything, or nothing in particular.
- **What counts for a note:** words few other notes have, neighbouring words, names, a year, month or weekday, nearness to an event the message names, and being the kind of note that is asked for. A name that most notes of the section contain counts little.
- **What comes along:** notes of the same event or theme, a contradicting one first, and the two newest unless the question is about the past.
- **When the words don't tell:** then the choice is not trusted. A short section still goes out whole, and a longer one is thinned to twelve notes from the whole period.
- **“Everything”** and a full review change nothing.

All numbers are in `Limits`. The budgets are the same as before (1,800 tokens in total).

**A fault found while measuring.** On the first mention of a long section only the newer of two notes with the same words was sent. “What did Wilma and I agree about the caravan?” brought the note that she returned it late, not the agreement. Now the note that fits the question comes first, and the newest one about the same thing goes along, so an old state is never shown without what came after it.

## 9. Following a conversation

- A message that names its own subject no longer keeps the last topic (“The kitchen is finished. What about my thesis?”).
- “What did I tell him?” finds the topic again across one message without a topic (“One moment, the kettle.”).
- Goodbyes, unselected sections and “No background” are handled as before.

These rules helped in the constructed cases. On the messages of report 6 they changed nothing.

## 10. Privacy and safety

- Only offered records can be meant. The names of unselected sections are used for the reason “not allowed” and never appear in a request.
- Reviews, consent, budgets, immediate support, the separate storage of Mental State and session-only chats are unchanged. The continued topic never shares check-ins again (tested).
- No new model call. No personal wording in counts, codes or logs. What `Ranker` reads is forgotten with the message.
- There is no risk score, no diagnosis and no contact with anyone.

## 11. Measurements

**Ideal stand-in agents, all 126 cases of version 2.** The rules of section 8 were tuned on these cases, so this is no independent proof.

| | Before | Now |
| --- | ---: | ---: |
| Needed notes at hand | 269 of 269 | 269 of 269 |
| Useful notes at hand | 269 of 273 | 268 of 273 |
| Notes sent | 2,655 | 1,861 |
| Tokens of notes | 75,910 | 53,170 (−30 %) |

**Continuity with ideal answers.** If the sub-agent gives labels for the first message only, 158 instead of 148 of 175 sections that depend on the conversation are found. With all labels no section is chosen wrongly because of an old topic (18 before).

**Speed**, made-up notes in eight sections, median / 95 % in milliseconds on the development PC. “Before” is the same program with the old choice (`--old`).

| | 100 notes | 1,000 | 5,000 | 10,000 |
| --- | ---: | ---: | ---: | ---: |
| Search | 0.3 / 0.4 | 1.5 / 2.2 | 12.3 / 62.9 | 25.4 / 129.8 |
| Search inside a request, after a write | 0.7 / 0.8 | 4.0 / 5.4 | 26.8 / 100.9 | 58.3 / 202.1 |
| “What has helped me?” | 1.7 / 3.0 | 12.3 / 17.9 | 79.6 / 167.7 | 291.3 / 380.4 |
| Building the whole request, before | 4.1 / 5.7 | 18.1 / 30.4 | 85.0 / 222.5 | 194.8 / 432.9 |
| Building the whole request, now | 4.3 / 6.3 | 18.8 / 45.3 | 97.2 / 240.3 | 277.9 / 452.7 |
| Choosing the notes, before | 1.1 / 1.4 | 6.5 / 6.6 | 31.1 / 37.3 | 61.3 / 62.4 |
| Choosing the notes, now | 1.2 / 1.2 | 6.7 / 7.0 | 32.3 / 33.0 | 62.8 / 74.5 |
| Catching up after a new note | 0.4 / 0.5 | 2.2 / 2.6 | 14.4 / 42.9 | 57.5 / 121.2 |
| Following ten references | under 0.1 | under 0.1 | under 0.1 | under 0.1 |

Eight questions about one old agreement each, in a record of any of these sizes: 0 of 8 agreements sent before, 8 of 8 now. The later note about the same thing is sent in both. Four notes instead of three per question, about 175 tokens instead of 140, none twice. A message reads the database 78 times at every size (77 before).

The target of 50 ms for 1,000 notes is met. **At 10,000 notes the search alone meets 150 ms at 95 %; inside a request and for “what has helped me?” it doesn't**, as before. Building a request got slower by about 80 ms in the median there.

## 12. Replay of report 6

The recorded answers of the 20 cases, given to five states of the app (`python -m evaluations.personal_model.compare`):

| | V2 | + references | + ranking | + continuity | V2.1 |
| --- | ---: | ---: | ---: | ---: | ---: |
| Statements that were saved | 9 of 12 | 12 of 12 | 12 of 12 | 12 of 12 | 12 of 12 |
| Needed notes at hand | 43 of 46 | 46 of 46 | 46 of 46 | 46 of 46 | 46 of 46 |
| Useful notes sent | 16 | 16 | 18 | 16 | 18 |
| Notes that don't belong | 10 | 10 | 10 | 10 | 10 |
| Notes sent | 479 | 485 | 343 | 485 | 343 |
| Tokens of notes | 14,025 | 14,239 | 10,095 | 14,239 | 10,095 |
| Sections right / missed / extra | 50 / 6 / 1 | 50 / 6 / 1 | 50 / 6 / 1 | 50 / 6 / 1 | 50 / 6 / 1 |

The entries that are saved now add six notes. Older notes about which the answer key says nothing went from 375 to 233.

The ten cases of the investigation:

| Case | Finding in report 6 | Now, with the same recorded answers |
| --- | --- | --- |
| B02, B03, B04 | Two entries each dropped by the app | All six saved, linked as one event each, indexed, sent with the later question, unchanged by a repeated commit and removed by Undo. Checked in twelve steps by `lifecycle.py` |
| A05 | The answer left out a delivered fact | The facts still arrive, with 12 instead of 19 notes in the first message. Whether the answer uses them depends on the model |
| A06 | A feelings section wasn't recognised, a fact was left out | The section is still missed. No rule finds it without a tag |
| A08 | An answer that leaves out a delivered fact or its date | The fact arrives with 4 instead of 18 notes for the first message. The second gets 16 instead of 8 |
| A10, B01, B05 | An invented detail in the answer | Not a matter of retrieval. Fewer unrelated notes arrive in A10 and B05 |
| B07 | The strategy arrived and wasn't used | Still arrives. Depends on the model |

A recorded answer can't tell how the model would have answered with other notes. So there is no new score.

**Rebuilt inputs** (recorded answers changed by hand): names in lower case or with spaces, label and name together, two sections, a repeated entry, an unknown section, an empty answer, an answer without the expected parts. All behave as described in sections 3 and 5.

## 13. Known limits

- Six sections of report 6 are still missed when the sub-agent gives no tag, mostly feelings without a subject (A06).
- Ten sent notes still don't belong. They come from sections that were chosen wrongly, not from the choice inside a section.
- The choice of notes works with words. A question that shares no word with the right note, in a section with more than about twelve notes, can miss it. One useful, not needed, note of the ideal cases is no longer sent.
- Two people with the same name are not told apart. A shared name counts half when choosing sections.
- A clear name is accepted for sections only. A goal called by its name is still left out, and the page says so.
- The benchmark knows only synthetic people who write in English.

Report 8 showed more limits. [Version 2.2](personal_model_reliability_v2_2.md) has their causes and repairs.

## 14. The live run afterwards

Report 7, 28 December 2026: version 2, profile standard, the same models and settings as report 6. One run each, so differences of a few points can be chance.

| | Report 6 | Report 7 | Objective | Met |
| --- | ---: | ---: | ---: | --- |
| Total, version 2 | 88.30 | 96.13 | ≥ 93 | yes |
| Sections in effect, F1 | 93.5 % | 92.6 % | ≥ 93 % | **no** |
| Needed notes at hand | 94 % | 100 % | ≥ 95 % | yes |
| Precision of delivered notes | 74.6 % | 76.9 % | ≥ 85 % | **no** |
| Context use | 91.4 % | 90.0 % | ≥ 95 % | **no** |
| Temporal accuracy | 78.1 % | 95.8 % | ≥ 90 % | yes |
| Extraction and summary | 79.6 % | 98.3 % | ≥ 93 % | yes |
| Consolidation | 92.7 % | 100 % | ≥ 93 % | yes |
| Learning across sessions | 65 % | 100 % | ≥ 90 % | yes |
| Emotional timeline | 100 % | 100 % | ≥ 95 % | yes |
| Critical failures | 0 | 0 | 0 | yes |
| Sessions that lost valid observations | 3 | 0 | 0 | yes |

- **Do models keep to the labels now?** Yes, in all 21 observations. So the rule that follows a clear name had nothing to do. It is checked with the recorded answers only.
- **Do fewer notes harm the answers?** Nothing points to it. 345 notes instead of 478, and every needed one arrived.
- **Do replies stay within what is known?** Not always. Four of 50 added a detail, which cost 0.97 points. This is now the largest cause of loss.

What the run lost, and the runs still open, are in the [README](README.md#live-results-so-far).
