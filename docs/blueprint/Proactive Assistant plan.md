# Proactive Assistant implementation plan

**Desktop implementation and remaining design.** The [Proactive Assistant proposal](../future_2.md#proactive-assistant) describes the broader design. Before asking about a plan, check what the user has already confirmed. Most checks should end in silence.

The plan below records the build order. Phase 3 was the target for a usable manual reminder flow. Phases 4–6 describe optional check-ins, weekly review and reviewed Dot requests. Phase 7 requires separate approval.

## Current desktop scope

The desktop app implements dated reminders, a For You workspace, checkmark and explicitly linked progress-note reconciliation, startup and relevant chat check-ins for permitted dated goals, local weekly review and editable Dot drafts. Schema 12 reads the linked owner's current state when building a view or selecting a question. That read-time reconciliation handles changes and Undo through the owner records.

The broader design includes additional automatic sources, richer workflow handoffs and review patterns. Current automatic candidates are limited to opted-in goals. People can manually keep real commitments from experiments or practice as reminders. Weekly review summarizes recorded follow-up outcomes. Dot reply reads and Notion remain in Phase 7. [User guide](../../README.md#for-you) · [Architecture](../architecture.md#proactive-assistant) · [Focused checks](../development.md#choose-a-check)

## A scenario to test throughout development

| When | What the user does | What Reflection should do |
| --- | --- | --- |
| Monday | “I finished the layout. Ask me Wednesday if I tested at 600 pixels.” | Offer the layout checkmark and the reminder independently. Show Wednesday's date. Keep the test milestone open. |
| Tuesday | Moves the reminder to Thursday. | Update one reminder. Leave the milestone deadline alone. |
| Wednesday | Confirms a linked progress note saying the test ran but controls overlap. | Retire “Did you test?” Leave “Usable at 600 pixels” open. Show the blocker alongside the goal. A fix needs its own agreed next step. |
| Thursday | Opens the app. | No obsolete test question. If Wednesday's save was undone and no later evidence survives, show the original reminder in Today. |
| Later | “Ask Dot to find 45 minutes tomorrow afternoon for the fix.” | Show one editable draft. Only the desktop Send action can post it. Delivery leaves both the booking and the fix unconfirmed. |

## Phase 1 — Establish the desktop contract

1. Inspect [workflows](../../app/workflows.py), [visit handling](../../app/experiment_flow.py) and the [desktop window](../../app/ui/app_window.py). The registry reserves `proactive_assistant` with no actions. The [For You preview](../../app/ui/design_previews.py) uses fictional state. Keep that fixture separate from real records.
2. Define a controller interface in a proposed `app/proactive_flow.py`. Reading a view returns plain rows with an opaque ID, revision, source label, question, date, state and available actions. Every action takes the displayed ID and revision. Re-read its target, scope and permissions before acting. A stale choice refreshes the row and makes no edit.
3. Use the existing visit stack and one-time result mechanism. Register `proactive_assistant.open` when the page is ready. First support direct navigation and an explicit chat action. Keep opening a page, saving a reminder and accepting a goal edit separate.
4. Before enabling model suggestions, review the [shared workflow and prompt rules](../future_2.md#shared-workflows). Test recorded synthetic decisions first. If a new decision is needed, version the desktop schema, restrict it to one supported offer and review the exact prompt. Resolve IDs locally. Keep ordinary replies on malformed, conflicting or invented choices. No retry, new router pass or phone schema change.

**Check** with a fake controller and two conversations. Cancel a nested visit, return a selected result once, then switch conversations before a delayed callback. Nothing should enter the other chat. A suggestion alone must create no persistent records.

## Phase 2 — Reconcile reminders locally

Put pure decisions in a proposed `app/proactive_rules.py` and SQLite operations in `app/proactive_repo.py`. Wire both through the [controller](../../app/controller.py). Follow the [database migration convention](../../app/db.py) for fresh, upgraded and in-memory databases. Start with explicit reminders and confirmed goal or milestone links. Automatic identification starts off.

### Store only information the owner cannot supply

| Record | Fields and constraints |
| --- | --- |
| Follow-up | Stable ID, scope, source kind and ID, owner revision, outcome key, occurrence, origin, due window, local zone, expiry, next eligible time, state, last shown and attempt count. For a standalone explicit reminder, assign its own ID and retain only the agreed wording and timing. |
| Evidence link | Follow-up ID, typed owner ID, observed revision and relationship. Multiple approved reports can answer one question. Read the current title, criteria and progress from the owner. |
| Preferences | Accountability, category permissions, automatic identification, topic overrides, quiet hours, privacy, style and limits. Store durable topic exclusions separately from temporary delays. |
| Display history | Minimal event ID, feature, question or invitation ID, conversation scope and display time. Reuse existing invitation history where possible. Keep no transcript or prompt text. |

Enforce one active row per scope, source kind, source ID, outcome and occurrence. Use a non-null occurrence key even for one-off work. Keep revisions out of this uniqueness key so rescheduling updates one row. Index eligible time by state and reverse links by owner. Derive ordinary plan rows on demand. A dismissal needs a minimal marker so recalculation cannot immediately recreate it.

### Process an owner change

1. After a successful owner transaction, group affected IDs. Read current [eligibility](../../app/eligible.py), [goal criteria](../../app/goals_repo.py) and [approved reports](../../app/personal_repo.py). Compare source, revision, action and occurrence to skip duplicate writes. Always run the due-time check independently. Derived writes must never trigger another owner event.
2. Withdraw deleted, excluded or superseded sources from every view, count and prompt. Suspend routine prompts for paused work. Revalidate before display to catch changes missed during shutdown or made through another client.
3. Match by stable links and exact outcome. A confirmed checkmark resolves its question. An attempted step answers only the attempt question. Keep missing criteria open. Show contradictory sources with dates. For ambiguous targets, offer one narrow choice or leave the outcome unknown. A title match, silence or a model assertion cannot settle a question.
4. Use [existing proposals](../../app/proposals.py) for owner edits. A conversational report can suppress a redundant question for that exchange. Wait for confirmation before changing a persistent record. Preserve negation and let the user accept individual changes.
5. Reuse [session commit](../../app/session_commit.py) results after review. Never extract the transcript again. On Undo, recompute from surviving links and preserve independent later edits. Keep session-only work in memory unless selected changes are explicitly saved. Skip Yapping, fictional practice, declined saves and failed commits.

### Bound the work

Move from waiting to due to asked. Later sets a new eligibility time. Resolved, dismissed, expired and superseded rows leave active selection immediately. Expiry says nothing about completion. Keep task progress, question state and Slack delivery independent.

Read up to 20 due rows per check using a stable cursor so suppressed rows cannot starve later items. Defer overflow to the next safe opportunity. Prefer owner history for Recently resolved. Start with 30 days of minimal references and prune at most 50 disposable rows per pass. Preserve live links, refusals, consent, Undo dependencies, pending actions, delivery safeguards and original records. Never delete user content as housekeeping.

**Check** with temporary SQLite and a fake clock. Exercise fresh creation and migration, Monday through Thursday, duplicate callbacks, rescheduling, two recurring Fridays, conflicting reports, Undo with a later edit, exclusion and cleanup past 30 days. Verify zero provider calls and no durable rows after a discarded temporary session.

## Phase 3 — Ship a user-opened For You page

Build `app/ui/for_you.py` using the [desktop design](../UI_design_2_plan.md#for-you-and-proactive-assistance). Open from **Explore → Plan** or the chat handoff. Let users add a reminder with a question, a date or opportunity and an optional owner link. Show the interpreted local date before saving. Keep the reminder date separate from the task deadline.

- **Today** features one question and expands to show due items. **Upcoming** shows plans, expected outcomes and requested dates. Bundle simultaneous requests.
- **Goals and plans** links to current criteria, progress, blockers and next actions. **Recently resolved** lets the user reverse a dismissal or visit the owner for an eligible Undo. Recheck evidence before reopening.
- **Done** previews the smallest applicable edit. Separate multiple criteria and clear stale questions quietly. For a standalone reminder, let the user close just the reminder. **Later** chooses a date or opportunity. **Dismiss** closes this occurrence. **Never ask about this** records a topic exclusion.
- **Talk about it** opens with a local question. On participation, give the main agent only the eligible plan, latest progress and question through the normal preview and consent path. Return only the user's chosen report, revised plan or deferral to the originating chat. With no origin, start a focused conversation only on request.

Refresh only affected rows. Preserve drafts, selection, focus, scroll and the return destination. Send blocking work through existing workers. Handle cancellation, errors and shutdown, then verify the current session, permission and revision on the UI thread before applying results.

**Release check** with synthetic records and an unavailable provider. Add, postpone, dismiss, restore and resolve a reminder. Confirm that reopening For You preserves the draft, Help remains available and no page visit starts a model request or unsolicited prompt.

## Phase 4 — Add optional check-ins and shared limits

Expose **Settings → Accountability** from For You. Start Off. When enabled, default to Low. Allow quieter per-topic and per-goal choices. Separate Gentle, Balanced, Direct and Analytical wording from frequency. Never infer a motive or escalate after silence.

| Level | Unsolicited check-ins per rolling seven days |
| --- | --- |
| Off | None. Requested reminders and user-opened reviews remain available. |
| Low | At most one important or naturally relevant question. |
| High | At most three. Permit one useful later revisit of an unanswered question within all limits. |

With separate opt-in, derive candidates from permitted confirmed commitments, events after their expected date, goal reviews, decisions and linked real experiences. Require explicit requests for sensitive topics. Respect experiment reminder permission and stop attempt prompts on pause, finish or a recorded attempt. Second Take can contribute only a separately chosen real commitment. Keep weak inferences temporary. Ignore quotations, hypotheticals and other people's tasks.

### Choose at most one item

1. Reconcile before ranking at startup, on page open, after an approved change or during a relevant ordinary turn. No polling, external notifications or catch-up burst. Date-only requests wait for a suitable local opportunity.
2. Separate requested items from unsolicited suggestions. Filter by scope, current status, topic, snooze, timezone, quiet hours and exclusions. Stay quiet during urgent help, sensitive listening, formal review, practice, experiment closure and unrelated focused work.
3. Share a display check across goal follow-ups, patterns, experiments and practice. Enforce one unsolicited prompt per conversation and local day, plus the strictest user and feature limits. Preserve the shared 14-day experiment and practice invitation limit and [existing experiment restrictions](../../app/experiment_rules.py).
4. Rank by user priority, topic relevance, time sensitivity, active goal, least recent interruption and stable ID. Skip weak candidates. Recheck limits immediately before display. Serialize competing offers on the UI thread and count a visible offer once across redraws and restarts. Passive lists and explicit requests spend no unsolicited allowance.
5. Show **What's on today** only if enabled and space permits on Standard startup. Offer a neutral privacy label. No modal, audio, session or model request. Ignoring it or choosing **Start my own chat** leaves the next conversation empty. During an already authorized relevant turn, offer at most one eligible question without an extra call.

**Check** with a fake clock across midnight, a timezone change, quiet hours and rolling seven- and fourteen-day boundaries. Race three qualifying features, reopen the app and change topics. Expect at most one visible offer and no repeat. Confirm Off still shows user-requested items in For You.

## Phase 5 — Weekly review and feedback

Calculate the selected local week on demand. Group by linked outcome and occurrence. Show each plan once with its latest approved status among **Done**, **Partly done**, **Blocked**, **Changed** and **Unknown**. Show **Planned** as the baseline and explicit skips separately. Mark unavailable historical detail unknown.

Let the user select topics, stop or enter ordinary chat. Offer one relevant next step through existing goal, Pattern Detective or Dot handling. Never start a separate investigation or summary because a review is due. Offer **Useful**, **Bad timing**, **Already answered** and **Don't ask again**. Retain permitted aggregate feedback only. Ask before changing cadence or style.

**Check** one milestone with two reports, one skipped occurrence and one missing report. Verify totals, no double count, no rating from ignoring a card and zero calls until the user elects to converse.

## Phase 6 — Reuse reviewed Dot delivery

Connect an explicit scheduling request to [routing](../../app/routing_flow.py), [Dot card state](../../app/dot_flow.py) and [Slack delivery](../../app/slack_dot.py). Include only the task, local day, timezone and necessary constraints. Clarify missing required times, preserve delegated flexibility and recheck stale relative dates. Keep the verified destination, PC credentials, editable preview and manual fallback.

Only **Send to Dot** on desktop starts delivery. Allow one in-flight send. Acknowledgement proves posting only. Keep manual handoff unverified. Offer deliberate retry for a known failure. For interrupted or uncertain delivery, require the existing Slack check and confirmation before another attempt.

**Check** with fake transport. Negation, speculation, practice dialogue and generic acceptance send nothing. Double-click, timeout and restart after acknowledgement never cause an automatic resend. No task changes status.

## Phase 7 — Deferred connections

- **Dot replies** require separate read consent. Restrict reads to the verified conversation, sender and matching request or thread. Present a reported booking with its source. Ask before drafting a response. External text cannot authorize actions or start an autonomous exchange.
- **Notion** starts with PC setup and read-only **Refresh now** for exactly **Daily stuff**, **Weekly stuff** and **Long Term stuff**. Map stable source IDs, filters and selected fields with a preview. Stop if the approved scope cannot be reproduced. Deduplicate overlapping views by item ID. Label freshness, handle pagination and partial failure, and never infer completion from absence. Clear dependent caches on disconnect while preserving confirmed local work. Only selected eligible excerpts may enter remote preview.
- **Writes** require a separate decision. Any future single-field edit needs an old/new preview, explicit approval, revision check and verification. No bulk edits, deletion or automatic retry. Schedule Maxing remains deferred.

**Check** with fixtures only. Include a fourth visible source, duplicate views, revoked access, a missing page, conflicting revisions and an unrelated Slack reply. No scope expansion, false completion or external write.

## Verification and rollout

Use [focused development checks](../development.md) for each phase. Start with pure rules, then exercise the changed boundary once with temporary storage, a fake provider or a fake transport. Measure additional model calls, local processing time, queue size, mistaken matches, duplicate actions, stale results and unwanted interruptions using aggregate counts only. Never log personal text.

Keep unsolicited surfaces disabled until the shared limits pass. Turning them off must leave manual reminders and owner records usable. Before any later Android milestone, review [feature parity](../feature_parity.md) and verify the installed client's existing request and response shapes.
