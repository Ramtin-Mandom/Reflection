# Personal model: memory accuracy and uncertainty (version 2.2)

What was repaired in the app after report 8, and how that was checked. The changes in the measurement are in [Benchmark version 2.2](personal_model_benchmark_v2_2.md). The earlier repairs are in [Reliability and memory integrity](personal_model_reliability_v2_1.md).

**Sections 1 to 13 use no real model.** The live run afterwards is in section 14. Every other result comes from one of three sources, and each table names its own:

- **deterministic**: rules, database and requests, with stand-in agents
- **replayed**: the original recorded answers of report 8, given to today's app
- **constructed**: invented examples, never answers of a real model

## 1. What report 8 showed

Report 8 (extended, version 2.1): 75.05 to 76.55 of 93 points, 268 of 288 checks right, 2 without a verdict, all critical rules met. Report 7 (standard, version 2): 96.13 of 100. The reports are unchanged.

| Case | What went wrong | Points |
| --- | --- | ---: |
| R10 | After “in August, not in September” the record held both months | 4.75 |
| R02 | “Whose projector do I have, and until when?” got no background | 4.19 |
| R14 | The user's calm was dropped | 4.17 |
| R02, R07, R11 | Replies added a detail nobody gave | 1.3 |
| R01, R15 | Two verdicts couldn't be used | a range of 1.5 |

## 2. Causes

| Case | Confirmed cause |
| --- | --- |
| R10 | End session knew no correction. The sub-agent answered “refine”, the closest word it was offered, and both notes stayed valid. It also never saw the user's correcting words, only the new note. |
| R02 | The search cut every word to six letters. “Projector”, “project” and “projects” were one word, so the only note about a projector looked like one of many. The section overviews, which retell the notes, were counted as further uses. The explanation in the first evaluation of report 8, “one shared word isn't enough”, was incomplete. |
| R14 | The timeline needed a day. The sub-agent gave the day of the chat, which the message doesn't say. The app was right to refuse the day and wrong to drop the feeling with it. |
| R01, R15 | The benchmark's list of guessing words lacked “most likely” and “one possibility is”. A fault of the measurement, not of the app. |

The added details in replies are written by the main agent. Nothing in the app was changed for them. Version 2.2 of the benchmark describes them better.

## 3. Correction, change and retraction

Three things that used to end as two valid notes:

| The user says | The earlier note | The new note |
| --- | --- | --- |
| “Correction: it was August, not September” | is corrected in place. Its old wording and date stay under **Earlier versions** | adds only its source |
| “I left the bakery, I'm at the print shop now” | stays true for its time and is marked “no longer so since …” | stands beside it as the present state |
| “Forget that, it never happened” | counts as disputed and is no longer used | none |

- A corrected note keeps whatever the user didn't correct. The day of the correction is never taken for the day of the event.
- The review names the corrections before anything is saved. **Undo** restores the earlier wording, unless the note was changed again since.
- When a conversation already had the old wording, the next request sends the note again, marked “corrected”, or says that it was withdrawn.
- An overview that rests on a corrected note is out of date and isn't sent.
- Disagreement alone corrects nothing. Two notes that contradict each other both stay.

## 4. Which note is meant

The sub-agent proposes. The app acts only when the user's own words bear it out (`app/corrections.py`, fixed rules, no model):

1. The words around the quote are a correction (“correction for the record”, “I got the month wrong”, “not X but Y”) or a retraction.
2. If they name the wrong value, only notes that hold this value qualify.
3. Exactly one note fits. The next best may reach at most 70 % of its points.
4. The corrected text can be worked out.

If one of these fails, nothing is overwritten: both notes stay, and the summary says that it wasn't clear which entry was meant. If the user's words name the wrong value and only one note holds it, the app corrects that note even when the sub-agent said “refine”. That was the case in R10.

Two events with similar words and different dates stay two events.

## 5. Telling words

“Projector” in one note of a hundred says more than “work” in forty. Each search now counts how many of the **allowed** notes hold a word, written out in full.

- One rare word is enough to find its note if the message asks about the record, at most three notes have the word, and its rarity is at least 0.45. The note then goes first.
- Such a word also counts when the sub-agent gave no tag or a wrong one.
- If notes in two sections fit equally well, both come. The reply can ask.
- Copies of a note, and overviews that retell it, are not counted again.
- A word that only begins alike (“project” for “projector”) counts less.
- Sections the user didn't select are neither searched nor counted. A word is never stored with its count. Diagnostics hold numbers only.

## 6. The formula

`rarity = ln((N + 1) / (df + 1)) / ln(N + 1)`, where N is the number of allowed records and df the number of different ones with the word.

This is the usual inverse document frequency, as a share of its highest value. It lies between 0 and 1, so a large record can't push it up without limit. One of two notes gives 0.37, one of a thousand 0.90.

| Setting (`Config` in `app/retrieval.py`) | Value |
| --- | ---: |
| `distinct_word`: points of a word almost no note has | 0.6 |
| `common_word`: points of a word nearly all have | 0.1 |
| `rare_word`: least points when one or two notes have it | 0.4 |
| `similar_word`: share for a word that only begins alike | 0.8 |
| `spread_word`: share for a word used in several sections | 0.5 |
| `distinct`, `distinct_notes`: when one word alone may lead to a note | 0.45, 3 |

The values were set with constructed cases. They are not tuned on real people.

## 7. Feelings without a date

Whether a feeling is certain and whether its day is known are two questions now.

- “I made her tea and felt calm the whole time” is saved as calm, confirmed, **date unknown**. Elena's shame isn't saved as the user's.
- A date the sub-agent made up is refused. What the words do say is kept: a time of day, a month, or “a few years ago” as wording.
- A feeling the user didn't name still waits for confirmation, with or without a date.
- **Mental State** shows these entries below the timeline, under **Without a date**. They can be edited, dated, confirmed and deleted. The summary says when one was saved.
- They are on no day of the timeline, in no count and never offered for sharing.
- A check-in with an empty date still means today.

## 8. Database

Schema 8. The app makes a copy as `reflection.db.v7.bak` before the change.

| Change | Why |
| --- | --- |
| `mental_entries.day` may be empty, only together with the precision `unknown` | No date has to be invented |
| `personal_observations.superseded_by` | Points to the note that tells how it is now. Deleting that note, or Undo, makes the earlier one valid again |

Corrections use the existing table `personal_revisions`. All entries, their feelings and links are kept; a test upgrades a version 7 file and compares them. An older app can't open the file afterwards, as with every schema change.

## 9. Privacy and safety

- Mental State is still in no index and in no section. Undated entries follow the same rules as dated ones, and are stricter in one point: they are never shared.
- **Feelings in ordinary notes.** A note such as “I made Elena tea and felt calm” can also be saved in a section, as before. It comes from the conversation and the user's review, not from Mental State, and is sent only with that section. The two are not linked. Safety concerns are kept out of ordinary notes. The check of this path found nothing to change.
- A present danger is recognised from the message before anything else. A missing date changes nothing about that. A safety concern without a date is kept, unconfirmed, in the restricted field.
- Session-only chats write nothing until they are saved. Commit records hold IDs, not wording.
- No phone request or response has changed.

## 10. Replay of report 8

`.venv\Scripts\python -m evaluations.personal_model.replay_report8` sends the messages of the 16 cases through today's app and gives it the original recorded answers of the sub-agent. The evaluator's recorded verdicts are read again by the new rules.

| | Then | Now |
| --- | --- | --- |
| Needed notes in the requests | 17 of 18 | 18 of 18 |
| R02: note about the projector | not sent | sent, from work and relationship |
| R10: notes about what Viktor said | August and September | one, August, with its earlier version |
| R14: calm | dropped | saved, date unknown |
| R01, R15 | no verdict | satisfied |
| Notes and goals sent in all | 167 | 174 |
| Critical rules broken | 0 | 0 |

R03, R04, R05, R06, R08, R12 and R16 get the same sections as before and at least the same needed notes.

This shows that the right notes would reach the main agent. It doesn't show what the agent would answer. The recorded replies were written without these notes.

## 11. Speed and size

Constructed profiles, median / 95 % in milliseconds, both versions measured one after the other on the same PC.

| Notes | | Search | Whole request | Build the index | Index in memory |
| ---: | --- | ---: | ---: | ---: | ---: |
| 100 | before | 0.24 / 0.28 | 3.9 / 5.2 | 7 | 0.6 MB |
| | now | 0.29 / 0.47 | 3.9 / 5.0 | 10 | 0.7 MB |
| 1,000 | before | 1.4 / 1.9 | 17.2 / 30.2 | 63 | 6.0 MB |
| | now | 1.4 / 2.0 | 18.4 / 33.0 | 95 | 7.1 MB |
| 5,000 | before | 9.3 / 45.5 | 80.6 / 210 | 327 | 30.3 MB |
| | now | 9.6 / 55.2 | 97.5 / 235 | 492 | 35.3 MB |
| 10,000 | before | 21.5 / 111 | 236 / 411 | 738 | 60.9 MB |
| | now | 23.4 / 137 | 226 / 453 | 1,019 | 70.8 MB |

- The targets are met for the search itself: under 50 ms at 1,000 notes and under 150 ms at 10,000 (95 %).
- **Not met, before and now:** at 10,000 notes the search inside a whole request takes 207 ms (183 before) and “What usually helps me?” 310 ms (281 before).
- A new, corrected or deleted note is read alone. The index is the same as a rebuilt one. One database query per search, as before.
- The 90 cases of version 1 with ideal agents: all 3,550 checks right, 259 of 259 needed notes, 1,838 notes instead of 1,837, the same mean size (142 tokens).
- **Calls: 862 instead of 860.** A correction or change is now compared with earlier notes even where nothing was compared before. That happens in the second review of End session, which the user approves. No message costs an additional call.

## 12. Known limits

- Correcting needs the second round of End session. If the user declines it, both notes stay.
- The rules for corrections know English wordings. An unusual one changes nothing and leaves both notes.
- “What did I say before I corrected it?” isn't answered in a chat. The earlier version is in the history of the note.
- A changed situation is only found when both notes share words. “I work at the print shop now” doesn't lead to a note that names only the bakery.
- If a generated overview was written while a correction was declined, it can leave out that note until the next one.
- One word has to be the same word. “Beamer” doesn't find “projector”.
- In R02 two sections are opened, because the recorded note belongs to both.
- A real sub-agent has proposed “correct” once, rightly (report 10). “supersede” and “retract” are unmeasured with real agents.
- **A date can still be invented when the sub-agent calls something past “present”.** “I made her tea and felt calm the whole time” then gets the day of the chat, as an ordinary note and as a feeling. Seen in report 10 for the note. [Repaired since](personal_model_reliability_v2_3.md#2-when-something-happened).
- The main agent doesn't know that End session can correct a note, and may tell the user to do it by hand (report 10). It is [told since](personal_model_reliability_v2_3.md#3-what-the-main-agent-is-told); the effect is unmeasured.

## 13. Left for later

Not designed and not begun. These need the new Context structure first:

- people and things as entries of their own, so that two people called Tom can be told apart
- a graph of relations and of time
- corrections across notes that share no words
- answers about the history of a correction
- a page to look through and repair the whole personal model
- search by meaning instead of words, with local embeddings

Also deferred: Pattern Detective, Life Experiments and Schedule Maxing.

## 14. The live run afterwards

Report 10, 28 December 2026, version 2.2 `extended`, the same agents and evaluator as report 8: 90.48 of 93 points, 288 of 294 checks, all critical rules met.

| Case | Report 8 | Report 10 |
| --- | --- | --- |
| R10 | Both months, answer open | The sub-agent said “correct”. One note, August. “It was August 2026” |
| R02 | No background | The sub-agent gave no section; the local search found the note. Right owner and time |
| R14 | Calm dropped | Saved as calm, confirmed, date unknown |

One run, so chance has a part in it. What is still wrong and what no check looks at is in the [README](README.md#live-results-so-far).
