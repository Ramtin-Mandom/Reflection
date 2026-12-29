# Personal model: dates, connections and corrections (version 2.3)

What was repaired in the app after report 10, and how that was checked. The changes in the measurement are in [Benchmark version 2.3](personal_model_benchmark_v2_3.md). The earlier repairs are in [Memory accuracy and uncertainty](personal_model_reliability_v2_2.md).

**No real model was used for anything on this page.** Results are deterministic (rules, database, stand-in agents) or replayed (recorded answers of report 10 given to today's app). The live runs afterwards are in section 8.

## 1. What report 10 showed

| Case | What went wrong | Cause |
| --- | --- | --- |
| R14 | “I made her tea and felt calm” was saved as a note of 15 December | The sub-agent called it present, and the app believed it |
| R02 | “He lent me his projector until the holidays” got the day of the chat | The same |
| R14 | “… not long after the two of you argued” | Two true facts, joined by an order nobody told |
| R10 | “I can't change the saved note, you may want to fix it yourself” | The main agent didn't know what End session does |
| R15 | “That afternoon” | An invented time of day |

Only R15 cost points. The benchmark didn't look at the others.

## 2. When something happened

`app/happened.py` decides it for ordinary notes and for Mental State, with one set of rules. The sub-agent's answer is a suggestion. The words of the clause decide.

| Kind | Example | Date |
| --- | --- | --- |
| Present | “I feel calm” | the day of the chat |
| Past with a time | “I felt anxious yesterday” | yesterday |
| Past without a time | “I felt calm”, “I made her tea and felt calm”, “He lent me his projector until the holidays” | unknown |
| Future | “On Saturday I will prune the roses” | an intention, as of the chat |
| Recurring | “Every Thursday I read to the newcomers” | as of the chat |
| Unclear | the words allow more than one reading | unknown |

- **Clause by clause.** In “On Sunday I drew two leaves, and right now I feel rested” each part has its own time. A time carries over only inside one connected statement (“Yesterday I carried the frames and felt proud”).
- **No false precision.** “In October” stays a month. “Until the holidays” is the end of the loan, not its beginning.
- **Told is not happened.** A note without a date keeps the day it was written down, apart. A request names it as “written down”, never as the date. The page of the context shows only that the date is unknown.
- **Safety is unchanged.** A present danger is recognised before any of this, and a safety concern without a date is kept, unconfirmed.

Existing entries aren't changed. A wrong date from an earlier version stays until the user corrects it.

## 3. What the main agent is told

New rules in `app/remote_request.py`:

- Nothing the user didn't say: no date, place, circumstance or feeling.
- Each note stands alone. Order, cause, feeling or relationship between two notes only if a note or the user says so.
- What is known, what is a reading and what is only possible are worded differently. What the notes do say is used without hedging.
- **How a correction works.** The user can correct an entry by ending the session. The app shows what its sub-agent would read, asks, and lists what was changed, with Undo. On the PC the entry can also be corrected by hand.
- The agent never says that something was saved or corrected, and never that it can't be.

These are instructions. They make a mistake less likely and can't rule it out.

## 4. Corrections

- “Please take back the note about …” now counts as taking back.
- “He gave the tent back”, “sold” and “repaid” now count as words of a change. “A pat on the back” doesn't.
- As before, the app acts only if the user's own words say so and exactly one entry fits. In doubt both stay.

## 5. Replay of report 10

The recorded answers of the sub-agent, given to today's app (`recorded/report10.json`):

| | Report 10 | Now |
| --- | --- | --- |
| R02: the projector | 15 December | date unknown, still found later |
| R02: “there is a second Tom in my life now” | 15 December | the same, rightly |
| R14: the tea | 15 December | date unknown |
| R14: the calm | date unknown | the same |
| R10: Viktor's month | August 2026 | the same |

No critical rule is broken. The replies were recorded and say nothing about section 3.

## 6. Known limits

- The rules know English wordings. An unusual one gives no date, which loses something and invents nothing.
- Where the words are ambiguous, the entry has no date. The user can add one.
- A decision or promise that holds now has the day of the chat, although it may be older.
- A safety concern keeps the sub-agent's “now”. Losing a present danger would be worse.
- Overviews and summaries are written by the sub-agent. Their wording isn't checked for dates by these rules.
- A correction needs the second round of End session and shared words with the earlier entry.

## 7. Left for the Context remake

People and things as entries of their own, graphs of relations and time, the structure of contexts, a larger page to manage memory, search by meaning, Pattern Detective, and a different choice of notes (R09 and R13 of report 10 still bring notes from a section that isn't needed).

## 8. The live runs afterwards

28 December 2026, one run each of `smoke`, `integrity`, `extended` and `standard` of version 2.3. No made-up date was saved, corrections were explained rightly, and the faults of section 1 didn't come back. Two smaller faults of the app were found: the mark “an exception” is taken for the user's own word, and a feeling can get two dates when the sub-agent rewords it into the past. Figures and the full list are in the [README](README.md#live-results-so-far).

Both are repaired since (29 December 2026):

- The mark now reads “unlike other notes”, and the agent is told that everything in the brackets comes from the app. Whether it stops the mistake is unmeasured with a real agent.
- A plain present feeling (“I feel relieved”) keeps the day of the chat when the sub-agent calls it past but names that same day. It still gets no date when the sub-agent names another day, or when the message also mentions an earlier time, because it may then be a story told in the present.

The recorded answers of the 49 live cases of reports 13, 14 and 15, given to the repaired app, change one check: B02 is right now. Nothing got worse.
