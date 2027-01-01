# Pattern Detective plan

**Implemented on desktop.** Reviewed pattern findings, the post-session review, investigations and local lookup of approved text are available. The phases below preserve the build plan. Examples are fictional, and proposed thresholds and timings should be checked against the code and recorded evaluations. [User guide](../../README.md#patterns) · [Architecture](../architecture.md) · [Benchmark](../deep_testing/pattern_detective.md)

**Spend the time after End session.** Check the whole permitted pattern collection, revisit the evidence, look for exceptions, evaluate consequences and prepare a small version of each usable finding. During chat, answer just two questions locally. Does a reviewed pattern fit this moment? Would sharing it help with what the user asked?

## 1. What a useful pattern looks like

> When I plan an unfamiliar personal project, outlining it helps me settle down. If I keep adding features before trying anything, I sometimes put off starting.

The same behavior can help today and get in the way tomorrow. Keep the benefit, cost and circumstances visible together. Let the user say which matters more. Reflection should also discover habits worth protecting and situations where the best response is silence.

| User question | What the system needs |
| --- | --- |
| What keeps happening? | Comparable occasions, including ones where the behavior did not occur |
| Under what conditions? | Scope, triggers, thoughts, feelings, behavior and exceptions, each with its own evidence |
| What comes of it for me? | Helpful, harmful, mixed, negligible and unknown consequences over different periods |
| What changes the result? | Other circumstances, strategies tried, user predictions and reported outcomes |
| Is this still true? | Effective dates, recent opportunities, corrections, priority changes and the user's current view |

### Worked example used throughout

The user identifies six comparable starts of unfamiliar personal projects. Each row is a distinct event. An empty report is **unknown**.

| Event | Extended planning before trying a prototype | Immediate effect reported | Started implementation on the intended day | Other detail |
| --- | --- | --- | --- | --- |
| A | Yes | Calmer | No | Later described frustration |
| B | Yes | Calmer | Yes | Showed a rough version to a friend |
| C | Yes | Unknown | No | Lost access to a test server |
| D | Yes | Calmer | Unknown | No follow-up yet |
| E | No | Unknown | Yes | Tried a five-minute start |
| F | No | Unknown | Yes | Had a fixed deadline |

There are four occurrences in six documented opportunities. Among those four, three reports mention relief. Two starts were delayed, one was on time and one outcome is unknown. B challenges a simple “planning prevents starting” explanation. C offers another reason for the delay. E alone cannot establish that five-minute starts work reliably. A retelling of A in three chats changes none of these counts.

A useful next question is **“On the project you showed a friend, what helped you go from planning to trying it?”** A later answer can change the interpretation without changing the original event.

## 2. Two paths through the system

| | Thorough review after End session | Ordinary conversation |
| --- | --- | --- |
| Read | Approved session changes, saved patterns, evidence, opportunities, outcomes and history | Current message, matched contexts, eligible cue index and a few prepared cards |
| Compute | Full audit, candidate discovery, comparison, counterexample search, trends, scores and compact versions | Indexed matching, scope and freshness checks, local ranking and a token limit |
| AI | Several reviewed batches, with independent challenge where needed | Zero additional pattern calls |
| Write | Reviewed revisions, derived summaries, indexes and a coverage receipt | No pattern updates. Existing request review and delivery records still apply |
| On failure | Preserve the session, show incomplete work and allow a reviewed retry | Omit questionable cards and continue the conversation |

**Explicit investigation** is a third, user-initiated activity. It can inspect more evidence and ask follow-up questions. Its conclusions stay provisional until reviewed. Background discovery, conversational use and a user-requested investigation have separate controls.

## 3. Dedicated SQLite design

Extend [the current schema](../../app/db.py) with a backed-up migration. Keep database access behind the controller. Use the existing `personal_observations`, `personal_evidence`, `event_members`, `entities`, `mentions`, `relationship_periods`, `contexts` and `goals`. Context links suggest where to look. An approved link alone proves nothing about a behavior.

Use stable text IDs, foreign keys, checked enums and optimistic versions. Record the time of the experience separately from when Reflection learned about it. Keep unknown dates and their precision. Use immutable revisions for reviewed interpretations and rebuildable tables for fast access. Store derived text where it saves work. Keep original user text at its source.

### 3.1 Identity and interpretation

| Proposed table | Key and principal fields | Rule |
| --- | --- | --- |
| `patterns` | `id` PK, current revision, lifecycle, user verdict, use preference, user importance, snooze until, version, created/updated times | One durable identity across renames, new evidence and changed priority. Default to private review. |
| `pattern_revisions` | PK `(pattern_id, rev)`, parent revision, title, kind, bounded claim, comparison unit, opportunity rule, applicable period, origin, reason, run and commit IDs | Preserve the exact question and definition used to count a pattern. Record who changed it and why. |
| `pattern_components` | Component ID, pattern revision, kind, order, text, status | Circumstance, trigger, thought, emotion, behavior or exception. Leave unsupported steps empty. |
| `pattern_contexts`, `pattern_goals` | Pattern revision plus context or goal ID, relation and target version | Include or exclude a context. Mark a goal as helped, hindered or uncertain. No automatic goal edits. |
| `pattern_relations` | Edge ID, source and target revisions, kind, scope, review status | Keep precedence, co-occurrence, shared triggers, possible reinforcement, interruption and replacement distinct. |
| `pattern_lineage` | Predecessor and successor revisions, operation, commit ID | Record splits, merges and replacements so a later correction can be traced. |

Support behavioral, emotional, relational, temporal and thought patterns, helpful strategies, recurring sequences and repeatedly rediscovered lessons. Categories describe the investigation. They never determine whether a pattern is helpful.

### 3.2 Evidence, opportunities and effects

| Proposed table | Key and principal fields | Rule |
| --- | --- | --- |
| `pattern_cases` | Case ID, pattern revision, comparison key, optional event or entity reference, period, eligibility, occurrence, review status | Unique `(pattern_id, rev, comparison_key)`. One row per opportunity, including verified non-occurrences and unknowns. |
| `pattern_evidence` | Evidence ID, pattern revision, case ID if relevant, observation ID and version, event membership version if used, role, review status | Link to the original source. Preserve supporting, contrary, qualifying, correction and user-interpretation roles. |
| `pattern_impacts` | Impact ID, case ID, dimension, horizon, direction, magnitude, time bounds, attribution, user assessment | One assessed consequence per case, dimension, horizon and distinct outcome. Allow both a cost and a benefit. |
| `pattern_interventions` | Attempt ID, case ID, strategy, prediction, attempted status, outcome reference, user interpretation | Separate a suggestion, a rehearsal, an actual attempt and a reported result. |
| `pattern_component_sources`, `pattern_impact_sources`, `pattern_relation_sources`, `pattern_intervention_sources` | Composite key of the target ID and evidence ID, with a role where needed | Use typed joins with foreign keys. One observation may inform several claims without increasing the occasion count. |

A case can group several saved events. For “Do I finish my projects?” use the project as the comparison unit. For “What helps me get started on a difficult morning?” use a distinct eligible morning. A project with twelve journal entries still has one completion outcome. Unknown identities and tentative event joins stay unresolved until reviewed.

In the current schema `event_members` is keyed by observation. Keep an actual foreign key to the observation and validate its event ID and membership version. Never assume that an event ID uniquely identifies a membership row. Resolve the reporting speaker, actor and person affected independently. Someone else's feeling cannot become the user's outcome.

### 3.3 Evolution, audit and fast reads

| Proposed table | Purpose |
| --- | --- |
| `pattern_snapshots` | Pattern revision, scope, time window, counts, missing outcomes, impact breakdown, trend, scores, coverage, policy version and calculation time. Keep past snapshots for comparison. |
| `pattern_reviews` | User decision, affected revision, effective time, optional correction reference, reason, applicability and reminder preference. |
| `pattern_runs` and `pattern_run_batches` | Parent session commit, frozen source versions, approved scope, progress, checkpoints, error codes and operation IDs. Unique batch operation per input version. |
| `pattern_cards` | Immutable prepared text by pattern revision, scope, generation and size. Include token estimate, status, validity deadline and snapshot ID. |
| `pattern_cues` | Indexed local lookup rows keyed by context, cue kind, normalized cue and card ID. Store positive matches, required conditions and exclusions separately. |
| `pattern_dependencies` | Reverse index from a versioned source to every derived card, snapshot or edge that uses it. Include contrary evidence and any inputs affecting scores or cue selection. |

Index both directions of evidence joins, cases by pattern and time, and dependencies by source kind and ID. Index active cards by scope and generation. Keep compact root and branch variants only where useful. Avoid generating every possible combination of permitted contexts. One active generation per pattern and scope is sufficient.

**Integrity check.** A reviewed impact must lead back to at least one eligible source for that outcome. A current card must resolve to one published revision and a complete set of valid dependencies. A derived table can be dropped and rebuilt from approved records. Stale generations cannot become visible merely because a newer job failed.

## 4. Evidence quality and the consequences for this person

### Count what actually happened

1. Define the question, time range, comparable circumstances and unit **before** counting. For a recurring behavior, establish whether it recurs. For a proposed consequence, compare occasions with and without the behavior.
2. Resolve duplicate accounts, linked contexts, corrected dates and event identity. A quote, summary and generated overview of A add no new occurrence. Keep a user's retrospective interpretation as an interpretation.
3. Keep separate counts of eligible opportunities, known occurrences, explicit non-occurrences, unknown occurrences, reported outcomes and missing outcomes. Only divide by known comparable cases. Show the missing count alongside the fraction. Never turn absence of a journal entry into a negative example.
4. Search separately for counterexamples, later changes and ordinary explanations such as competing priorities or a server outage. Include positive surprises. Distinguish “the behavior didn't occur” from “it occurred but the expected result didn't”.
5. Rate support for the occurrence, each proposed consequence and each strategy independently. Show the underlying cases, exceptions and coverage. One directly reported consequence is valid for that event even if there is too little evidence to generalize.

Start with **single observation**, **repeated**, **mixed** and **insufficient** descriptions accompanied by counts. Let a candidate enter the investigation list after three independent comparable occasions across at least two sessions, or earlier at the user's request. Repetition of a claim by an agent cannot qualify it. A one-off event important to the user can be reviewed immediately without declaring a recurring pattern.

### Assess impact in both directions

Track activation, goal progress, emotional wellbeing, relationships, sleep and energy, time and resources, learning, self-image, independence and alignment with personal values. Let the user add a dimension or say that an effect does not matter to them.

| Field | Allowed interpretation |
| --- | --- |
| Horizon | Immediate, later or ongoing, with the actual interval if known. Link delayed outcomes to the original case. |
| Direction | Helpful, harmful, explicitly negligible or unknown. Mixed and situational are summaries across outcomes. |
| Magnitude | 0 negligible, 1 small, 2 meaningful, 3 substantial, 4 major in the user's account. Unknown stays null. |
| Attribution | Reported by the user as connected, observed together, disputed or uncertain. Preserve the person's explanation and alternatives. |
| Confidence | Evidence for this specific consequence, independent of confidence that the behavior recurs. |

Keep separate benefit and cost summaries for each scope and horizon. Show how many reported each result and the distribution of magnitudes. Never subtract immediate relief from a later setback to produce a single net verdict. A rare major cost remains visible even when most outcomes were minor. If planning is helpful for exams and frustrating for personal projects, produce two scoped assessments.

A user can confirm the behavior, reject an explanation and value the habit at the same time. Respect all three decisions. Pattern Detective cannot diagnose a disorder, predict clinical deterioration or grade safety risk. Leave local Help and the separate Mental State permissions unchanged. Do not ingest the private timeline or safety fields into this system.

## 5. Priority and change over time

**Priority answers what deserves attention. Relevance decides what fits this conversation.** Keep evidence strength, impact, frequency, current applicability and user preference visible separately.

### Three queues

- **Investigate** when the question matters and evidence is incomplete, disputed or newly contradictory. Put explicit user requests first. Then rank unresolved high-impact reports, conflicting outcomes and questions with new comparable cases. A high place here never licenses a chat claim.
- **Change** when a supported cost matters to the user and they want help changing it.
- **Reinforce** when a benefit matters to the user and they want help repeating or protecting it. One mixed pattern can qualify for both action queues.

For the last two queues, start with six inspectable inputs on a 0–4 scale. Compute them per scope. The sub-agent proposes interpretations with evidence. Python computes the rank. The user can override importance, mute or retire a pattern.

| Input | Weight | Proposed anchors |
| --- | ---: | --- |
| Consequence magnitude | 30 | Use costs for Change and benefits for Reinforce. Typical magnitude from reviewed outcomes, with exceptional cases shown separately. |
| User importance | 25 | Explicitly unimportant through personally central. Never infer importance from message length. |
| Active goal connection | 15 | No known connection through a directly affected current milestone. Show the linked goal. |
| Recurrence | 10 | For a measured window, four times the fraction of comparable known opportunities with the behavior. |
| Current applicability | 10 | Outdated through recently observed in the same circumstances. Account for infrequent opportunities. |
| Opportunity to act | 10 | No available action through a user-chosen strategy applicable now. |

```text
score = round(100 × sum(weight × value) / (4 × sum(included weights)))
```

Do not impute missing values as zero. Show included weight and input sources. Withhold an action score until magnitude and user importance are known and at least 70 of 100 weight points are covered. Keep sparse cases in review. Use the median of known reviewed magnitudes as the initial typical value. Separately flag a user-reported major cost for review. Do not let the median erase it.

**Example.** For a different pattern, values of 3, 4, 4, 3, 4 and 2 give **85/100**. Later, comparable opportunities show lower costs and recurrence. The values become 1, 4, 4, 1, 2 and 2, giving **60/100**. Keep both snapshots and explain the decrease. These are ordering aids, never probabilities. Tie-break by explicit user preference, relevant recent evidence and stable ID.

### Lifecycle and decline

Keep lifecycle, user agreement, trend and permission independent. For example, a confirmed pattern can be dormant, useful, improving in one context and muted everywhere.

| Transition | Evidence and behavior |
| --- | --- |
| Candidate → investigating → supported | Establish repeated independent events and check exceptions. Explain unresolved hypotheses. No automatic conversational use. |
| Supported → active | User accepts the scoped wording. Conversational sharing needs its own opt-in. |
| Active → changing | Compare equivalent opportunities and reported consequences in two non-overlapping periods. Record behavior trend and impact trend separately. |
| Active → dormant | Recent comparable cases show the pattern has faded, or the user pauses it. Suppress ordinary retrieval. |
| No recent opportunity | Mark current status unknown. Expire the chat card and lower resurfacing priority. Preserve historical evidence and the last measured impact. |
| Dormant → reconsider | Fresh evidence of recurrence creates a review suggestion. Keep a mute, retirement or rejection in force until explicitly changed. |
| Disputed or rejected | Suspend the affected interpretation immediately. Preserve the user's correction and suppress repeated suggestions of the same claim. |
| Retired or deleted | Retire to keep a historical record out of chat. Delete to remove the pattern and its derived records. Explain separately which underlying journal entries remain. |

As a first experiment, compare the last five known comparable opportunities with the preceding five. Show counts and elapsed time. With fewer cases, show observations without a trend label. Two consecutive completed, non-overlapping windows with no occurrence can suggest dormancy. Require user review before retirement. A school holiday with no assignments supplies zero opportunities. Use a user-adjustable review interval suited to the activity, initially 90 days, to expire unresolved or outdated cards.

A decrease in a beneficial habit may raise the importance of exploring what changed. A harmful habit may still occur as often while its consequences improve. Preserve both trajectories. When a definition changes, start a new series or recompute both periods under one reviewed definition.

### Expanding, narrowing and removing patterns

Add evidence to the existing identity when the claim still fits. Narrow its scope on a new revision. Split into linked successors if different triggers or outcomes call for different responses. Merge duplicate claims only after reconciling cases by comparison key and showing conflicting verdicts. Keep the old records out of active retrieval. Never inherit broader sharing from a parent or sibling. Require fresh approval for materially changed wording or scope.

A **correction** invalidates a mistaken account. A **later change** preserves what was true before. Deleting a source invalidates its contributions, including contrary examples. Recompute denominators and withdraw findings that no longer qualify. A deleted pattern must not be restored by an old checkpoint. Offer a separate optional suppression preference for future rediscovery.

## 6. Thorough processing after End session

Run the full review after **every enabled, approved formal ending**, even when the conversation did not mention a known pattern. Every permitted pattern gets a recorded disposition. Revisit new evidence against earlier patterns and older evidence against new candidates. Leave excluded sources outside coverage. Finishing a session never requires the user to wait for the pattern analysis.

### Processing sequence

1. **Review the work.** Extend [End session](../../app/session_flow.py) with a distinct Pattern review choice. Explain scope, provider, expected batches and what the model would receive. Preserve the existing exact input review before any send. Let the user exclude branches, finish without AI or stop. Yapping and simply closing the window never start a run.
2. **Establish the baseline.** Complete the existing [reviewed session commit](../../app/session_commit.py), including corrections, event joins and any accepted context restructuring. In the same write invalidate affected cards. Anchor the longer review to the successful commit ID and the approved source versions. Do not hold a write transaction while waiting for AI.
3. **Audit every in-scope record locally.** Check memberships, duplicates, revisions, effective periods, permissions, expired links, goals, user decisions, missed follow-ups and missing outcomes. Recompute counts, review dates, trends and priority inputs across the entire approved inventory. Rebuild any broken reverse indexes. Record why each pattern is unchanged, changed, unresolved or blocked.
4. **Find new candidates.** Give the sub-agent reviewed batches of compact pattern definitions and comparable event descriptions. Ask which existing patterns fit, which successful exceptions are missing and which repeated sequences deserve investigation. Compare across permitted branches independently of existing graph links. For an initial profile, work through approved historical events in pages. On later runs, reuse validated historical groupings and recheck them against new material. Include earlier unassigned events.
5. **Review the full inventory in batches.** Include active, dormant and unresolved patterns with their previous assessment, new event labels and coverage. Reuse unchanged verified results when all inputs and review dates still match. For changed, due or uncertain cases expand to original dated evidence, relevant comparisons and reported outcomes. Revisit benefits and costs separately. Preserve a reason and references for every proposed change. Honor rejection and do-not-revisit settings locally.
6. **Challenge conclusions.** In a fresh sub-agent request, supply the scoped claim and eligible cases, withholding the first agent's preferred conclusion. Ask for counterexamples, mixed outcomes, newer evidence, confounding circumstances and missing comparisons. Use this for new, materially changed or high-consequence interpretations. Escalate disagreements to the user or keep the finding unresolved.
7. **Validate and prepare.** Reject invented labels, duplicate cases, unsupported consequences and unauthorized scope. Apply the deterministic calculations to the candidate revision. Produce concise text, positive cues, exclusions, source references and expiry. Validate the text against the reviewed facts. It must preserve material uncertainty and exceptions.
8. **Show the differences.** Group new findings, changed consequences, priority movements, suggested splits, proposed retirements and disputed evidence. Show unchanged items as a count with details available. Accept, edit, narrow or reject independently. Automatically refresh purely derived counts and indexes only from already approved facts. An AI interpretation, new relationship or expanded permission requires review.
9. **Publish and verify.** Recheck versions and consent, then commit accepted changes, history, cards and cue rows in one short local transaction. Link this child commit to the session commit for Undo. Verify the active generation and coverage receipt. No email, Slack delivery, reminders, goals or interventions are triggered.

### Example of one proposed update

Suppose the user later reports “I started D on the day I planned.” The sub-agent receives request-local labels for that statement and the unresolved case. It returns an evidence proposal.

```json
{
  "pattern": "P1",
  "case": "D",
  "operation": "resolve_outcome",
  "dimension": "activation",
  "outcome": "started_on_intended_day",
  "sources": ["N7"],
  "attribution": "uncertain",
  "magnitude": null
}
```

The controller checks that N7 is a user statement about the same start and that the outcome was unknown in the frozen revision. If D is ambiguous, ask or defer. If accepted, the four occurrences now have two delayed and two on-time outcomes. Relief stays at three reports. This adds no new opportunity, proves no cause and supplies no magnitude. Regenerate the affected assessment and card. The model never sets counters, priority, permissions or database IDs.

### How to make a long review practical

- **Coverage before speed.** Keep a manifest of eligible pattern revisions and event pages. Count checked unchanged, updated, awaiting review, failed and deferred items separately. Show progress such as “42 of 60 patterns checked · 3 need your input”. Do not claim full coverage if a page was skipped. Reuse requires unchanged inputs, policy, prompt and assessment versions.
- **Batch by shared evidence.** Start with up to 12 compact records or 4,000 evidence tokens per comparison request, whichever comes first. Send each shared event once per batch. Split a large history into date-ordered pages with stable event keys. Combine page results by case ID and explicitly compare across page boundaries. Never average percentages from different-sized pages.
- **No hidden per-pattern call loop.** For 60 short records, 12 per batch gives five inventory calls if all need review and fit the token limit. Discovery, evidence expansion and challenges are separate. Show estimated calls before starting and ask before exceeding the approved work. Allow multiple reviewed rounds. New evidence or a changed destination needs a fresh preview.
- **Keep chat responsive.** Reuse [the background worker and existing call slots](../../app/jobs.py). Give interactive chat priority between batches. Use immutable worker inputs, short reads, cancellation checks and controller callbacks on the UI thread. Keep no private examples in diagnostics. Measure the time until the session is saved separately from time until the entire review finishes.
- **Recover safely.** Persist only approved local checkpoints for saved runs. Derive an idempotent operation key from parent commit, scope, input versions, policy and batch. Stop on cancellation, withdrawal or shutdown. Resume only after validating the source and provider state. Preserve completed batches. Do not blindly repeat a request with an uncertain delivery outcome.
- **Handle overlap.** A newer session or manual edit invalidates affected inputs immediately. Rebase those batches on current evidence with renewed review when required. A late result cannot overwrite newer work. Keep valid unaffected cards available. If a changed card cannot be rebuilt, omit it.
- **Respect boundaries.** Session-only drafts, unsaved analysis and temporary labels stay in RAM. Persistent context, goal and pattern changes require explicit Save to this device. Keep unsaved chat references out of durable records. Without a sub-agent, allow local invalidation, manual review and ordinary saving. Never silently switch provider.

### Undo, deletion and crash recovery

Before any evidence edit, membership change, identity split, context exclusion, Undo or deletion becomes visible, invalidate every dependent card in that transaction. Apply the same rule to changed user permissions and blocked graph links. If dependency coverage is uncertain, invalidate the affected generation broadly. Suppress dependent suggestions even when processing is offline.

Undo of the parent commit cancels its pending runs and reverses applicable child changes, preserving later user edits and reporting conflicts. Rebuild from surviving approved facts. Extend the existing receipt strategy for session-only saves. A crash between preparation and publication leaves the prior valid generation or no card. A failed retry cannot double-count cases. Purge deleted text from generated views, prepared payloads, checkpoints and revision copies. Never recover it from an old summary.

## 7. Fast conversation lookup

**Do the summarizing once.** Prepare three representations during review. Keep evidence separate so ordinary chat never has to reconstruct a pattern from its history.

| Representation | Approximate size | Use |
| --- | ---: | --- |
| Local cue row and short label | 25–50 tokens of equivalent text | Match a context, behavior, trigger or named goal. Never send the inventory. |
| Reviewed conversation card | 100–200 tokens maximum, shorter when possible | Ready-to-send finding with scope, qualification, consequence and one relevant exception or helpful strategy |
| Evidence detail | Selected on demand | Local “Why this pattern?” view or an explicitly reviewed investigation |

**Example prepared card for the six cases above**

> In personal projects, the user described feeling calmer after planning on three occasions. Of four extended planning episodes, two starts were delayed, one was on time and one outcome is unknown. A server outage affected one delayed start. Showing a friend a rough version coincided with the on-time start. The user wants to keep the calming part and explore when to try a prototype.

Include the final sentence only if the user actually chose that aim. Store the reviewed text, token count, source versions and applicable contexts together. Keep internal scores, candidate hypotheses and identifiers out of the model text. Never trim away a qualification to make a card fit.

For this card, index the personal-project scope with cue groups for expanding a plan and delaying a first attempt. Require both groups for an unsolicited suggestion. Explicitly retrieving the pattern by name can bypass the cue requirement, subject to the same permissions. Index the exception for an external blocker. A match indicates possible relevance, without asserting that a behavior is happening again.

Use a composite lookup index on `pattern_cues(context_id, kind, cue, card_id)`, a reverse index on `pattern_dependencies(source_kind, source_id, generation)` and a unique key on `pattern_cards(pattern_id, rev, scope_id, generation, size)`. Store the required and forbidden cue sets with each card so the final comparison needs no evidence text. If a run invalidates one generation, a single publication pointer switch can make its replacement available.

### Matching the current turn

1. After immediate safety handling and [context selection](../../app/remote_chat.py), reuse the turn's [eligibility rules](../../app/eligible.py). Disable pattern injection for Yapping, writing only, safety or closing turns, no background and an opted-out session. Keep the installed phone path unchanged.
2. Query the local cue index using the matched contexts, explicit entities and distinctive words or phrases. Require a specific behavior or trigger match in an allowed scope. A shared topic, an active goal, graph adjacency or a high score alone is insufficient. Exclude negated, quoted, hypothetical or clearly different situations. If ambiguous, skip.
3. Check the prepared dependency set against current permissions **before ranking or limiting results**. Include every context whose exclusion would affect the card, its contrary evidence or score. Use indexed membership summaries and generation versions. If any source is blocked or stale, use a separately approved narrower variant or omit the card. Never edit it on the fly.
4. Rank direct user requests and specific matches first, then applicability, user priorities, evidence quality and freshness. Suppress duplicates, dismissed suggestions and already delivered versions. Select one useful card by default. An unrelated high-priority pattern cannot displace the current topic.
5. Add the exact card as a removable DATA section in [the existing request preview](../../app/remote_request.py). Include its revision, scope and generation in consent identity. Revalidate immediately before send. A changed card or destination needs new coverage. Removing the card inhibits further use in this session. Already sent material can remain in the provider conversation.

| Mode | Cards | Pattern text ceiling | Overall evidence ceiling |
| --- | ---: | ---: | ---: |
| Normal | 0–2 | 400 tokens | 1,800 tokens |
| Deep, broader recall enabled | 0–4 | 1,000 tokens | 3,600 tokens |
| Approved investigation | Up to 10 | 3,000 tokens | Start at 8,000, expand to 12,000 with review |

Charge cards **inside** the overall evidence budget. For example, after 1,550 Normal tokens of direct evidence, at most 250 remain for cards and wrappers. Preserve the answer to a factual question first. Do not consume leftover budget merely because it exists.

**Match check.** “I added six features to the plan again and haven't tried the prototype” can match the card. “The test server is down” should not. “What did I agree to demo on Friday?” should retrieve the agreement. A relevant remembered pattern does not automatically warrant mentioning it. Conversational suggestions need the user's permission and a useful moment.

**Performance target to test.** Aim for under 20 ms at the 95th percentile for incremental local lookup with 10,000 patterns on the development PC, excluding the existing context selector, model and review time. Measure cold and warm separately. Use indexed joins, version checks and bounded result reads. No full history scans, on-turn card generation, model calls or waits for maintenance. Skip cards on failure or an exhausted lookup budget. Benchmark the extra latency against chat with patterns disabled.

## 8. How a person investigates a pattern

Give **Patterns** a desktop page with Start an investigation, Worth exploring, My discoveries, In progress and Retired. Each detail view shows the claim in plain language, when it applies, benefits and costs, dated evidence on both sides, missing information, changes over time and why its priority changed. Let the user expand individual cases locally without sending them.

### Three entry points

- **Ask directly.** “Why do I lose interest in my projects?” or “What tends to help when I'm stuck?” Agree on the question, permitted branches and period. A user can also ask for discoveries they would not have thought to investigate.
- **During conversation.** An eligible card may prompt a brief invitation to compare past experiences. Declining keeps the user in the current conversation. Do not launch an investigation automatically.
- **After a session.** Reviewed discovery may put a candidate in Worth exploring. The user decides whether to investigate it. No recurring reminders without a separate choice.

### Investigation workflow

| Step | Action and stopping condition |
| --- | --- |
| 1. Establish the premise | Ask whether the claimed behavior recurs. Define the comparison unit and what would count as an exception. Clarify ambiguous identities or dates. |
| 2. Find comparable cases | Start from the permitted subset of the ten root descriptions, descend relevant branches and use direct event matches. Start with at most five roots, ten contributing contexts and two approved graph hops. Search independently of existing links too. |
| 3. Reconstruct | Build a temporary case table with dated source references, participant roles, outcomes and unknowns. Allow corrections before drawing a conclusion. |
| 4. Compare explanations | Consider three to five plausible alternatives when justified, fewer if evidence is sparse, including circumstances unrelated to personality. For the example compare planning time, access to a server and early feedback. |
| 5. Seek contrary evidence | Search for the behavior without the expected consequence and the consequence without the behavior. Check newer periods. Have a fresh helper challenge the leading explanation. |
| 6. Ask or stop | Ask one question whose answer could change the interpretation. Pause for input. If evidence remains too sparse or accounts cannot be reconciled, say what is unknown and stop. |
| 7. Revise and decide | Show the strongest observation, the best exception, remaining uncertainty and what changed after the reply. Offer Agree, Partly, Disagree, Narrow scope, Explore further and Discard. |

A first pass can use one question-and-scope call, zero to two descent calls, one reconstruction and hypothesis call, one independent challenge and one main-agent response. That is four to six calls before further user input. Local retrieval and counting add no calls. Show scope and additional cost before expanding. Keep provisional investigation state tied to session revision, pending question, permitted source versions and remaining budget. Recheck on resume.

With permission, carry an accepted finding into a small experiment, practice session or a future watchpoint. Store predictions separately from reported outcomes. Simulated dialogue, model explanations and an assistant's summary never become evidence that something happened. Persist interpretations only through review. Feedback on one claim never authorizes a reminder or an unrelated action.

## 9. Build order and acceptance checks

Build on the current controller, SQLite, provider adapters and Python worker flow. Begin with a fake provider and synthetic cases in the [existing evaluation harness](../../evaluations/personal_model/). Keep evidence correctness and measured performance separate from whether an answer sounds persuasive.

| Stage | Deliverable | Demonstration required before proceeding |
| --- | --- | --- |
| PD-1 | Schema, typed evidence links, migration and local inspection | Save A–F, retell A and attach B to two contexts. Still six opportunities, four occurrences and one unknown outcome among the four. |
| PD-2 | Impact summaries, priorities, lifecycle and revision history | Show relief and delay together. Reproduce the score change, a rare major cost, an unknown period and a helpful habit whose use declines. |
| PD-3 | Prepared cards and eligibility-aware lookup | Inject one approved card on a matching message and zero for an outage, Yapping or a blocked shared source. No added provider call. |
| PD-4 | Full End session review and recovery | Process a multi-page inventory. Interrupt, retry, change a source during processing and Undo. No stale card, duplicate case or overwritten user edit. |
| PD-5 | User-led investigation and counterexample search | Find B, ask the distinguishing question, accept a correction and revise the finding. Abstain on a history with no adequate comparison. |
| PD-6 | Discovery, graph suggestions and desktop controls | Find a connection across unlinked permitted branches. Reject it and verify that later reviews respect that choice. Exercise narrowing, splitting, retirement and deletion. |
| PD-7 | Performance and quality evaluation | Compare current chat, cards enabled and full investigation on the same held-out histories. Publish failures, actual coverage and timing distributions. |

### Cases that should change the design if they fail

- **Changing evidence.** Correct C to an on-time start. The count among extended planners becomes one delayed, two on time and one unknown. The old card disappears immediately. Delete the correction or Undo with conflicting later edits and verify no deleted wording returns.
- **Different people and periods.** Two people share a name. Only one participated in an event. A corrected date moves it between reporting windows. Verify identities, scope and both historical and current answers.
- **Privacy.** Add a blocked shared source, a hidden successor and a tempting high-priority pattern. Eligible rankings and outbound content must agree with the permitted-only baseline. Declining either review sends nothing to that destination.
- **No opportunity.** A long break from university lowers present relevance. It supplies no evidence of improved assignment habits. Five documented starts with fewer delays can support a comparison with five earlier starts.
- **Recovery.** Stop after session save, after two evidence pages and during publication. Exercise app restart, cancellation, restore, session-only closure and a late provider result. An incomplete run must stay visibly incomplete.
- **Scale.** Seed 100, 1,000 and 10,000 patterns with varied numbers of sources, common cues, exclusions and many expired cards. Compare local lookup latency, rows visited, card token counts, storage, full-review duration, calls, user review time and cancellation delay. Report median and 95th percentile.
- **Usefulness.** Measure correct case grouping, missed exceptions, unsupported impact claims, irrelevant cards, appropriate silence, false rediscovery after dismissal and whether corrections alter the next answer. Require zero unauthorized sends, deleted-source disclosures and duplicate commits in the fixtures.

No Android request or response changes in this proposal. Keep direct deletion on PC. Update [feature parity](../feature_parity.md) when implementing shared behavior. Use [focused checks](../development.md) with disposable stores. Real provider performance and usefulness remain open until measured with explicit approval.
