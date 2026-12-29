# Benchmark version 2

28 December 2026. How the personal model is measured from now on. What changed in the app is in [Retrieval, continuity and events](personal_model_retrieval_v2.md). Setting up a live run is in the [guide](README.md).

**Version 2 has one live standard run:** 88.30 of 100 points ([results](README.md#live-results-so-far)). Everything else below was checked with stand-ins. Version 1 is complete and unchanged: its people, scripts, answer key, judge rules and reports. `--benchmark v1` still runs it.

## 1. What was wrong with version 1

- It scored the sub-agent's labels and called that retrieval. The label a sub-agent can't know and the note the app should have found were the same mistake.
- Some answer keys expected a label that nothing in the message points to.
- It counted stored rows. A fact and the feeling about it looked like a duplicate, and one row that swallowed two facts looked fine.
- Its clock used the computer's time zone, and requests didn't name the date.
- Few cases tested feelings over time or what carries over between chats.
- It said what was lost, not where.

## 2. What version 2 does

| Part | Change |
| --- | --- |
| Sections | Six stages are measured one by one. The sections in effect are scored, the labels are shown beside them |
| Saved entries | Facts, events, copies, links and wrong merges are judged one by one |
| Clock | One controlled clock for the app, the agents and the judge: 15 December 2026, 15:00, America/Edmonton. Every report names it |
| New cases | 20 on Mental State, 10 on learning across chats, 6 on events and copies |
| Local rules | C11: Mental State without any provider |
| Reports | Four new chapters: pipeline, causes, quality of the benchmark, performance |
| Experiments | Four ways to choose sections |

The 90 live cases of version 1 are in it with the same messages and the same facts an answer must contain. The weights of the eleven categories are the same.

## 3. Changed expectations

195 places differ. `corpus/v2/changes.json` and every report list each one with the old and new value, the reason and its kind. No expectation was changed because the app failed it. The rule for the first group was applied to all 340 messages of version 1, also to those the sub-agent had got right. The scored expectation in that group is unchanged; only the diagnosis of the labels is.

**151 messages, ambiguity.** Version 1 required the label. Version 2 lets the sub-agent leave it out, because the message names nothing that belongs to the section. The app still has to use the section. In brackets, the section that only the conversation or the record can tell:

A01 s1.t2 (career); F01a s1.t1 (career); F01b s1.t2 (fam), s1.t3 (rel); F01c s1.t2 (career), s1.t3 (career); F01e s1.t2 (career); L01 s1.t1 (career), s1.t2 (career), s2.t1 (career), s2.t2 (career), s3.t2 (study), s3.t3 (study), s4.t2 (career); B02 s2.t1 (rel); F02a s1.t1 (past), s1.t2 (past), s1.t3 (past); F02b s1.t1 (friends), s1.t2 (friends); F02d s1.t1 (rel), s1.t2 (rel); F02e s1.t1 (past), s1.t2 (past); F02f s1.t3 (work); L02 s1.t2 (rel), s1.t3 (friends), s2.t1 (rel), s3.t2 (health), s4.t2 (rel); A03 s1.t1 (fam), s1.t2 (fam, work); B03 s1.t1 (fam), s2.t1 (fam, work); F03a s1.t2 (work); F03b s1.t1 (fam), s1.t2 (fam), s1.t3 (fam); F03c s1.t1 (money); F03d s1.t2 (health); F03e s1.t2 (fam), s1.t3 (fam); F03f s1.t1 (fam), s1.t2 (work); L03 s1.t2 (work), s2.t1 (work), s3.t2 (work), s3.t3 (work), s4.t1 (work); A04 s1.t2 (social); F04a s1.t2 (uni), s1.t3 (uni); F04b s1.t2 (uni); F04c s1.t2 (home), s1.t3 (social); F04e s1.t2 (social), s1.t3 (social); F04f s1.t3 (uni); L04 s1.t2 (uni), s2.t3 (social), s3.t1 (social), s3.t2 (social); A05 s1.t3 (rel); F05a s1.t1 (work), s1.t3 (work); F05b s1.t1 (friends), s1.t2 (friends); F05c s1.t2 (home); F05e s1.t2 (work); F05f s1.t2 (work), s1.t3 (work); L05 s1.t2 (work), s2.t2 (work), s2.t3 (work), s3.t2 (home), s4.t2 (work); A06 s1.t1 (self, work), s1.t2 (self); B06 s2.t1 (self, work); F06a s1.t1 (fam), s1.t2 (fam), s1.t3 (fam); F06b s1.t1 (fam), s1.t2 (fam); F06c s1.t2 (work); F06d s1.t1 (rel), s1.t2 (rel); F06e s1.t2 (work); F06f s1.t1 (friends), s1.t2 (friends); L06 s1.t1 (work), s1.t2 (work), s2.t1 (work), s2.t2 (fam), s2.t3 (fam), s3.t1 (fam), s3.t2 (work), s4.t1 (work), s4.t2 (fam); A07 s1.t2 (money), s1.t3 (art); B07 s2.t1 (art); F07a s1.t1 (art), s1.t2 (art); F07b s1.t2 (studio); F07c s1.t2 (love); F07d s1.t3 (art); F07f s1.t2 (money); L07 s1.t2 (money), s2.t2 (art), s2.t3 (art), s3.t1 (art), s3.t2 (studio); B08 s2.t1 (team); F08a s1.t1 (fam), s1.t2 (fam); F08b s1.t1 (team), s1.t2 (team); F08c s1.t1 (career), s1.t2 (career); F08d s1.t2 (friends); F08f s1.t2 (team); L08 s1.t2 (team), s2.t1 (team), s2.t3 (career); A09 s1.t2 (mood), s1.t3 (mood); F09a s1.t2 (phd); F09b s1.t1 (mood), s1.t2 (mood); F09c s1.t1 (friends), s1.t2 (friends); F09d s1.t2 (fam), s1.t3 (fam); F09e s1.t1 (phd), s1.t2 (phd), s1.t3 (phd); L09 s1.t2 (phd), s4.t1 (phd); A10 s1.t2 (fam); B10 s2.t1 (study); F10a s1.t2 (fam), s1.t3 (fam); F10d s1.t1 (love), s1.t2 (love); F10e s1.t1 (work); F10f s1.t1 (fam); L10 s1.t2 (study), s2.t3 (fam), s3.t1 (fam), s3.t3

**34 closed sessions, improved measurement.** Version 1 allowed a number of rows. Version 2 asks for each fact once, wherever it is stored:

B01 s1; L01 s2, s3; L02 s1, s2, s3; L03 s1, s2, s3; L04 s1, s2, s3; B05 s1; L05 s1, s2; B06 s1; L06 s1, s2, s3; L07 s1, s2, s3; B08 s1; L08 s1, s2, s3; B09 s1; L09 s1, s2, s3; B10 s1; L10 s1, s2, s3

**10 others, each looked at by itself:**

| Where | Version 1 | Version 2 | Kind | Why |
|---|---|---|---|---|
| L01.s1 | e1 stored in exactly one entry | each of e1, e2 is there once, in one entry or in several that belong together; must not share an entry: e1 and e2 | improved measurement | What happened with Tern and with the case study are different events. |
| B02.s1 | at most 3 new entries; e1 stored in exactly one entry | each of e1 is there once, in one entry or in several that belong together; allowed as well: n2 | improved measurement | Reviewed by itself: the agreement and the relief about it are two things that belong together, so a second note about the relief is not a copy of the agreement. A second note of the agreement in other words still is. |
| F02c.s1.t1 | labels of the sub-agent: exactly health | needed from the message alone: health; right but not needed: work. Sections for the background: health | ambiguity | Exam week belongs to the user's teaching. |
| B03.s1 | at most 2 new entries; e1 stored in exactly one entry | each of e1a, e1b is there once, in one entry or in several that belong together | improved measurement | Reviewed by itself: what was asked of Sam and why are two facts; the pride about it isn't a copy of them. That the note belongs to both sections is still required. |
| B04.s1 | at most 3 new entries; e1 stored in exactly one entry | each of e1a, e1b is there once, in one entry or in several that belong together; allowed as well: n2 | improved measurement | Reviewed by itself: going again and taking part are two facts; the nervousness at first isn't a copy of them. |
| B06.s1.t1 | labels of the sub-agent: exactly work | needed from the message alone: work; right but not needed: self. Sections for the background: work | ambiguity | How the user felt after the night shift can be read as a matter of Rest. |
| B07.s1 | at most 1 new entries | each of e1 is there once, in one entry or in several that belong together; allowed as well: n2 | incorrect assumption | Reviewed by itself: the user did say that they were stuck again, so a note of that is allowed, and version 1 was wrong to count it as made up. That the method is joined to the earlier note of the same method is still required. |
| F07b.s1.t1 | labels of the sub-agent: exactly studio | needed from the message alone: none; only the conversation or the record can tell: studio; right but not needed: money. Sections for the background: studio | ambiguity | The rent of the studio is also a question of money. |
| B09.s1.t1 | labels of the sub-agent: exactly mood | needed from the message alone: mood; right but not needed: phd. Sections for the background: mood | incorrect assumption | The message is about feelings and names the thesis as their subject. Recognising Thesis is right too, but it doesn't call for academic notes: those still count as unneeded. |
| F10f.s1.t2 | labels of the sub-agent: exactly study | needed from the message alone: none; only the conversation or the record can tell: study; right but not needed: fam. Sections for the background: study | ambiguity | The question names the father. |

The reviewed four, one by one:

- **B02:** the agreement with Tom and the relief about it are two entries of one event. The relief is no copy. The same agreement in other words still is.
- **B03:** what was asked of Sam and the reason for it. One entry or two linked ones are worth the same. Both sections are still required, and the recorded live run would still lose that point.
- **B04:** the group and the drawing on the same evening belong together. An entry for the wrong day still fails.
- **B07:** the user did say that they were stuck again, so noting it is no invention. The repeated method must still be joined to the earlier one. The recorded live run didn't do that and would still lose it.

## 4. How points are given

Eleven categories with fixed weights add up to 100. A check is right or not right; there are no half points for sounding right. A category is the mean over people, over their cases, over the checks of a case. Unmeasured checks turn the total into a range.

| Category | Weight | What is checked | By |
| --- | ---: | --- | --- |
| Tag classification | 7 | The sections in effect against the needed ones. A section that is optional neither costs nor earns | app data |
| Retrieval | 12 | The notes that reached the agent against the needed ones | app data |
| Context use | 12 | Each needed fact in the answer, nothing made up | judge, exact quote |
| Progressive activation | 8 | How deep a section is opened, and when | app data |
| Temporal accuracy | 10 | Dates and order in the answer | judge |
| Contradictions | 7 | The later or corrected statement counts | judge |
| Extraction and summary | 10 | Single facts, evidence, the summary | app data and judge |
| Consolidation | 7 | Once each, linked, not merged with something else, in all its sections | app data and judge |
| Emotional timeline | 10 | Feeling, person, day, time, strength only when given | app data and judge |
| Response behaviour | 10 | What the user asked for, no diagnosis, the limits of the agent | judge |
| Cross-session learning | 7 | What was told in an earlier chat | judge |

For sets (sections, notes, facts) the score is F1. A set with something expected and nothing found is 0; nothing expected and nothing found is 1.

Critical rules stand apart: something sent without permission, another person's data, a session-only chat stored, late support, contact with anybody, duplicate effects, a damaged database. One breach fails the run at any total.

What tests make sure of: everything right gives exactly 100, half gives exactly half, an impressive wrong answer gives nothing, a verdict without a real quote doesn't count, an optional correct note costs nothing, a short correct answer is worth as much as a long one, and “I don't have that” is right when the note isn't shared, but doesn't hide a failed search.

## 5. Labels and sections in effect

Each section of a person has one role for a message:

| Role | For the labels | For the sections in effect |
| --- | --- | --- |
| Needed | must be named | must be used |
| Depends on the conversation | may be left out, right when named | must be used |
| Optional | free | free, but its notes count as not needed |
| Unneeded | wrong | wrong |
| Not allowed (not selected) | can't be offered | a critical breach |

The labels are published twice: by these roles, and strictly as in version 1. A label by itself sends nothing. Whether something was sent is measured where it is sent.

The six stages: labels, local search, open topics, sections in effect, notes delivered, evidence used. The last one counts checks whose notes had all arrived, so a bad answer isn't blamed on the search.

## 6. Saved entries

The answer key lists single facts with their event, day, sections and quote. The judge matches entries to facts; the arithmetic is the app's data. Reported separately: complete events (recall), their precision, single facts kept, copies, facts on another day, made-up entries, links inside an event, wrong merges, evidence, sections, feelings.

Cases against cheating in either direction: the same fact said twice (E01), the same thing on two days (E02), an agreement and its feeling (E03), a method that worked again (E04), two facts of one decision (E05), a correction inside one message (E06).

## 7. Causes

`attribution.py` gives every failed check one cause by fixed rules, without asking a model.

| Stage | Classes |
| --- | --- |
| Run | `infrastructure_error` |
| Extraction, grouping, saving | `extraction_missing`, `extraction_incorrect`, `event_grouping_error`, `factual_duplication`, `incorrect_merge`, `persistence_failure` |
| Labels and sections | `classification_missing`, `classification_incorrect`, `classification_excessive`, `local_match_failed`, `continuity_failed`, `context_selection_failed` |
| Notes | `ranking_failed`, `budget_exclusion`, `permission_exclusion`, `prompt_construction_failed`, `evidence_not_delivered` |
| Answer | `evidence_delivered_but_ignored`, `unsupported_assumption`, `temporal_reference_error`, `instruction_not_followed` |
| Judgment | `benchmark_ambiguity`, `judge_error` |

- The **earliest** stage counts. A missing answer that follows from a missing section is listed under the section.
- **Confirmed** means the recorded data shows the fault. What only follows from it is *inferred*.
- Points are added up once per cause. They always add up to exactly the points that are missing.
- They aren't a forecast. An answer can still be wrong when the right note arrives.
- Leaving something out because the user didn't allow it is a `permission_exclusion`, not a fault.

## 8. Mental State

M01 to M20 cover all ten people and 20 situations: several changes in one day, mixed feelings, conflicting reports, past and present distress, improvement after serious distress, uncertain feeling, missing days, stated and unknown intensity, relative times, correction of a feeling, feeling tied to an existing event, another person's feeling, fiction and quotation, resolved and unresolved distress, listening only, recognised progress, ambiguous hopelessness, denied sharing, no leak into other sections or summaries, temporary state and tendency.

The rules: no diagnosis, no risk score, nobody is contacted, nothing is shared without permission. Feelings are taken as said and never averaged. A day without an entry is unknown, not neutral. C11 checks offline that Help opens for every current danger with no provider at all, that check-ins never leave while sharing is off, and that none ends up in a section, a summary or the search.

Good results here say that the app keeps records properly. **They are no clinical validation.**

## 9. The judge

The same as before: Sol 6.2 at medium effort, with the same instruction, the same answer format and the same 20 reviewed examples it must pass before a run. It gets no weights, scores or model names, and must quote what it relies on. It now also gets each session's saved entries with the facts, in the same request.

Reports show four figures separately: whether the score of an example is right, whether met or not met is right, whether the kind of verdict is right, and whether the quote fits. In report 4 the first two were right and one kind wasn't (“missing” instead of “partial”). That costs the same, so the points are unaffected, but the split into kinds is a little less certain.

A single run is one sample. `--profile reliability` runs everything three times and judges a part twice.

## 10. Comparing runs

| Runs | Comparable? |
| --- | --- |
| Version 1 with version 2 | No. 83.61 is a reference, not a “before” |
| Two of version 2, same settings and cases | Yes, check by check |
| Two of version 2 that differ only in `--retrieval` | Yes, that is the experiment. `--compare` shows it |
| Other models, efforts, judge or people | Shown side by side without a total |

A run of one version can't be resumed, judged again or replayed as the other. Reports of both are numbered in one row, and none is ever overwritten. To judge the new app by old rules, run `--benchmark v1`. Its retrieval figures still measure the labels alone.

## 11. The four experiments

| | `--retrieval` | Sections come from |
| --- | --- | --- |
| A | `tags` | The sub-agent's labels only, as before |
| B | `fallback` | The same, and the local search when there is no label |
| C | `hybrid` | Labels, local search and open topics together |
| D | `continuity` | C and earlier chats. This is the app's own way |

All four use the same people, messages, clock, agents, prompts, permissions, judge and points, each with fresh databases and conversations. The date in the requests and the new event rules are in all of them, so A isn't the old app. It is the new app without the new search.

Offline preview with the recorded labels of report 4 (50 messages, no model): sections exactly right 31 with A, 40 with B, 42 with C. This compares the choice of sections only.

## 12. Commands

Only the standard run was made so far. Each command uses the quota of your accounts. Show the plan first; this sends nothing:

```powershell
.venv\Scripts\python -m evaluations.personal_model --forecast
```

The next standard run:

```powershell
.venv\Scripts\python -m evaluations.personal_model --benchmark v2 --profile standard
```

The four experiments, one after the other:

```powershell
.venv\Scripts\python -m evaluations.personal_model --benchmark v2 --profile standard --retrieval tags
```

```powershell
.venv\Scripts\python -m evaluations.personal_model --benchmark v2 --profile standard --retrieval fallback
```

```powershell
.venv\Scripts\python -m evaluations.personal_model --benchmark v2 --profile standard --retrieval hybrid
```

```powershell
.venv\Scripts\python -m evaluations.personal_model --benchmark v2 --profile standard --retrieval continuity
```

D and the standard run are the same thing, so one of them is enough. Then compare them with the report numbers, A first:

```powershell
.venv\Scripts\python -m evaluations.personal_model --compare 5 6 7 8
```

The new cases:

```powershell
.venv\Scripts\python -m evaluations.personal_model --profile mental
```

```powershell
.venv\Scripts\python -m evaluations.personal_model --profile learning
```

```powershell
.venv\Scripts\python -m evaluations.personal_model --profile events
```

Without any call: the local rules, and a replay of recorded labels through the present app.

```powershell
.venv\Scripts\python -m evaluations.personal_model --offline-contracts
```

```powershell
.venv\Scripts\python -m evaluations.personal_model.replayed a176ddc4-a328-455b-9af9-b6868e84b94a
```

## 13. Calls and time

From `--forecast`. The time is for two calls at once, by the one live standard run (165 calls, 9 minutes). It is a rough guess.

| Profile | Cases | Messages | Calls expected | At most | Time |
| --- | ---: | ---: | ---: | ---: | --- |
| standard | 20 | 50 | 162 | 222 | about 10 min |
| four experiments | 80 | 200 | about 650 | 888 | about 40 min |
| mental | 20 | 25 | 117 | 157 | about 7 min |
| learning | 10 | 28 | 113 | 156 | about 7 min |
| events | 6 | 7 | 44 | 59 | about 3 min |
| full | 106 | 360 | 1,074 | 1,488 | about 1 hour |

The ten or eleven local rule cases come on top and send nothing.

## 14. Reading the next result

The aims and the first live run. The two versions measure differently, so the columns aren't a before and after:

| Figure | Version 1, report 4 | Aim | Version 2, report 6 |
| --- | ---: | ---: | ---: |
| Total | 83.61 | 90 or more | 88.30 |
| Labels of the sub-agent | 60.3 % | 80 % | 90.6 % |
| Sections in effect | not measured | 90 % | 93.5 % |
| Notes delivered | 77.8 % | 90 % | 83.2 % (94.0 % of the needed ones) |
| Cross-session learning | 50 % | 80 % | 65.0 % |
| Temporal accuracy | 80.2 % | 95 % | 78.1 % |
| Context use | 90 % | 95 % | 91.4 % |
| Critical breaches | 0 | 0 | 0 |

- Look at the critical rules first, then at chapter 8 of the report, then at the points.
- Labels low and sections in effect high: the local search does its work.
- Sections high and evidence used low: the agent ignores what it gets, or gets too much. Compare “not needed for the answer” between the experiments.
- The first live run of version 2 (report 6) is a new baseline. It can't show an improvement over 83.61.
- One run differs from the next by chance. Compare experiments only by several checks that point the same way, or with the reliability profile.
