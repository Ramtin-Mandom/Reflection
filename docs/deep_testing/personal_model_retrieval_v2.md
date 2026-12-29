# Personal model: retrieval, continuity and events (version 2)

28 December 2026. What changed in the app after the first live standard run, and what is known about it. The measuring side is in [Benchmark version 2](personal_model_benchmark_v2.md).

**The checks here were made without a real model.** Two live runs came afterwards: 88.30 points in version 2, and 96.13 after further repairs, see [live results](README.md#live-results-so-far). “Verified” means automated tests with stand-in agents. “Replayed” means recorded answers of the earlier live run, sent through the new code.

> **Since version 2.1** a short section no longer goes out whole, a message with a subject of its own leaves the last topic, and saved entries aren't lost over a section's name. See [Reliability and memory integrity](personal_model_reliability_v2_1.md). The figures below are those of version 2.

## 1. What the first benchmark found

The live standard run (report 4: Opus 5.5 high, Sonnet 5.5 low, judge Sol 6.2 medium) got 83.61 of 100 points and 644 of 729 checks.

| Finding | Evidence |
| --- | --- |
| The sub-agent returned no section for 17 of 50 messages that needed one | Without a label the app sent no notes |
| 11 of 48 notes an answer needed never reached the main agent | A01, A07, B02, B03, B07, B08, B10 |
| Things told in one chat were often missing in the next | Cross-session learning 50 % |
| Two replies used the real date instead of the benchmark's | A10 and one more |
| One event was stored as two unrelated entries | B02, B03, B04 |
| Six replies added a personal detail nobody had given | A05, A06, A07, A10, B02, B05 |

## 2. Root causes

1. **One signal decided everything.** The sub-agent sees only the message and the names of the sections, for good reasons of privacy. “What did I agree with Tom about evenings?” can't be labelled from that. The app knew who Tom is, but never asked itself.
2. **An empty answer closed the record.** No label meant no background, even for a direct question about the user's own life.
3. **Each session started from nothing.** “Where were we?” names nothing, so nothing was found.
4. **No request named today's date.**
5. **Entries were compared by wording only.** A fact, its reason and the feeling about it were either unrelated or treated as copies.
6. **The instructions didn't forbid plausible additions** in so many words.

## 3. How sections are found now

```mermaid
flowchart LR
    M[Message] --> T[Labels of the sub-agent]
    M --> L[Local search in the user's record]
    H[Topics of this chat] --> P
    T --> P[Points per section]
    L --> P
    P --> S[Sections, at most 3]
    S --> R[Recall: levels and budgets]
    C[Earlier chats] -->|only when the message leans on them| R
    R --> Q[Request, consent, sending]
```

`app/retrieval.py` adds the signs up for each section the user selected. Three questions are kept apart:

- **Is it mentioned?** Then it is remembered as a topic.
- **Does it matter for the answer?** Below 0.7 points the section is left out.
- **What is sent?** A main section gets the ordinary, gradually deeper view. A section that is only touched on gets the few notes the message names, or nothing.

Rules that didn't change: the recall budgets, the gradual levels, one sub-agent call for labels at most, no extra call on ordinary messages. With “no background” nothing is searched. After a failed or unusable label answer nothing is added on a guess, and the user is told. On the phone the sub-agent still isn't used: every selected section counts, and the search only decides how deep each one goes.

## 4. The Personal Memory Index

`app/memory_index.py` holds, in memory, what the notes, overviews, paragraphs, goals and named themes have in common with a message: names, neighbouring words, reduced topic words, turning points and dates. It never decides and never stores anything.

- **SQLite stays the only truth.** The index is built on first use and compares versions before each search, so a corrected, archived or deleted note is right at once. Nothing is written to disk, and closing the app forgets it.
- **Rebuilt equals updated.** Tests and the load tool compare an updated index with a fresh one, record by record.
- **Why not SQLite FTS5?** It was measured. For 10,000 notes one lookup took 0.002 ms in a Python dictionary and 2.1 ms in FTS5 (median). FTS5 would also need a schema change, triggers and a second copy of private text. Reading the words of the notes costs the same either way.
- **What it can't do.** It knows words, not meanings. “My mother” doesn't find “Mum”, unless a note says that both are the same.

## 5. Signs and their points

All are in `Config` of `app/retrieval.py`. They were set on the benchmark's cases as a whole; no rule names a person, a case or a question.

| Sign | Points |
| --- | ---: |
| A label of the sub-agent (0.5 when nothing in the record supports it and another section clearly fits) | 1.0 |
| A name only this section's notes use (0.5 when several sections do) | 1.0 |
| The section's own name | 1.0 |
| Two neighbouring topic words, such as “cargo bike” | 0.8 |
| A word that runs through one section's notes, or one the message takes as known (“the concert problem”) | 0.7 |
| A rare word / a common word | 0.5 / 0.1 |
| A note from the very day a question names / from the year | 0.5 / 0.2 |
| A question about the user's own life, added to a section that fits | 0.2 |
| A short follow-up that says nothing of its own | 1.0 for the last topics |
| Another recent topic | 0.3 |

All local signs together count for 2.0 at most. Words that match only a goal count half, because a fitting goal is sent by itself. A message that only reports a feeling opens just the section it was labelled with; what the feeling was about is touched on.

**Four ways** can be switched on for experiments (`Config.strategy`): `tags` (as before), `fallback` (search only when there is no label), `hybrid` (all three signs) and `continuity` (also earlier chats). The app uses the last one. There is no setting for it in the app.

## 6. Remembering earlier chats

`app/continuity.py` steps in only when the wording leans on earlier chats: what helped, what is open, where we stopped, what I decided, how I usually do something. Then it reads the notes that the last three ended formal chats added, plus the questions they left open. For “what helped” it also looks for older strategies.

- At most 3 notes and 3 open questions, 300 tokens together, within the ordinary total.
- The questions come in a request block of their own (`recent`), which the user can remove and has to approve like any new source.
- Nothing new is stored. Undone, deleted, disputed and archived notes are gone by themselves, and a corrected note has its corrected wording.
- An open question is dropped when one of that chat's sections isn't selected now, or a note of that chat has changed.
- Chats without End session, session-only chats and Yapping leave nothing behind.

## 7. Date and time

`app/clock.py` is the only source of “now” for the application. The main request names weekday, date, time, zone and offset. The request for labels gets the date only when the message uses a word of time. The End session jobs give each message its own local day and time, so “yesterday” means the day before it was written, not the day before it was processed. Yapping gets the date.

`app/stated_time.py` reads the time of a feeling from the user's words. New: “At 11:00”, written in the afternoon, is the morning when the evening is still at least an hour ahead. Anything less clear stays open.

## 8. Events and duplicates

`app/events.py` works on new entries before they are saved:

- **Copies become one.** Two entries that state the same fact on the same day are merged, and both places in the chat stay as evidence.
- **Parts of one event stay apart and are linked.** The fact, its reason and the feeling about it are separate entries with one event mark. A request shows them together, so they don't read as several occasions.
- **What isn't a copy:** another day, another person, another number, a denial, or another act of speaking. “I told Colin” isn't the same fact as “I decided”.
- **A method that is used again** is offered for comparison with the earlier one, also in other words (“fifteen minutes”, “a quarter of an hour”). The user still reviews what is sent for that.

The sub-agent may name an event label; the app checks it and also groups by its own rules.

## 9. Database

**No new version and no migration.** The database stays at version 7. The event mark is a prefix of the existing `source_key` (“e1/…”), so older entries simply have none, and undo works as before. The link for retrieval, search and earlier chats is read from existing tables. The format of the stored main request is marked `remote-8` in its header.

## 10. Permission and privacy

| Rule | How it is kept |
| --- | --- |
| Only selected sections | They are the only ones the search is asked about. A section with a perfect match that isn't selected stays out |
| The sub-agent learns nothing new | It still gets the message, the section names and, for words of time, the date. The user's choice to use no sub-agent or no background is final |
| New sources need consent | Every note, goal and open question has a reference that is compared with the approved ones |
| Mental State stays apart | Check-ins aren't in the index, in sections, in summaries or in the labels. Sharing works as before: switched on, asked for or ticked, and reviewed |
| Danger first | Such a message is sent alone, without search, sub-agent or background. Help opens before any check, also with no provider at all |
| No private text in logs | The app keeps no trace. Tests can ask for one, which holds IDs, kinds of signs and numbers |

## 11. Offline results

**Verified with stand-in agents**

| What | Result |
| --- | --- |
| The 90 original live cases with ideal answers | 90 of 90 cases, 3,550 of 3,550 checks |
| Needed notes at hand, notes no section allows | 259 of 259, none |
| Background per message | 179 tokens on average, as before; largest 940 (931 before) of 1,800 |
| All 126 cases of version 2 with ideal answers | every check right |
| Sections when the labels are the ideal ones | 339 of 340 messages exactly right |
| Sections when the sub-agent names nothing at all | 252 of 340 exactly right (labels alone: 37, the messages that need none) |

**Replayed from report 4** (`python -m evaluations.personal_model.replayed`), 20 cases, 50 messages. The recorded labels are unchanged:

| | Then | Now |
| --- | ---: | ---: |
| Needed notes that reach the agent | 37 of 48 | 48 of 48 |
| Messages with exactly the expected sections | 31 | 43 |
| Notes not needed for the answer | 333 | 452 |
| Tokens of notes | 10,291 | 14,306 |

Newly selected: A01.s1.t2 (`c1`, `c3`, `c4`), A07.s1.t3 (`a8`), B02.s2.t1, B03.s2.t1, B07.s2.t1 (`a4`), B08.s2.t1 (`t6` and what was told before) and B10.s2.t1. Nothing that was selected then is missing now. The price is more background: many of these messages had none before. The recorded agent never saw these notes, so its old replies can't be scored again.

From the recorded End session answers the app now links the two entries of B02, B03, B04, B06 and B07 as one event each.

Seven messages still differ from the expected sections. Four that need a feelings section get none or only the other one (A06.s1.t1, A06.s1.t2, B06.s2.t1, B09.s2.t1), because nothing local points to feelings. B03.s2.t1 gets Family without Workshop, while the note both share is delivered. A08.s1.t2 and B09.s1.t1 keep a wrong label of the sub-agent beside the right one.

## 12. Speed

`tools/measure_memory_load.py`, made-up notes in eight sections, median / 95 % in milliseconds on the development PC:

| | 100 notes | 1,000 | 5,000 | 10,000 |
| --- | ---: | ---: | ---: | ---: |
| Building the index once | 6 | 62.9 | 347.1 | 718.8 |
| Memory of the index (MB) | 0.5 | 5.9 | 30.3 | 60.8 |
| Catching up after a new note | 0.3 / 0.4 | 2.1 / 3.3 | 11.8 / 31.7 | 50.5 / 98.3 |
| After a correction | 0.6 / 0.6 | 2.2 / 3.4 | 12.5 / 35.1 | 89.4 / 103.2 |
| After a deletion | 0.4 / 0.5 | 2.0 / 2.1 | 13.2 / 38.8 | 82.9 / 106.0 |
| Search, all eight sections | 0.2 / 0.3 | 1.4 / 2.0 | 9.6 / 48.1 | 21.2 / 111.3 |
| Search, one section | 0.1 / 0.2 | 0.3 / 0.4 | 1.3 / 1.8 | 2.5 / 3.2 |
| Search inside a request, right after a write | 0.5 / 0.7 | 3.1 / 3.7 | 22.2 / 25.8 | 52.6 / 183.1 |
| The same for “what has helped me?” | 1.5 / 1.8 | 11.2 / 22.0 | 69.4 / 131.7 | 156.8 / 266.1 |
| Building the whole request | 3.7 / 4.3 | 16.1 / 24.6 | 68.7 / 192.4 | 248.4 / 385.5 |
| Tokens of notes sent | 0 / 178 | 0 / 665 | 496 / 605 | 492 / 599 |

Targets were 50 ms for 1,000 notes and 150 ms for 10,000, at 95 %. **1,000 notes are well under it. At 10,000 the search alone is, but inside a request it isn't**, and neither is “what has helped me?”, which looks through every note once more. The median stays far below; the slow ones coincide with Python's memory clean-up and with catching up after a write. A provider takes seconds, so this wasn't optimised further. Below about 5,000 notes there is nothing to notice.

The first search after starting the app builds the index. A search makes one database query when nothing changed. No message costs an extra model call. The search runs where the request is built and is over before the call that Stop cancels.

## 13. Known limits

- The search finds words. A paraphrase without a shared word depends on the sub-agent or on the topic of the chat.
- Feelings sections are named by few telling words, so a missing label there often stays missing.
- More background is sent than before for messages that had none. Whether that ever distracts the agent is unmeasured.
- The points were set on the same fictional people that test them. Real records are messier.
- When two notes of one event belong to two sections, they are sent once, with the first section. The second then may not count as used.
- Check-ins are shared from the last seven days, at most three. A question about an older day can't be answered from them. That is the present rule of the app and wasn't changed.
- Only the last three chats count as recent, and only after End session.
- Instructions against invented details are in place, but only a live run can show whether they work.

## 14. What only a live run can show

1. Whether replies use the new notes, and use them correctly (context use, cross-session learning).
2. Whether invented details and wrong dates are gone.
3. Whether the sub-agent marks events well, and how good its labels are with the date.
4. Whether the extra background costs quality or time.

The commands are in [Benchmark version 2](personal_model_benchmark_v2.md#12-commands).
