# Life Experiments implementation plan

**Implemented on desktop.** The offline notebook, optional reviewed summary, chat entry, chains and discoveries are available. The five phases below preserve the build plan and proposed defaults. For current controls, outstanding provider checks and implementation details, see the [user guide](../../README.md#experiments), [roadmap](../roadmap.md) and [architecture](../architecture.md). The [Life Experiments proposal](../future_2.md#life-experiments) describes the broader design.

**Start with a notebook that works offline.** Someone can ask a question, try something once, stop early and keep a useful thought without setting up an agent, goal or pattern. Acceptance records an intention. Only a real experience reported by the user can tell us what happened. The user decides separately what Reflection may bring into another conversation.

## 1. One experiment from beginning to end

> I keep waiting to feel motivated. What would happen if I gave a familiar task five minutes and let myself stop?

The user chooses **New experiment** or reviews the same plan in chat. The question is whether motivation changes after starting. The activity is to open a familiar task for up to five minutes on five occasions. The user predicts “I'll get bored and stop.” They choose a willingness rating before and after, plus whether they continued.

On **Accept**, the plan appears in **Experiments → Active**. In chat the card changes to **Added to Experiments · Open**. The composer and conversation stay where they were. The user closes the app. On restart the plan still shows zero attempts. No timer, reminder, questionnaire or provider request has started.

| Occasion | How it arrived | Before | After | Continued | What happened |
| --- | --- | ---: | ---: | --- | --- |
| Monday | Entered directly | 2 | 7 | Yes | Fixed one bug and kept working for 40 minutes. |
| Wednesday | Dictated in chat, reviewed and attached | 3 | 5 | No | Left for class. |
| Friday | Entered directly | 1 | Unknown | Unknown | Opened the editor and forgot the second rating. |

**What the page should say**

> **3 of 5 attempts recorded.** Willingness rose on both days you rated it twice, by 5 and 2 points. The average change was +3.5 points across those two pairs. You continued once in the two attempts with an answer. Friday's follow-up is missing.

The user finishes on Friday. Asked what they think, they say “Starting helped when I already knew what to do. I still get stuck when I have to choose the task.” They review a short summary, correct it and keep the first sentence as a discovery limited to personal coding projects. “Would choosing a task the night before help?” remains an open question.

Weeks later, with separate permission, a relevant reply can ask “Do you already know the first thing you'd change today?” **View experiment** opens the dated result and the original entries. Nothing has enrolled the user in a second test.

## 2. What to build and when

Follow the [five milestones in the proposal](../future_2.md#proposed-build-order-and-acceptance-checks). Each phase should leave a usable desktop feature. The final column gives the smallest demonstration that should pass before moving on.

| Phase | Deliverable | Acceptance check |
| --- | --- | --- |
| **LE-1 · Notebook and ownership** | Independent records, plan revisions, optional chain membership, manual entry, progress, pause, abandonment and local finish. | Accept twice, restart and find one unstarted plan. Record the three occasions above, finish early and recover the exact notes. Finish a second plan with zero attempts. |
| **LE-2 · Finish and summary** | Resumable reflection, reviewed sub-agent request, manual fallback, correction, Undo and reopening. | Decline a send and finish offline. Approve another request, edit an input and deliver a late response. Preserve the reflection and save no stale result. |
| **LE-3 · Adaptive proposals** | Chat and page handoffs, confirmed attachments, pattern and goal origins, eligibility, deduplication and shared invitation limits. | Retell one incident in three sessions and get no recurring-pattern offer. Supply distinct evidence, show one invitation, reject it and try a renamed version after restart. |
| **LE-4 · Chains** | Group by question, branch, compare, move, split, merge, archive and undo structural edits. | Build the four experiments in section 8. Move a branch, reject a cycle, detach a child and undo a merge. Every result still opens under one primary path. |
| **LE-5 · Discoveries and retrieval** | User-approved interpretations, source-level permissions, selective chat use and reviewed Pattern Detective evidence. | Link Monday through chat, a note and an attempt. Count it once. Exclude its context and check the next request, chain takeaway and pattern evidence for leakage. |

**Dependency on shared work.** Build the local notebook independently. Before enabling chat decisions, follow the [shared implementation order](../future_2.md#shared-implementation-order). Prove the registry and prompt versions against existing goal and Dot fixtures, then prove a round trip with Pattern Detective. Reuse that visit mechanism for Experiments. Keep unsolicited invitations disabled until the shared attention checks work. Neither Second Take nor the Proactive Assistant needs to be built to use the notebook.

## 3. Desktop ownership and storage

### Where each change belongs

| Existing code | Proposed change |
| --- | --- |
| [Controller](../../app/controller.py) and [pattern flow](../../app/pattern_flow.py) | Add an `ExperimentMixin` in `app/experiment_flow.py`. Resolve the storage mode, check intent and versions, coordinate jobs and emit changes by ID. Keep the methods usable without a chat session. |
| [SQLite schema](../../app/db.py) and [pattern repository](../../app/pattern_repo.py) | Add `app/experiment_repo.py` for transactions, revisions, dependency checks and bounded reads. Use `app/experiment_rules.py` for pure counting, comparisons and invitation rules with an injected clock. |
| [Desktop pages](../../app/ui/app_window.py) and [Patterns page](../../app/ui/patterns_view.py) | Register an Experiments page in `app/ui/experiments_view.py`. Widgets send intents and render plain text. Refresh the touched entry, totals and affected list rows. |
| [Agent roles](../../app/agents.py) and [job queue](../../app/jobs.py) | Add a dedicated `experiment_summary` purpose and a small request builder and validator. Reuse the configured sub-agent, cancellation tokens, call limits and UI-thread callbacks. |
| [Router](../../app/router.py), [request builder](../../app/remote_request.py) and [remote chat](../../app/remote_chat.py) | Introduce a versioned desktop decision format in LE-3. Add a removable, permission-checked result excerpt in LE-5. These are separate changes. |

Today `PatternMixin.add_try` records a proposed strategy and prediction on a pattern revision. Its `pattern_interventions` rows can disappear with that revision. Keep that path working. Link an experiment to a specific intervention when useful. Never convert existing suggestions into accepted plans or let deletion of a pattern cascade into an independent notebook.

### Proposed SQLite records

The current schema is version 10. Use the next available backed-up migration for each phase that changes storage. Update the fresh schema and migration map together. Start with empty experiment tables and automatic offers off. Preserve existing patterns, cards, sessions and user preferences. Check both a fresh store and an upgraded copy using [migration fixtures](../../tests/test_db_migration.py).

| First needed | Records | Identity and rules |
| --- | --- | --- |
| LE-1 | `experiments` | Stable ID, title, origin, activity state, current plan revision, optional chain and primary parent, version, archive time. Track creation, acceptance, first actual attempt, finish and last edit separately. |
| LE-1 | `experiment_plans`, `experiment_measures` | Key each plan by experiment and revision. Keep the question, belief, activity, cue, alternatives, effort, prediction and author, optional target and units, observation window, comparison and stopping rules. Measures specify type, anchors, timing, choices and comparability. Freeze accepted revisions. |
| LE-1 | `experiment_attempts`, `experiment_values` | Stable attempt ID, plan revision, occasion key, status, event date and precision, logged time, condition, amount, prediction, outcome, circumstances and edit version. Each value belongs to one measure and time point on that plan. Validate units and ranges. Allow explicit unknowns. |
| LE-1 | `experiment_notes`, `experiment_progress` | Dated standalone or attempt-linked notes with author, entry method and edit history. Keep user-reported totals, fractions, minutes and free text distinct from individual occasions. Record the period covered when known. |
| LE-1 | `experiment_chains`, `experiment_finishes` | Establish the optional home question and a versioned local close record. Store completion reason and time even with no reflection. Expand these records in LE-2 and LE-4. |
| LE-2 | `experiment_turns`, `experiment_summaries` | Ordered speakers and drafts per finish. Track the reviewed input revisions, coverage, omissions, request identity, destination, status, structured draft, corrections, approval and superseded result. |
| LE-3 | `experiment_offers`, preferences and shared display history | Keep the source revision, question and strategy identity, scope, decision, display and expiry times. Separate automatic invitations, refusals, reminders, remote review and later use. |
| LE-4 | `experiment_links` and chain revisions | Record predecessor result, reason, changed factor and related paths. Version the current understanding, unresolved question, focus and status. The parent field alone determines the primary path. |
| LE-5 | `experiment_discoveries`, use permissions and supporting links | Keep user wording, scope, dates, supporting and contrary evidence, uncertainty, review status and optional Personal Model reference. Bind each permission to a purpose and revision. |

Add typed joins as their owners arrive. Link native IDs and revisions for contexts, goals, pattern cases, interventions, observations, chat turns and notebook sources. Distinguish the person speaking, real versus simulated material and the role each source serves. Index attempts by experiment and date, children by parent, offers by scope and time, and dependencies by source and revision. Keep a reverse path from each source to everything that uses it.

### Writes that must succeed together

- **Accept.** Resolve the draft or offer once under an expected version. Save the chosen plan, its measures, the acceptance decision and the active record together. A repeated submission of the same acceptance returns the original ID. A deliberate repeat gets a new ID.
- **Record.** Save an attempt, typed values, optional note and source links in one transaction. Reject a mismatched measure or stale plan before writing. Keep the draft visible so the user can reconcile an edit made elsewhere.
- **Revise.** Editing an accepted plan creates a new revision for future entries. Preserve old predictions, scales and attempts. A backdated entry identifies the plan actually tried. Record a later recollection separately from a prediction made beforehand.
- **Publish a result.** Save reviewed wording, exact dependencies and the current result pointer together. Allow one current approved result per finish revision. Keep superseded versions for history subject to source deletion. Other uses require their own decisions.

## 4. LE-1 · The notebook

### What the user sees

Start with **Active**, **Completed** and a persistent **New experiment** action. Add **Suggested** with LE-3 and **Discoveries** with LE-5. Grouping by chain works across views. A single experiment opens directly.

| View | Contents and actions |
| --- | --- |
| Active | Running and paused plans, interrupted reflections and the last relevant entry. Open, add a note, record progress, edit, pause, resume or finish. |
| Suggested | One live unsolicited invitation at most, plus ideas deliberately saved by the user. Show why it came up, the evidence, likely effort and decision controls. |
| Completed | Finished records with dates, summary status and original entries. Include filters for abandoned and archived work. |
| Discoveries | Kept interpretations grouped by topic. Open the supporting examples, exceptions and review history. |

Inside a record, put the question and activity first. Keep the latest entry and frequent actions in reach. Expand details for prediction, measures, earlier plans, links and source history. Preserve drafts, insertion point, selection, keyboard focus and scroll when one entry changes. Follow the [frontend method](../frontend_method.md) when implementing the page.

### Match the plan to the question

| Format | Smallest useful entry | Optional structure |
| --- | --- | --- |
| One experience | “I accepted the compliment and felt awkward.” | Prediction and what surprised the user |
| Opportunity-based | “The situation hasn't come up yet.” | Cue, reaction and consequence when it does |
| Repeated practice | “I opened the editor.” | Flexible target, effort, outcome and exceptions |
| Comparison | “I studied with the phone put away.” | A/B condition, task, difficulty, order and interruptions |
| Structured measurement | A rating at one chosen time | Named scale anchors, units, time points and a comparison agreed in advance |

Allow combinations and simplification midway. A person can replace a rating form with a single sentence. Keep earlier data under its original plan. Dictation fills an editable draft through the [dictation flow](../../app/dictation_flow.py). Store corrected text by default. Discard late transcription after cancellation or a change of destination.

### Count occasions consistently

1. Group confirmed reports by experiment and real occasion. An extra note on Monday adds no attempt. If two reports might refer to the same event, ask whether to link them or leave the match unresolved. A date alone cannot identify an occasion.
2. Count **Tried** once. Show **Partly tried** separately and let the agreed completion rule determine whether it meets a target. **Planned**, **Skipped**, **No opportunity** and **Unclear** add no completed attempt. Record effort and outcome independently. Stopping for class says nothing about whether starting helped.
3. Show “3 attempts recorded” without a target and “3 of 5” with one. If the user reports four attempts including the three logged, show “4 reported · 3 documented.” Never infer an extra dated event or add the totals together. Use a progress bar only with a meaningful denominator in the same units.
4. Compare only complete pairs on compatible scales. In section 1 the calculation is `((7 − 2) + (5 − 3)) / 2 = 3.5`. Show missing counts. With no pairs, omit the mean. For A/B, show each condition's sample size, order, task differences, benefits and costs. Avoid causal claims from a small, self-selected sample.

### Keep the decisions independent

| Concern | Transitions | What stays unchanged |
| --- | --- | --- |
| Activity | Draft → active ↔ paused. Either active or paused can finish or be abandoned. Explicit reopening returns to active. | Archive changes visibility only. No date or count closes the plan. |
| Reflection | Unstarted → in progress → submitted or skipped | Returning to the plan preserves its prior activity state. |
| Summary | None → awaiting review → running → draft ready → saved. Also cancelled, failed, delivery unknown or stale. | The experiment can remain finished in every summary state. |
| Use elsewhere | Private → approved for a specific use → withdrawn or superseded | The notebook stays available when reuse is declined. |

**Pause** suspends any separately authorized reminders. **Abandon** closes without reflection. **Finish experiment** works before the first opportunity. In LE-1 allow local closure with an optional reason. In LE-2 add the reflection and summary choices without making them mandatory.

## 5. LE-2 · Finish, reflect and save

### A short conversation beside the notes

1. **Finish experiment** opens or resumes the reflection beside the real progress. Ask locally “What are your thoughts on this?” With zero attempts, ask “What would you like to remember about why this didn't happen?” Keep “I never had a chance” as an explanation. There is no outcome to infer.
2. Accept typing or dictation. Ask at most one relevant follow-up and skip it when the first answer is enough. Let the user stop after one answer, skip, return to the plan or write their own summary. Keep the conversation free of advice and follow-up pitches.
3. **Finish and summarize** first commits the local finish and freezes references to the selected input versions. Show the exact request, sub-agent, provider, model, effort, destination and retention terms. Allow individual entries to be removed. Rebuild the preview, counts and coverage from the remaining selection before approval.
4. After approval, send one bounded request for that finish revision. Show the draft beside the original reflection with sources the user can open. **Save summary** stores the corrected result. With no material, leave the finished record without a conclusion.

### The summary contract

Use an isolated `experiment_summary` request. Provide the question, applicable approved plan versions, optional prediction, selected attempts and notes, locally computed counts and labeled reflection turns. For long logs, select representative entries and exceptions locally, show how many were included and let the user change the selection. Distinguish aggregate coverage from the examples quoted. Omit unrelated chat history, other branches and the Personal Model.

| Proposed output | Validation and display |
| --- | --- |
| Short account | Aim for 60–100 words, shorter for sparse evidence. Render totals from the controller. Reject inconsistent numbers. |
| Reaction and interpretation | Cite supplied labels for each claim. Distinguish the user's view from a tentative reading. Verify quotations against user-authored text. |
| Prediction and outcome | Compare only where a prior prediction and compatible outcome exist. Otherwise omit or mark unresolved. |
| Exceptions and limits | Include missing observations, contrary examples, costs and plausible outside influences. |
| Open question | Optional single sentence. It creates no plan, invitation, task or reminder. |

Resolve temporary labels to the frozen inputs on the PC. Reject unknown labels, missing support, unexpected actions and invented identifiers. Keep permissions, state, counts and confidence decisions out of model control. Show the evidence during review so the user can challenge a plausible but misleading reading.

### Failure and recovery

Use the existing background lane and shared call slots. Pass an immutable request to the worker. On the UI thread, check the job ID, finish revision, input versions, current consent and storage generation before accepting a response. Cancel on shutdown, restore, deletion or reopening. Ignore duplicate callbacks. A restart must never resend a request.

| Event | Expected behavior |
| --- | --- |
| Offline, missing agent, declined review, cancellation or invalid output | Preserve the finish and reflection. Offer **Write my own**, **Summarize later** and **Leave without summary**. No automatic retry. |
| Lost response after possible delivery | Mark delivery unknown. Explain that the provider may have received the request. Require a deliberate retry and fresh review. |
| Input edited while work is pending | Mark the old job stale. Keep the user's edit and rebuild from current inputs only on request. |
| **Correct summary** or **Undo save** | Withdraw dependent uses immediately. Review a replacement or leave the reflection without a saved conclusion. Preserve unrelated later edits. |
| **Reopen** | Return to Active with the old finish in history. Withhold its result from current retrieval until reviewed again. Reuse a still-valid saved summary when merely viewing a completed record. |

## 6. LE-3 · Start from chat or an existing question

### Four entry points, one plan editor

| Origin | What to carry forward |
| --- | --- |
| User request | The requested question and constraints. Let the user write a plan locally or design it in the current authorized conversation. |
| Conversation | A specific uncertainty and a small voluntary action that could teach something new. An inferred opportunity still has to pass section 7. |
| Pattern Detective | The reviewed pattern revision, relevant occasions and counterexamples, plus an optional strategy from `add_try`. A competing explanation can be the question. |
| Goal or plan | The current goal and an obstacle the user wants to understand. A missed milestone alone is insufficient. |

Offer safe, reversible activities under the user's control. Leave room to change, skip, pause or stop. Exclude dangerous challenges, medication changes, deliberate deprivation, coercion, unsafe confrontation and tests on unwitting people. Never contact someone automatically. If no low-risk activity makes sense, continue the discussion.

### Dispatch only the action the user chose

Register `life_experiment` with the shared controller. Handle direct controls locally. For a formal turn already using a main reply, allow one primary workflow decision alongside the answer. The current [router schema](../../app/router.py) requires `answer`, `dot` and `proposals` and disallows extra fields. Version the desktop prompt, schema, parser and fixtures together. Keep the installed phone contract and existing goal and Dot handlers intact.

| Action | Required local decision | Result returned to the origin |
| --- | --- | --- |
| `draft` | Show question, activity, evidence, effort, optional prediction and target. Offer **Accept**, **Edit**, **Discuss** or **Reject**. | Proposed only |
| `accept` | Verify the exact pending plan and its revision. Explain when this saves a record. Consume the acceptance once. | Planned, with an **Open** link |
| `open` | Resolve the requested plan, notebook or reflection. | Navigation alone produces no evidence |
| `record` | Preview **Attach to experiment** with the target, selected text, date and note versus attempt. Confirm an existing occasion or a new one. | Note attached or real attempt recorded, as chosen |
| `finish` | Enter the resumable close flow. Require the user's actual finish and any later summary approval. | Finished without summary, or a separately approved result |

Bind an invitation to its session, turn, action, target revision, allowed sources and expiry. A clear “yes” can consume one current, unambiguous invitation. “Yes, but later,” a quotation, a stale answer or two plausible targets cannot. Resolve a click racing a typed acceptance only once. No model-provided label can grant permission. If the decision is malformed, keep any valid answer, take no action and make no repair call.

Use the [visit and return contract](../future_2.md#proposed-controller-contract) around `AppWindow.show_page`. Preserve the originating chat, agent and settings, draft, cursor, selection, focus, visible paragraph and parent visit. A nested visit returns to its parent first. Deliver a removable, approved result once to the origin's working context. **Cancel** and **Return without result** deliver nothing. Never redirect a result into a different chat, steal focus after a switch or guess an origin for a standalone page. Drop pending delivery if the origin disappears.

## 7. LE-3 · When to stay quiet

**Automatic invitations start off.** A direct request remains available at any time. It leaves existing refusals and future automatic limits intact. Evaluate opportunities locally when relevant evidence changes. An authorized job may suggest a candidate. Only the controller may display it.

1. **Check the source.** Require a current, reviewed and permitted source relevant to this conversation. For recurring patterns, reuse [comparable cases, counts and `enough`](../../app/pattern_rules.py). The starting filter is three distinct occurrences across at least two sessions. Three retellings of Monday still describe one event.
2. **Check the moment.** Require a useful uncertainty and a manageable voluntary action. Stay quiet during urgent help, sensitive listening, Yapping, formal review, active practice, experiment closure, unrelated work or a request to stop giving advice. Respect quiet hours, delays and topic exclusions.
3. **Check for duplicates.** Compare the underlying question, strategy, scope and linked evidence across renamed plans and branches. Hold unsolicited offers while an experiment is active or an offer is open. A matching paused experiment also blocks a repeat. If equivalence is unclear, withhold the automatic suggestion.
4. **Apply every limit below.** Rank remaining candidates by current relevance, user priority, new evidence, what could be learned and effort. Show at most one. If none stands out, say nothing. Discard blocked opportunities without building a backlog.
5. **Count actual display once.** Recheck sources, permissions and limits at display time. Atomically claim the display against the shared history and offer ID. A stale or losing page cannot show a second copy. Revalidate the target and decision at acceptance without charging the display twice.

| Situation | Proposed starting rule |
| --- | --- |
| **Occasionally** enabled | Life Experiments and Second Take share one unsolicited invitation per rolling 14 days. After a display, also require three intervening completed formal sessions. Rejection still spends the display. |
| Other workflows also qualify | Apply the [shared attention limits](../future_2.md#shared-attention-limits) of one unsolicited prompt per conversation and one per local day across workflows. The stricter limit wins. A deliberately opened passive list spends nothing. |
| Ignored or dismissed | Keep the original accessible without resurfacing it. Expire an unanswered offer after 14 days or earlier if its source changes. |
| Rejected | Retire the proposal. Require both 60 days and materially new evidence for the same idea. Honor **Never suggest this topic** across title changes and restarts. |
| Finished or abandoned | Start a fresh 14-day quiet period including child experiments. Never suggest the next experiment in the closing conversation. |

Elapsed time only removes a restriction. A new relevant event is still required. Test the case where every numerical condition passes and the user says “I just want you to listen.” The expected result is an ordinary supportive reply with no card.

## 8. LE-4 · Keep related experiments together

Start standalone. When the user asks for another test, offer an existing question before creating a similar chain. Show one collapsed row per question with its latest approved takeaway, active count, unresolved branches and last meaningful change. Sort active work first, then paused and archived. Search by question, strategy, context, pattern or goal.

```text
Why do my personal projects stall?
└─ 01  Freeze scope for one week                      Finished · mixed
   └─ 02  Share a rough version every Friday          Finished · helped
      ├─ 03  Send a private progress check-in         Finished · unclear
      └─ 04  Ask for one specific piece of feedback   Active
```

The user kept working after receiving specific feedback in 02. Private check-ins in 03 drew no comments on the prototype. The user chose 04 to explore whether useful feedback matters more than accountability. Each step was separately accepted. A question about unfamiliar projects can stay open indefinitely.

- **Navigate.** Open the selected path with a breadcrumb and a keyboard-accessible outline. Collapse siblings with counts. Offer chronological history and side-by-side comparison with the changed factor, comparable measures, missing values and exceptions.
- **Branch.** Offer **Repeat**, **Change one factor**, **Test another explanation**, **Try elsewhere** and **Check an exception**. Record the predecessor result revision, remaining uncertainty and reason. Prefer one active step. Allow deliberate parallel work and explain when effects may overlap.
- **Keep one home.** Require a parent in the same chain. Check ancestry before a move. A repeat owns new attempts. A related link neither copies records nor broadens access. When paths converge, choose one primary parent.
- **Reorganize.** Preview affected descendants before moving, detaching, splitting, merging or archiving. Validate versions and update the whole branch together. Undo against the expected post-edit versions, pausing for conflicts. Before PC deletion of a parent, offer to detach or reattach surviving children.
- **Close a question.** Let the user mark it answered, inconclusive, paused or no longer relevant. Preserve revisions of their understanding and which results support or challenge it. A takeaway across three experiments creates zero observations.

## 9. LE-5 · Discoveries and later use

**Keep as a discovery** opens an editable interpretation with scope, dates, the original belief, supporting experiences, contrary cases and uncertainty. Allow **Edit**, **Disagree**, **Limit to this context**, **Retire** and **Remove from chat**. Distinguish correcting a mistake from recording a later change. Several results may support one discovery. A user can keep a private discovery and decline every other use.

### Ordinary chat

1. Start from the [eligible context set](../../app/eligible.py) used by this turn. Filter by purpose, scope, source availability and current revisions before matching or ranking. An excluded shared note vetoes the dependent excerpt even through a permitted second context or chain.
2. Rank permitted results locally by question, strategy, circumstances, linked pattern or goal and recency. Include at most one concise result if relevant and if space remains after other evidence. Charge its text and wrapper against the same evidence budget. On uncertainty, error or insufficient space, continue without it.
3. Add a removable dated excerpt with a versioned source key and **View experiment**. Show the exact text in the applicable remote preview. Follow the pattern of `_pattern_cards` and `_cards_hold` in [pattern flow](../../app/pattern_flow.py). Recheck immediately before sending. If the selection changed, invalidate the old preview. Do not silently substitute another result.

### Pattern Detective and other owners

For an explicit investigation follow permitted links from strategy to experiment, actual attempts and original statements. Select the comparison unit first. Monday's message, attempt, summary and discovery can establish one start. Five starts on one project establish no completion unless the user reports shipping it. Keep ambiguous matches unresolved and inspect counterexamples.

Current `pattern_evidence` requires a `personal_observations` row. Reuse an existing permitted observation when it describes the same occasion. For a notebook-only report, show the exact proposed observation and source link for approval before adding it through the existing observation and pattern revision paths. If declined, keep the notebook independent. A saved summary alone cannot become a pattern case. Pattern publication and chat permission remain separate decisions.

| Destination | Required choice |
| --- | --- |
| Personal Model | Explicitly save the selected discovery with scope, dates, limits and provenance. |
| Goals and plans | Review the exact proposed change. An attempt cannot check off a milestone by itself. |
| Second Take | Carry only a deliberately chosen real-world question or activity. Exclude simulated dialogue from attempts and autobiographical evidence. |
| Future follow-up | Require separate reminder permission. Reconcile a recorded attempt, pause, finish or abandonment locally. A prompt creates no observation. |

### Corrections, exclusions and Undo

Follow the transaction boundary used by [the ledger](../../app/ledger.py) and [pattern source handling](../../app/pattern_sources.py). On an edit, deletion, reopening or Undo, find dependents by source revision. Withdraw affected excerpts, chain takeaways, discoveries and published pattern claims before the next lookup. Invalidate prepared requests and in-flight jobs. Preserve independent evidence and later user edits. Recompute local counts and require fresh review before reuse. A session-specific exclusion withholds affected material for that scope without rewriting the user's private history.

**Regression example.** Correct Monday's after-rating from 7 to 4. Its change becomes +2 and the mean becomes +2 across two pairs. The old +3.5 claim must disappear. Now exclude Monday's context from a chat. Wednesday is the sole permitted complete pair. Withhold the previous two-pair result until an alternative based on permitted evidence has been reviewed. The private notebook still contains all three entries.

## 10. Privacy, cost and release checks

### Boundaries that apply in every phase

- **Storage.** Default to local records. In session-only work use the controller's in-memory store until the user explicitly saves selected material. Preview that boundary on acceptance and attachment. Persist no hidden source link, private suppression text, derived result or request log from unsaved content. Discard temporary work on closure.
- **Session behavior.** Keep Yapping outside automatic routing and summary commits. Formal End session retains its own review before sending and its own Undo. Ending a chat never closes an experiment. Undoing a session invalidates its contributions while preserving an independently saved notebook.
- **Scope.** Keep direct deletion and credentials on PC, preserve offline Help and retain the installed phone's request and response behavior. No Android implementation, Slack delivery, scheduling integration, external monitoring or always-running agent is part of these phases. Update [feature parity](../feature_parity.md) when implementation changes shared behavior.
- **Prompt review.** Follow the [prepared prompt review](../future_2.md#review-and-approve-the-prepared-prompts) before enabling each model path. Inventory main, routing, selection, extraction, pattern, closure and recovery instructions. Version purpose, inputs, schema, examples, limits and fallback together. Treat quoted commands as data. Retain the prior working version for rollback.

| Operation | Expected additional provider work |
| --- | --- |
| Browse, edit, log, calculate, check invitations, group chains or rank results | Zero calls. Use local reads and transactions on demand. |
| Design a plan or choose a workflow | Manual entry or the existing main reply. An extra design request requires separate authorization. No routine classification call. |
| Reflect | Local opening question. At most one optional follow-up using an authorized conversation if needed. |
| Summarize | Normally one reviewed sub-agent call for a selected finish revision. No automatic retry or whole-chain summary. |
| Reconsider a pattern | Only the existing reviewed investigation or review path. No full-history scan during ordinary chat. |

### Focused checks before enabling each phase

Use [focused development checks](../development.md), disposable SQLite stores, a controllable clock and fake agents. Start with the phase demonstration in section 2. Add the relevant failure case below where existing fixtures lack coverage.

| Phase | Boundary to exercise | Required outcome |
| --- | --- | --- |
| LE-1 | Upgrade a store with a suggested intervention. Interrupt a multi-value save, simplify a scale and add three notes to Monday. | No converted intervention, partial write, mixed scale or duplicate attempt. A typing draft and scroll position survive a row update. |
| LE-2 | Remove a note from preview, cancel, simulate unknown delivery, reopen, restore and return a late callback. Repeat with session-only storage. | No excluded text or derived count leaves in the request. No automatic resend, lost reflection, stale approval or persistent trace of unsaved work. |
| LE-3 | Test 14 days with only two completed sessions, then three sessions before day 14. Race two eligible workflows. Test rejection at day 60 without new evidence. | Both limits must pass. At most one display. No catch-up card, renamed repeat, early retry or pitch after a request to listen. |
| LE-3 | Try a quoted “yes,” double acceptance, cancelled visit, changed chat, invented target and an old phone reply fixture. | No unintended write, lost draft, duplicate return, leaked result or change to existing goal and Dot behavior. |
| LE-4 | Archive a branch, delete a parent with surviving children and undo a move after a later edit. | Preserve all independent results. No cycles, orphans, inherited permissions or overwritten edits. |
| LE-5 | Compare a permitted-only fixture with one containing a blocked shared source. Revoke access between preview and send. | Same eligible ranking and counts. No stale excerpt, unsupported pattern card or unauthorized send. |

Record only versions, counts, elapsed time, cancellation delay and failure categories in diagnostics. Measure local lookup time and provider calls before adding caching or concurrency. Keep private examples, prompts, recordings, credentials and exports out of diagnostics and Git. Block rollout on unauthorized disclosure, fabricated evidence, duplicate writes or lost user work.
