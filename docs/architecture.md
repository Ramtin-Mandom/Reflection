# Architecture

[Development](development.md) · [Trace a failure](debugging.md) · [Android contract](mobile_app_synchornization.md#contract-map) · [Decisions](decision.md)

## Process boundaries

Reflection is a Windows Python 3.12 application. [Startup](../app/__main__.py) creates the controller and Tk root window. [Controller](../app/controller.py) owns the saved and in-memory SQLite connections and coordinates the repository modules. The Tk UI renders plain text, collects intents and applies UI changes on its thread. An optional HTTP server forwards phone actions through a queue to the same application.

[Jobs](../app/jobs.py) runs slow work in two lanes with one thread each: `chat` for what the user waits for, `background` for End session. Independent calls of one job run side by side (`run_all`), and `CallSlots` allows at most two provider calls across the app, conversation first. Results, errors and cancellation return through a queue. [AppWindow](../app/ui/app_window.py) schedules a 50 ms pump while work is outstanding. Its phone bridge has a separate 100 ms timer while enabled. A timer interval does not measure rendering time. See [frontend method](frontend_method.md) before changing concurrency or caching.

```mermaid
flowchart LR
    T[Tk window] --> C[Controller]
    A[Android] --> H[Optional phone HTTP server]
    H --> B[UI thread bridge] --> C
    C <--> D[SQLite repositories]
    C --> J[Worker queue]
    J --> R[Approved main agent client]
    J --> U[Approved sub-agent jobs: tags, requests, End session]
    J --> S[Configured Slack delivery]
    J --> Q[Result queue] --> C
```

### What a turn contains

1. A session holds persistence, route, mode and settings. The controller records a settings snapshot on each user turn. Only the main agent writes replies, and no language model runs on this computer. A journal entry requests no reply.
2. In formal chat, a deterministic gate decides whether a routing call is useful (the sub-agent on the desktop, fixed rules otherwise and for phone turns). Request matching can use a wider catalog than the normal prompt. Yapping skips the router. See [session modes](#session-modes-formal-and-yapping).
3. Formal replies use structured output and yapping replies plain text. Review depends on the destination and source keys. There is no automatic redaction.
4. The worker returns a result. The controller checks the pending turn, stores the reply and handles eligible actions. Proposal cards require confirmation. A routed Dot message waits for a click on the desktop and is posted immediately for a phone turn. End session is a separate, reviewed operation.
5. A phone action uses the same controller with its own review origin. Desktop development preserves the supported phone contract while Android UI changes wait for [milestone synchronization](mobile_app_synchornization.md).

### Remote-assisted turns

The route is chosen per session (`sessions.route`). On the desktop `local` means writing only and `remote` means AI replies. A remote-assisted turn (`app/remote_chat.py`) runs in three steps across the controller and background worker:

1. **Find out what the message needs.** The sub-agent tags it and looks for requests when the session allows that. The app adds what it finds in the user’s own record on this PC. Without a sub-agent all selected contexts count and fixed rules find explicit requests. See [agents and permission](#agents-and-permission), [choosing sections](#choosing-sections) and [recall](#recall).
2. **Request and consent.** `remote_request.build` makes labelled sections from the user’s text as written: app-owned session settings (approach, feeling, depth, safety flags), then one DATA block of excerpts per matched context (`C1`, `C2`), one for goals (`G1`, milestones `M1`…: the goals that fit the message, see [recall](#recall), or every goal not in Achievements when the route includes goals), earlier conversation when needed, and the current message. When the route asks for something, an app-owned `APP REQUEST` section (`router.task_text`) says what to include, quoting the words of the user's message that ask for it. The app-owned header (`remote_request.HEADER`) describes the role, the answer format and how to propose changes. The preview shows exactly what will be sent; the user can remove blocks and edit text. Approval is stored per session as the destination plus the approved source keys; a new destination or a source outside that set needs a new review. If the user declines, nothing is stored or sent and the draft stays in the composer. Nothing is redacted: names and details go to the provider as written. The `redactions` table only holds placeholders written by earlier versions.
3. **Send.** Only then is the user's turn saved, with the exact request and the route (`turns.outbound_text`: `{"provider", "effort", "request", "labels", "refs", "app": {"route": …, "web": …}}`), and sent through the provider adapter (`app/providers.py`). The adapter passes the request on stdin to the provider's installed client, in an empty per-session folder, with restrictive client flags. These flags are not an OS sandbox. Claude Code: `claude -p --model … --effort … --tools WebSearch --allowedTools WebSearch --strict-mcp-config --setting-sources "" --json-schema … --system-prompt HEADER` with `--session-id` to create and `--resume` to continue. Codex: `codex exec --json -m gpt-6.2-sol -c model_reasoning_effort="…" -c web_search="live" --disable shell_tool … --ignore-user-config --sandbox read-only --output-schema …`, then `codex exec resume <thread>`; the adapter also tolerates the two Codex resource-listing events in `CODEX_HARMLESS_MCP`. Web search is on for Yapping and for reflection only when the user enabled it; the choice is stored with the turn, so a retry repeats it.

One provider conversation belongs to one session (`sessions.provider`, `provider_conversation`, `provider_state`: none, creating, active, blocked). The first send creates it; every later send and retry resumes it, including after reopening a saved session. The provider is fixed once anything was sent. If the conversation can't be continued, the session is marked blocked and switches to writing only; a replacement is never created. A Claude conversation whose first send was not confirmed is resumed first and created only if the client reports it doesn't exist. Stop or a timeout leaves the turn `remote_state = unknown`: the user can only Retry, which resends the identical request with the same turn reference; the header tells the provider to answer a repeated reference once. Neither client offers a way to query whether a message arrived.

Formal remote answers are JSON with `answer`, `dot` and `proposals` (`router.OUTPUT_SCHEMA`, enforced by the client). `router.split` takes them apart with the stored route (see Routing). `proposals.parse_proposals` keeps a proposal only if it names a label that was sent and has the fields its kind needs, and turns a model's own report that a met milestone isn't done into a setback note. A remote answer may suggest new goals, goal changes (`goal_update`: new title or outcome, milestones to add, reword or remove, all for one goal that was sent), met milestones and notes on its own; pausing, resuming, closing, completing or deleting a goal, reopening a milestone and adding to a context are only kept when the route says the user asked for a change to goals. Proposals wait in `chat_proposals` (in the session's database) and are applied when the user accepts them in the chat. `proposals.apply` writes each one once (`applied_proposals`); a context update made against an older context version raises a conflict instead of overwriting. Cards still unconfirmed when the session ends are closed, not applied.

### Contexts, goals and milestones

Contexts (`contexts`) are versioned documents. Goals are stored once and linked to one or more contexts (`goal_contexts`); milestones (`milestones`) carry criteria and an open/met status; dated notes reuse `progress` with kinds note, progress and setback. Progress is derived from met milestones. Completing a goal requires every milestone to be met and sets status `completed`, which moves it to Achievements and out of `goals_in_view` and prompts. Sessions store their selected context IDs; deleted contexts are skipped on read. Deleting a context removes its links but keeps goals, milestones and notes; it is refused while it is an active goal's only context. Deleting a chat keeps approved context edits, goals and milestone changes; only notes and memories are covered by the existing keep-or-delete choice. Schema version 3 adds `sessions.committed_seq` (see End and review). Schema version 2 adds these tables and columns; `db._migrate_2` upgrades a 0.1.0 database in place, in one transaction, after keeping a copy as `reflection.db.v1.bak`, and links its existing goals to a "My goals" context.

### Agents and permission

`app/agents.py` holds one profile per role (`main_agent` and `sub_agent` in prefs: provider and effort). `providers.SPECS` keeps the model separate from the efforts it supports; the installed Codex client's own list narrows them. An unsupported effort, an unavailable client and an unverified candidate (Astra) are refused with a reason and nothing is substituted. The old `remote_provider` preference reads as an unconfirmed suggestion.

- **Main agent.** One conversation per session. Consent (`sessions.consent_json`) binds provider, model, effort and source keys, so a new effort is reviewed too. Sources include the version of every excerpt.
- **Sub-agent.** `_helper_jobs` prepares up to two jobs, `tagging` and `routing`, with their exact text. Consent is kept separately under `helper`: destination, purposes and the names disclosed. Without a match `helper_review` asks first. They run side by side, each in a new conversation with no tools or web search and a 60 second limit. End session has its own jobs and review, see [End session](#persistence-and-review). `helper_calls` records the exact input and its outcome in the session's own database. A failed, invalid or stopped job never widens the background. A valid answer without tags is different: then the local search may still find a selected section.
- **Danger cues** are checked synchronously before consent, routing or a call. Such a turn uses no helper, background, goals, Dot request or web search.
- **Phone turns** never use a sub-agent, because the phone can't show its review. They use fixed rules and every selected context, with the same excerpt limits.

### Choosing sections

Three signs count for every message: the sub-agent's tags, the local search and the topics of this chat. `app/retrieval.py` adds them up per selected context (pure functions, all numbers in `Config`). At most three contexts are used. A `main` one goes through recall as usual, a `side` one shows only the few entries the message names. The reasons, points and measurements are in [Retrieval, continuity and events](deep_testing/personal_model_retrieval_v2.md).

- **Personal Memory Index** (`app/memory_index.py`). Names, word pairs, topic words, turning points and dates of the entries, overviews, goals and themes, in memory only. It compares versions with SQLite before each search and never stores anything. Mental State is not in it. The controller owns it (`memory_index()`). A word counts by how few of the allowed entries hold it, so one rare word (“projector”) can find its entry ([formula](deep_testing/personal_model_reliability_v2_2.md#6-the-formula)).
- **Earlier chats** (`app/continuity.py`). Only when the wording leans on them (“Where were we?”, “What usually helps me?”): up to three entries and three open questions from the last three ended formal sessions, 300 tokens. The questions are the request block `recent`, with source keys `log:<id>#<n>`.
- **The user's choice comes first.** “No background” searches nothing, and a context that isn't selected is never looked at.

### The tree and automatic background

With **Automatic** (helper mode `directory`) the app looks for fitting contexts among all the user allows, not only among those ticked in the session. The [plan](blueprint/context_remake_plan.md) has the reasons.

- **Tree** ([`app/tree_repo.py`](../app/tree_repo.py)). Ten starting sections and children below them. A context's place is one row in `context_nodes`; a context without a row is unplaced and is only used by hand. `use` is `auto`, `manual` or `excluded`, and a parent's choice holds for everything below. An existing profile gets its starting sections only through the mapping review. A new profile has them from the start.
- **What a message may use** ([`app/eligible.py`](../app/eligible.py)). Resolved once per message and used by the search, the histories, overviews, earlier sessions, goals and the request. A note that also belongs to an excluded context stays out everywhere, before names and rare words are counted.
- **Who is meant** ([`app/who.py`](../app/who.py)). Of several people with one name, notes about the others stay out when the message says a role or the conversation tells which. Otherwise the main agent gets the roles, so that it can ask.
- **The walk** ([`app/selector.py`](../app/selector.py), [`app/select_flow.py`](../app/select_flow.py)). The sub-agent sees the message and cards with names and descriptions, never a note. A card may say that a section has no notes yet, or only in its subsections. An opening shows the roots together with the best-fitting subsections (`compact_directory`, on by default), so one call is usually enough. A second one follows only for subsections that didn't fit. A follow-up takes up to one. Staged, the roots first and then the inside of a chosen section, is kept for the [benchmark](deep_testing/context_remake.md#retrieval-only). **Look further back** (`Budget` `DEEP`) allows one more each. One deadline covers all calls: 5 seconds, or 10 when looking further back. A late or invalid answer adds nothing, and no further call starts when less time is left than the last one took. `settle` then moves from a chosen section without notes of its own to a fitting subsection. The best chosen section with notes always gets a place, before local matches.
- **Approval.** The first request is reviewed with every name and description the later ones may show. When a context, a person, a connection or a setting changed between building and approving the main request, it is built again and nothing is sent.
- **Connections** ([`app/links_repo.py`](../app/links_repo.py)). Off by default (pref `context_links`). An accepted connection offers its other end when the message is about the stated situation, one step far. It gives no permission.

### References

A model's answer names records by the labels of its request (`C1`, `G1`, `T1`). [`app/references.py`](../app/references.py) looks them up in the list that was frozen with the request, never in the database, and guesses nothing. For sections one clear name counts as well. Everything that changes a record by itself, and every source of a quote, needs its label. Answer formats list only the labels that were offered (`references.allowed`), but the answer is checked in any case. The rules for each kind of reference are in [Reliability](deep_testing/personal_model_reliability_v2_1.md#6-which-references-are-followed-how).

[`app/validation.py`](../app/validation.py) counts what was kept, corrected and left out, with fixed reason codes and without any wording. The counts are stored in `session_commits` and shown as sentences in the review and on the summary page.

### Date and time

`app/clock.py` is the only source of the current time for application code; tests and the benchmark replace it there. `clock.reference()` puts weekday, date, time, zone and offset into the main request. The End session jobs carry the local day and time of each message.

### Recall

`app/recall.py` turns the matched contexts into excerpts. The depth of a topic is the number of the last five user turns that matched it (1, 2 or 3 and more); a question about the past goes straight to 3. Every matched context first gets its overview and either the notes of a small history (up to 600 tokens) that fit the question, or recent changes. Levels 2 and 3 add pages of up to 500 tokens of entries not sent before, ranked by names, dates, words and nearness to an event the message names. The total is 1,800 tokens, or 3,600 for an explicit full review. Tokens are a byte-based estimate. References sent (`entry:<id>@<version>`) are stored with the turn, so only new or changed entries go again. `turn_topics` stores what matched and what the user removed. The limits are starting values, not measured ones.

- **Which notes fit** (`app/evidence.py`). A `Ranker` per message chooses inside a small history and orders the pages: what the message asks for, telling words, names, dates, the same event or theme. When the words don't tell which note matters, the choice isn't trusted and more goes along. All numbers are in `Limits`. No model, and the budgets are unchanged.
- **Shared entries.** An entry that belongs to several matched contexts is reserved only when it was really chosen, so a context without room for it doesn't keep another from sending it.
- **Older notes on a first mention.** When the message shares telling words or a name with an older note, up to two such notes (160 tokens together, `EXCEPTIONS`) join the first view. One common word is never enough, and the total stays the same. Of two notes with the same words the one that fits the question comes first, together with the newest one. This is a deliberate exception to gradual recall, decided on 2026-12-28.
- **Questions about the past** (`looks_back`) are found by fixed rules. If no context matches such a question, all selected contexts are searched. A context the user removed or didn't select is never searched.
- **Goodbyes** (`is_closing`). A message that does nothing but end the conversation gets no background, sub-agent or web search. Danger cues are checked first, also in the last three user messages. It doesn't end the session.
- **Goals** (`relevant_goals`). At most three goals, matched by name, outcome, milestones and notes, and by the previous message for a follow-up. Active goals come first; completed ones are included when the user asks about them. Seeing a goal gives no permission to change it: that needs a route with goals.
- **Diagnostics.** `select(..., explain=rows)` tells the synthetic tests why each entry was or wasn't chosen, by ID and without text. The app itself never collects or stores this.

### History, revisions and Mental State

Schema version 6 (`db._migrate_6`, after a copy as `reflection.db.v5.bak`) adds these tables. A section is an existing context.

| Tables | Use today |
| --- | --- |
| `personal_observations`, `observation_contexts`, `personal_evidence`, `personal_revisions` | Dated history entries, their contexts, sources and earlier versions (`app/personal_repo.py`). The context body is read as undated or stamped paragraphs and is not copied. |
| `section_views` | One overview per section, the user's or a generated one that cites its entries, with a stale flag set when anything in the section changes. A stale overview is not sent. A generated one never replaces the user's, and goes when a cited entry is deleted. |
| `personal_items`, `personal_contexts`, `personal_relations`, `session_logs` | Groups of similar entries, links between groups and one log per End session. Filled by `app/session_commit.py`. A generated group stays unconfirmed until the user confirms it. |
| `mental_entries`, `mental_emotions`, `mental_links` | The Mental State timeline (`app/mental_repo.py`). Existing entries are excluded from exports, Slack, the sub-agent and every request, except reviewed excerpts when the user turned sharing on. The safety field is never in an excerpt. When something was felt and when it was recorded are separate. `time` holds a time the user gave, `time_text` (schema 7) their wording when it isn’t exact, such as “by noon”. Since schema 8 `day` may be empty, only with the precision `unknown`: such an entry is on no day of the timeline, in no count and never shared. |

Schema version 9 (`db._migrate_9`, after a copy as `reflection.db.v8.bak`) adds what is built on these notes. The notes stay the only place with the user's words, and the older text and dates don't change.

| Tables | Use today |
| --- | --- |
| `context_nodes`, `structure_changes` | Place, description and permitted use of a context, and what a split or merge moved, for Undo. |
| `entities`, `entity_names`, `mentions` | People and things, their names and the notes that name them. A mention stays open until the user says who it is (`app/entity_repo.py`, `app/people_flow.py`). |
| `event_members`, `relationship_periods`, `period_sources` | Which notes tell of the same occasion, and from when to when something held. |
| `context_links`, `link_evidence` | Connections between contexts and the notes for and against them. |
| `commit_receipts` | Makes saving a session-only chat happen once. |

Schema version 10 (`db._migrate_10`, after a copy as `reflection.db.v9.bak`) adds **patterns**: what the user found out about themself, resting on the same notes.

| Tables | Use today |
| --- | --- |
| `patterns`, `pattern_revisions`, `pattern_contexts`, `pattern_goals`, `pattern_components`, `pattern_lineage`, `pattern_relations` | The pattern with its state, the user's verdict and permission, and each reviewed wording as its own revision. |
| `pattern_cases`, `pattern_evidence`, `pattern_impacts`, `pattern_interventions`, `pattern_*_sources` | The comparable occasions of a revision, also those where it did not happen, with the note and version each rests on and what came of it. |
| `pattern_snapshots`, `pattern_reviews`, `pattern_suppressions` | Earlier counts, decisions, and marks of refused claims without their wording. |
| `pattern_cards`, `pattern_cues`, `pattern_dependencies` | The approved text for chats, the words that find it and everything it depends on. |
| `pattern_runs`, `pattern_run_batches`, `pattern_batch_sources` | Checkpoints of a review, one per exact request. |

**Patterns.** [`app/pattern_rules.py`](../app/pattern_rules.py) counts, scores and decides whether a message fits, with no storage. [`app/pattern_repo.py`](../app/pattern_repo.py) stores revisions and holds the lookup, [`app/pattern_sources.py`](../app/pattern_sources.py) reacts to a changed or deleted note (called by the ledger), [`app/pattern_extract.py`](../app/pattern_extract.py) writes the requests and checks the answers, and [`app/pattern_flow.py`](../app/pattern_flow.py) is the controller part. A model proposes readings of notes by label. It never sets a count, a score, a state or a permission.

- **Withdrawal.** Triggers in `app/db.py` empty a card in the same transaction as any change to a note, context, goal or decision it depends on. After an audit the identical text may return. Any other text needs approval again.
- **In a chat.** Only with automatic background on the PC. `lookup` matches cue words in the matched contexts, drops every card with a source this chat may not use, then ranks. The card is a removable section `pattern:<id>`, charged to the budget for notes and checked again right before sending. Phone messages, Yapping, safety and closing turns never get one.
- **Review after End session.** The session is saved first. Requests run one by one on their own job lane, each answer is a checkpoint, and an interrupted review goes on without asking twice. A second request looks for what speaks against each finding. Accepted changes carry the session's commit ID, so its Undo takes them back unless the user changed them since.
- **Investigation.** Kept in memory until the user decides. An answer changes a count only when the user saves it as a note.

Schema version 11 (`db._migrate_11`, after a copy as `reflection.db.v10.bak`) adds **life experiments**. All tables of the feature came with this one step. They are listed in `db.EXPERIMENT_TABLES`, and the session-only database has the same ones.

**Life experiments.** [`app/experiment_rules.py`](../app/experiment_rules.py) counts and words the findings and decides when an invitation is held back, with no storage. [`app/experiment_repo.py`](../app/experiment_repo.py) is the only writer, [`app/experiment_summary.py`](../app/experiment_summary.py) builds the one request and checks its answer, [`app/experiment_flow.py`](../app/experiment_flow.py) is the controller part and [`app/ui/experiments_view.py`](../app/ui/experiments_view.py) the page.

- **Entries.** An attempt keeps the plan revision it was made under, so a later plan never changes what earlier values mean. A total the user reports stands beside documented attempts and is never added. An attempt that may be told twice counts nowhere until the user decides.
- **The end.** Finishing is local and saved first. A summary is a separate, reviewed sub-agent request. Its numbers come from Python, an answer with an unknown source or a different number is refused, and it is worth nothing until the user saves it.
- **What rests on it.** Summaries, chain understandings, discoveries and approved texts store the version of everything they use. A changed or deleted entry withdraws them in the same transaction.
- **In a chat.** One approved text at most, as the removable section `experiment:<use>`, checked again right before sending. Never for the phone, Yapping, safety or closing turns.
- **Cards.** Suggestions live in `experiment_offers`, not `chat_proposals`, so the phone never receives one. [`app/workflows.py`](../app/workflows.py) holds the few actions a desktop answer may propose. It names no ID and no permission, and Python opens at most one card.
- **Visits.** `begin_visit` and `end_visit` remember the conversation a page was opened from. One approved text goes back to that conversation once. Going back any other way brings nothing.

[`app/ledger.py`](../app/ledger.py) gives each of these records a version and writes earlier values to `personal_revisions` under the ID of the operation. `source_changed` runs when a note is corrected, taken back, moved or restored and `source_gone` before one is deleted: what rested on it is checked again by fixed rules or set aside in the same transaction.

**Organization** (`app/reorganize.py`, `app/organize_flow.py`). When a context of the session has grown large, or the user asked, End session offers to let the sub-agent read that one branch and propose a split or a merge. Its exact text is reviewed first, and nothing is moved before the user accepted the proposal. The answer format has two places for new sections and lists only what `check` could accept; `check` decides all the same. Only the place of a note changes. The change is part of the End session transaction; when it no longer fits, the rest is saved without it.

**Corrections** (`app/corrections.py`). When the user corrects something in a chat, takes it back or says it has changed, End session changes the earlier entry instead of adding a second one beside it. The sub-agent proposes, and fixed rules need the user's own words and exactly one possible entry. A correction keeps the earlier wording in `personal_revisions` with the ID of the commit, so Undo can restore it. A change sets `personal_observations.superseded_by` (schema 8) and leaves the entry true for its time. In doubt both entries stay. See [the rules](deep_testing/personal_model_reliability_v2_2.md#3-correction-change-and-retraction).

`app/record_flow.py` is the controller part. Deleting a chat removes entries that only came from it and leaves the user's own check-ins. Deleting a context removes entries that belong to it alone.

### Second Take and Mirror Mode

The practice controller owns scenes, branch snapshots, requests and live-chat takeaways in memory. Each approved generation uses the selected main profile in a fresh temporary provider context. Separate request and response handling keeps actor, coach and temporary follow-up content outside the ordinary transcript and dispatch paths. Desktop workflow version 2 adds a practice offer when both relevant preferences are enabled. The shared attention records hold display and suppression metadata. [Practice controller](../app/second_take_flow.py) · [Practice state and prompts](../app/second_take.py) · [Focused verification](deep_testing/second_take.md#start-locally)

### Proactive Assistant

For You routes desktop actions through the controller. Schema 12 adds saved and in-memory tables for follow-ups, permitted goal topics, exclusions, display history and aggregate feedback. Temporary reminders are scoped to the owning session. An explicit device save stores a standalone reminder across sessions. [Controller flow](../app/proactive_flow.py) · [Repository and schema](../app/proactive_repo.py) · [Desktop page](../app/ui/for_you.py)

- Follow-up rows link by ID to goals, milestones or an explicitly selected approved progress note. The repository joins live owner state each time it reads a view or selects a candidate. A confirmed checkmark clears the linked completion question. A setback can resolve an attempt question while leaving the checkmark open. If the linked note is removed by Undo, the same query can make the question eligible again. Actions recheck the displayed revision and status before writing.
- Automatic candidates come from opted-in active goals with a check-in or target date. Check-in dates remain separate from deadlines. The controller checks topic exclusions and quiet hours, uses shared experiment and practice attention history, and offers a local question at startup or after a relevant desktop reply. Opening a view, selecting a candidate and calculating a weekly review require no provider call.
- **Talk about it** uses the existing visit result bound to the originating conversation. **Ask Dot** creates an editable card for the existing desktop send path. Transport acknowledgement, booking and goal completion are distinct outcomes. No new phone API, Slack read path or Notion connector is introduced by this implementation. [User guide](../README.md#for-you) · [Implementation plan](blueprint/Proactive%20Assistant%20plan.md)

### Routing

`app/router.py` finds what a formal message needs besides an answer; `app/routing_flow.py` stores the parts of the answer.

1. **Route.** `router.gate` skips messages with no word that can start a request (goal, milestone, context, Dot, schedule, calendar, agenda, reminder, appointment, time block) and no goal or milestone name (`matching.Catalog.names_in`). Explicit commands count by rule (`DOT_RULE`, `GOAL_RULE`, a reminder with a time), unless they are negated, quoted or reported. For the rest the sub-agent gets the message and the goal names (`HELPER_ROUTE_SYSTEM`) and returns the user's own words for each request, or "". `router.from_helper` keeps a quote only when it is an exact part of the message. Without a sub-agent only the rules count.
2. **Ask.** The main agent gets `router.task_text(route)` as the APP REQUEST: `DOT_TASK` (or `DOT_REVIEW_TASK` when the user clicks to send) and/or `GOALS_TASK`, each followed by the quoted request.
3. **Split and dispatch.** `router.split` keeps the `dot` part only when the route asked for it, and destructive changes only when the route includes goals. A quoted Dot request stands in for a missing Dot part. Another missing part becomes a `notice` card. An answer in the wrong format fails the reply, and Retry resends the same request. `RoutingMixin._dispatch` stores the cards under the answer. The Dot card is sent at once for a phone turn and waits for a click on the desktop.

`tools/eval_requests.py` measures the rules on a tuning, a held-out and a Dot set, and optionally a real sub-agent with the same synthetic messages.

### Send to Dot (outbound Slack)

`app/slack_dot.py` talks to the Slack Web API over HTTPS with a Slack user token (`xoxp-`), the only identity that can post into the user's existing DM with Dot. Setup (`verify`) calls `auth.test` (identity and the `X-OAuth-Scopes` header), finds Dot with `users.list` or `users.info`, and resolves the DM with `conversations.open`. It saves the team, user, Dot and DM channel IDs in prefs; the token goes to Windows Credential Manager (`app/secret_store.py`). A message for Dot starts as a request in the chat: the router routes the message to Dot, the answering model writes the message in the `dot` part of its answer, and `_dispatch` stores it as a `dot_message` chat card under the answer (never applied to the database) and, for a phone turn, sends it straight away. A card from a desktop AI reply waits for **Send to Dot**. Before setup the card waits with its text (state ""), and the user sends, edits or dismisses it. Sending a card (`app/dot_flow.py`) calls `auth.test` (the token still belongs to the verified user) and exactly one `chat.postMessage` with the card's text to the saved channel ID. One send per card runs at a time; the card's state (sending, sent, not sent, unknown, handoff) is kept in its payload, and a card left "sending" by a closed app reads as unknown. Sent, unknown and handoff cards are closed (accepted) and stay in the transcript; End session dismisses only unsent ones. Outcomes: sent (Slack returned `ok` with the DM's channel and a `ts`), not sent (an error answer, 429 or no connection), unknown (a timeout, a dropped connection or a 5xx while posting; never retried) or handoff (permission errors: open `slack://channel?team=…&id=…` in Slack Desktop and copy the text). No history, contexts, goals or notes are read for it, nothing from Slack is read back, and message text never goes into errors or logs.

### Phone access (server on the home network)

The app's only network listener, and it is off by default. Settings → Phone access starts it, Stop or closing the app stops it. `app/phone_server.py` runs a `ThreadingHTTPServer` on all IPv4 addresses (port 8765, pref `phone_port`) with a small JSON API. Login is `POST /api/login` with the account from `app/phone_auth.py`: one username, and a salted PBKDF2-SHA256 hash with 600,000 iterations, kept in Windows Credential Manager. Wrong passwords are throttled per address and overall. A login returns a random bearer token valid for 12 hours. Only its SHA-256 is held, in memory, and every token is revoked when the server stops or the password changes. Every other route needs the token.

The server threads never touch the controller. Each request is handed to the UI thread through `Bridge` (a queue of futures that `AppWindow` drains every 100 ms while the server runs). There `app/phone_api.py` calls the same controller intents the window uses, so the controller stays the only owner of the database:
- listing saved sessions;
- reading a session;
- sending a message (switching the PC to that session first and saving its composer draft);
- changing a session's feeling, depth, reflection approach, style, route and contexts;
- Stop, End session (the review and the sub-agent's jobs then need the PC, and a repeated request answers 409 saying so), Undo of the commit's changes, and continuing a finished session;
- reading contexts, active goals and Achievements (`GET /api/planning`), ticking milestones, adding goals, milestones, notes and contexts, completing a goal whose milestones are all met, and editing a context with the version the phone read (a context changed on the PC since is refused with 409, through `update_context`'s `expected_version`);
- renaming a session;
- the cards a routed reply left (`cards` in the session view, described with `describe_proposal` and labelled as the window's buttons) and `POST …/cards/<id>`, which accepts or dismisses one through `accept_proposal` / `dismiss_proposal` after switching the PC to that session. A note can carry edited text and a new goal its contexts; other adjustments and manual Dot delivery have no route. Accepting a card can delete a goal or remove milestones. See [P03](feature_parity.md#destructive-cards);
- reading `/api/settings` and changing the default approach. `model`, `models` and `model_status` stay in the answer for installed phone apps and say that nothing is available; setting a model is refused. Credentials, remote providers and file operations have no route.

Controller events and changing calls bump a change counter, separate from the context edit version and unrelated to protocol compatibility. `GET /api/sessions/<id>?since=<version>&wait=<s>` holds the request until the version changes, for up to 25 s, so the phone learns about a reply or a finished commit using long polling. Session-only chats aren't exposed, and nothing about requests is logged.

A send with the route `local`, which is also what an omitted route means, is refused with `NO_LOCAL` before anything changes and never becomes a remote request. With a danger cue the refusal carries the help text. A phone send in a remote-assisted session (the route is a session option, as on the PC) calls `prepare_remote(text, origin="phone")` after `set_draft` has given a new session its row. Its events carry `origin: "phone"`, so the window neither opens its preview nor shows a "Not sent" dialog; it only refreshes. While the prepared request waits, the session view's `remote` block holds the exact rendered request and its sections. `POST …/approve {remove}` sends it without the named removable blocks (`approve_remote`), and `POST …/decline` drops it and returns the message. Consent, the provider conversation and retries are the PC's usual ones, so a phone send with already-approved sources goes out without a review. The last failure of a phone remote send is kept in the view's `remote.error`. The transport is plain HTTP: the boundary is the home network or an encrypted overlay such as Tailscale.

The phone side is `android-app/src/pc/client.ts` (requests) and `src/state/reflection-store.tsx` (the login, the session on Talk followed by long polling, and the fetched goals, in memory only). Every tab works on the PC's data; the app opens on the login screen.

### Dictation

`app/dictation.py` records from the Windows WASAPI input device chosen by name (`sounddevice`/PortAudio) into memory, mixes it to mono and resamples it to 16 kHz. It transcribes with faster-whisper (`small`, int8 on the CPU by default, `local_files_only` after the one-time download into `<data dir>/speech-models`). `app/dictation_flow.py` runs transcription on the background worker. The microphone closes on stop or cancel, before transcribing; the audio reference is dropped once read. A result carries its dictation's ID and is dropped when the user switched sessions or cancelled. The composer inserts it at a Tk mark set at the cursor when recording stopped, so edits made during transcription are kept. Dictation only fills the draft; Send is still the user's action.

### Settings and immediate support

| Feeling selected by the user | Behavior on the next turn |
| --- | --- |
| Depressed | Acknowledge how hard today feels. Offer one manageable step only with permission. |
| Tired | Use one or two short sentences, at most one question or option, and an easy pause. |
| Lost | Reflect the immediate concern and ask one narrowing question before proposing a move. |
| Sad | Leave room for the feeling. Ask permission before shifting into problem-solving. |
| Ready | Offer a structured exercise, a tradeoff or a concrete plan when welcome. |

Light aims for 1–3 sentences, zero or one question and no exercise by default. Standard allows a short paragraph, one question and one optional brief exercise per topic. Deep can use two short paragraphs and up to two questions across a sequence, exploring one topic and one consented exercise at a time. Safety and the user's explicit request to stop come first. Feeling sets the immediate burden, depth sets the exploration horizon, and approach selects the kind of reflection. Changes apply prospectively and are recorded with the next turn.

For “I keep putting off my practice sheet,” Talk it through might say “It sounds like even opening it takes effort. What comes up when you think about starting?” Find a next step might ask “Was there a recent day when starting felt a little easier?” Examine a thought might ask which thought comes up when the sheet is open, and Reconnect with what matters might ask what matters about practising. All of them stay brief in Tired + Deep: the approach is taken one small step per reply across several turns.

### Session modes: formal and yapping

`sessions.mode` is `formal` (reflection) or `yapping` (schema 5; earlier sessions are formal). It is chosen with `Controller.set_mode` before the session's row exists and fixed after that. In a yapping session, `SessionSettings.style` holds the yapping style (`sessions.yap_style`, and `style` in each turn's settings snapshot). Formal snapshots have no `style` key.

A yapping turn goes through the same `prepare_remote` → preview → `_commit_remote` → `_send_remote` path, with the same consent, provider conversation and retry rules. The differences:
- there is no routing call;
- `remote_request.build_yapping` builds a plain request: the message as written, after any selected contexts ("Background, name:") and earlier conversation the provider has not seen ("Earlier in this conversation:"). There is no header, title, settings, style, depth, DATA markers, turn reference, goals or APP REQUEST. Only when the safety checks flag the message does a one-line app note come first;
- the outbound record carries `app.mode = "yapping"`, so a send or retry goes out with `remote_request.header_for("yapping", settings)` as the system prompt, which is `yapping.instructions(settings, web=True)` (the same guide plus a rule to list sources at the end) built from the turn's own settings snapshot (earlier sessions included), no answer schema, and the main agent's effort;
- the answer is plain text: `router.split` runs with `suggestions=False` and an empty route, so only the answer is kept, then `yapping.tidy_answer` unwraps an answer still in the old JSON format (from a conversation started before) and moves markdown links to a Sources list (up to 12,000 characters).

`end_session` on a yapping session sets it straight to `reviewed`, with no draft, no `session_commits` row and no review events. The phone API passes `mode` (new sessions only), `style` and `route` through to the same intents.

### Guided reflection approaches

`app/approaches.py` holds the one built-in registry of ten guided reflection approaches. Each entry has a stable ID, a plain label, the psychology term, a one-line description and a short prompt instruction. Settings → Sessions, Session options and prompt assembly all read it.

- **What is stored.** Only the ID is stored: in the `default_approach` preference, in the session row's `approach` column and in each turn's settings snapshot. Wording edited in the registry applies to every later reply without touching saved data.
- **Prompt.** `remote_request.settings_text` resolves the instruction when a request is built and puts it in the app-owned SESSION SETTINGS, outside the DATA sections. The header adds that this is not therapy.
- **When a choice applies.** A new session copies the default. A session that has nothing written yet follows a change to the default; a started session keeps its own approach. An override from Session options is saved with that session only. A reply uses the settings captured with its turn, so a change made while a reply is being prepared applies to the next message. Retry reuses the original turn's settings.
- **Fallback.** A missing or unknown ID resolves to `person_centered` (Talk it through). That includes `supportive`, the default in version 0.1.0. The `approach` column already holds text, so no schema change or migration was needed, and history is kept as written.
- **Scheduling.** Behavioral activation is told never to say an activity will be added to a calendar. It can offer a Schedule Maxing draft only once approved writes exist (milestone 8).
- **Adding an approach.** Append one entry to `APPROACHES` and extend `tests/test_approaches.py`. Never rename or reuse an ID.

A diagnosis or dosage request gets an acknowledgement, an invitation to capture observations, and a suggestion to ask a qualified clinician or pharmacist. For indications of immediate danger, interrupt exercises and show a bundled response, e.g. “That sounds frightening. If you might act soon or are in immediate danger, contact local emergency services now. If you can, reach someone nearby who can stay with you.” Offer the same card via an always-visible help control. A conservative local cue check can surface it before inference, including offline. It can miss indirect wording or flag a quotation. Let the user dismiss it or open it themselves. No automatic contact, location lookup or risk score.

## Persistence and review

| Record | Identity, contents and use |
| --- | --- |
| Sessions and turns | IDs, persistence, mode, state, revisions, draft, ordered entries, settings and delivery. Remote turns can retain the reviewed request in `outbound_text`. |
| Cards and summaries | `chat_proposals` records per-turn actions. `applied_proposals` prevents duplicate application. `session_commits` tracks what an End session added, by ID. |
| Legacy memory | Existing records and evidence remain available for inspection, deletion and export. They no longer feed replies. |
| Goal and progress | Active, paused, closed or completed goals link to contexts. Milestone state drives progress. Notes and setbacks are dated. |
| Contexts | Versioned text with selected IDs on sessions. Each operation builds its own projection. Context edits can reject a stale version. |

```mermaid
flowchart LR
    A[Open or resumed] -->|End session| B[Frozen revision]
    B --> R1[Review: exact input of each job] --> C[Sub-agent jobs, checked by the app]
    B -->|No agent or failed| D[Retry, write it yourself or end without]
    C -->|Similar entries or overviews| R2[Second review] --> E
    C -->|Saved session| E[One-transaction commit]
    C -->|Session-only| G[Save to this device?] --> E
    D --> E
    E --> F[Entries and goals used next session]
    E -->|Undo| H[Added records removed]
    E -->|Continue session| A
```

Closing the window leaves a saved session resumable; it writes nothing else. **End session** has three parts: `app/session_flow.py` (state and permission), `app/session_extract.py` (requests and checks, pure functions) and `app/session_commit.py` (storage).

1. **Freeze and review.** The session is marked ended and its revision bumped. The turns after `sessions.committed_seq` are frozen with labels, the newest 48,000 characters at most. Up to three jobs are prepared with their exact text: `summary` (conversation and open goals), `observations` (the user's messages and the selected contexts' names) and, when enabled, `feelings` (only the user's messages that mention a feeling). Nothing is sent before `approve_processing`. A new destination needs a new review. If no context is selected in the session, none is used: the requests name no context or goal and there is no `observations` job. The review then lets the user pick contexts for this one ending (`choose_sections`), which prepares the requests again.
2. **Run and check.** Jobs run in the background lane, at most two at once, 300 seconds each. Every observation and feeling needs an exact quote from a user message outside quotation marks. When something happened is decided by `app/happened.py`, with the same rules for notes and feelings: what holds now gets the day of the message, what is over only a date its own clause gives, and otherwise none. The sub-agent's answer is a suggestion. The day an entry was written down is kept apart, and a request names it as that. An overview may only name days its notes have; otherwise it is dropped. The time of a feeling is read from the user's own words by `app/stated_time.py`, against the local day and time of the message, and overrides the model's reading. An unclear time is left out and the entry waits for the user. Feelings at different times become separate entries. A reworded or interpreted statement is unconfirmed. Someone else's, denied or quoted feelings are dropped. A safety concern goes to the restricted field, unconfirmed, and never to a section. An answer of which nothing passes the checks, though not all of it was left out on purpose, counts as a failed job. A failed job leaves the others in place, and `retry_processing` repeats it with the same text.
3. **Group.** `app/events.py` merges new entries that state the same fact on the same day and links those that belong to one event (a fact, its reason, the feeling about it). The link is a prefix of `source_key` (`e1/…`), so there is no schema change; `personal_repo.event_of` reads it, and a request shows such entries together.
4. **Compare.** The app drops repeats and wordings the user corrected or disputed. If earlier entries share enough words, or an overview could be written, a second review shows them (`approve_more`). The answers can only add a source, group, contradict or relate. They never change an earlier entry.
5. **Commit.** `apply` writes everything in one transaction with a `session_commits` row that holds IDs, not text. Repeating it with the same commit ID changes nothing. A changed session raises `CommitConflict`, and a changed or deleted target is skipped or left alone. If the write fails, the answers stay for **Save again**. A session-only draft waits in memory for **Save to this device**, and what it writes doesn't name the chat.
6. **Undo.** The latest commit's records are removed unless the user changed them since. Notes go and milestones reopen. The summary stays. Commits from earlier versions, which appended paragraphs to contexts, can still be undone.

Returning to the chat, deleting the session or restoring a backup drops running jobs, and a late answer is ignored. Without a sub-agent the user writes the summary or ends without one. **Continue session** reopens a reviewed session with a new revision; provider fields are untouched, so the next send resumes the same conversation. Approved memory from earlier versions is kept for viewing, deletion and export, but no longer created or used as context.

Saved sessions live in the [app data directory](../app/paths.py). SQLite is readable by processes with account access. Session-only turns live on the in-memory connection. Accepted chat changes can still write to durable goals and contexts. The session-only summary requires an explicit save before applying changes. OS paging, provider histories, Slack and prior exports have independent lifetimes.

[Backup](../app/backup.py) uses SQLite online backup, then verifies a staged restore for integrity, supported schema, foreign keys and evidence. [Deletion](../app/deletion.py) handles single-source and shared evidence. Scoped exports and complete backups can contain private data. Keep them outside the repository. A restored database can require migration.

## Adapter contract and failures

Adapters receive a request and cancellation token. The installed clients receive conversation text via stdin. Local cancellation closes the stream. Remote delivery may already have occurred. Retry is explicit and reuses the stored request. A result can carry `meta` (`CallMeta`): the requested model and effort, and next to them the models, tokens, duration and cost estimate the client itself reported. What a client leaves out is `None`, not zero. Codex names neither model nor effort. Figures that can include earlier calls of a resumed conversation are marked and not added up. The app doesn't store or show any of this; the [benchmark](deep_testing/README.md) reports it. Continuation failure blocks the provider conversation rather than starting a replacement. See [provider evidence](research/feasibility.md) for the limited configurations observed.

**Open verification.** The earlier feasibility plan called for OS-level observation of local file access, subprocesses and network egress. Empty working directories, CLI restrictions and canary runs provide partial evidence only. See [roadmap](roadmap.md).

## Schedule Maxing connector

**Deferred design.** No runtime connector or scheduler writes exist. Slack messages to Dot are independent. The following proposal is retained for future review. It does not authorize scheduler access.

**Read path.** Start disconnected. After the user chooses a profile and account, read `GET /planning/capabilities` and check profile, auth, range and timezone. Bind the connector to that origin and account. Loopback uses a user-supplied one-time bootstrap code at `POST /local/session`, then the session cookie and in-memory CSRF token for unsafe methods. Constrain it to the selected loopback address and port. A consumed code requires a fresh supported launcher session. Hosted uses HTTPS and native `POST /auth/login`, holds access tokens in memory and the refresh token in the OS vault. Serialize `POST /auth/refresh`, store the rotated token atomically, and sign in again after an ambiguous refresh. Disconnect clears cache and credentials and offers hosted logout. Read-only means authentication plus an allowlist of data GETs. Account association, sync triggers and record mutations are unavailable.

| Question | Source and local calculation |
| --- | --- |
| How busy are the next seven days? | `GET /planning/snapshot?start_date&end_date&timezone&scope=planned`, today through today + 6 inclusive. Extract placement and fixed-block IDs, aware start/end, local date and day status/generated time. Union overlapping intervals, clip to the user's waking window (or effective day window from `GET /planning/preferences`), and subtract occupied spans. Report gaps as apparent availability. Ignore task descriptions and unrelated projects. |
| What was scheduled and completed? | Last seven completed local dates. Hosted `GET /days/summary?start_date&end_date` groups by stored planning dates. Read date, scheduled/completed/pending counts and scheduled minutes. For a reporting-zone cohort use `GET /planning/analytics/schedule-cohort?start_date&end_date&timezone&as_of` with an aware cutoff and report due outcomes including incomplete coverage. This shared planning route is mounted locally too. Local has neither the hosted days router nor an executions resource. Never infer completion from a placement. |

Use an explicit IANA planning zone and compare instants before formatting local times. Mark ambiguous offsets, mismatched planning dates and DST windows the scheduler cannot generate. Cache only aggregates in memory keyed by profile, account, range and zone. Show retrieval time, day status (none/current/stale) and source. After five minutes or a date/zone change, refetch on use or label the result old. Hosted freshness describes server inputs only. Device changes can be pending even after a fresh fetch. Loopback needs exclusive ownership of the intended database, so an already-running desktop rules out that path for the same data. Never start a competing service or inspect its database. If locked, offline, unauthorized or unsupported, show “schedule unavailable” and allow manual estimates. Switching to hosted requires a separate deliberate choice. If the user selects a remote model, scheduler context is excluded by default. They can include a coarse phrase such as “one short opening tomorrow,” visible in the preview. Keep names, IDs, raw events and credentials local.

**Later writes.** The application translates a suggestion into a proposed task using a fixed schema. Show exact destination, UUID, name, category, duration, preferred date and each other transmitted field. No free-form chat, mood or approach enters scheduler fields. The user edits and approves the final payload. Recheck account, capabilities, permissions, bounds and dates, then record approval durably before sending `POST /tasks` with the same client UUID. Once created, offer a separate allocation preview (`POST /planning/allocation/preview`) and approval for `POST /planning/generate` with exact range, timezone, scope, incremental mode and returned fingerprint. Display that other eligible tasks can also be placed. Schedule Maxing chooses placements. A preferred date is a preference, not a booking.

Track task creation and generation independently. For an ambiguous create, read `GET /tasks/{id}` under the same account and compare intended fields. Matching means created, mismatch or tombstone means stop for review. Retry the exact approved create with the original UUID only after confirmed absence and verified uniqueness semantics. For a lost generation response refetch snapshot and reconcile task placement and day state. If the result cannot be attributed, show “task saved, placement unconfirmed,” offer inspection and a newly approved preview. Never replay the compound operation. A stale fingerprint, `409 inputs_changed`, `regenerate_required` or stale `base_version` invalidates the affected approval. Show current data for a fresh decision. Future explicit moves must use `POST /planning/placements/{id}/reschedule` with the version, exact approved destination and stable replacement ID where supported. Omit automatic full regeneration, budget and destructive operations.

**Worked example.** In a synthetic Tired + Deep + Talk it through session, the user says “Even opening the practice sheet feels heavy.” The app asks one short question and waits. After two brief turns the user says opening one question helped yesterday. They approve that observation in the end review with its user-turn reference and reject the model's proposed morning preference. Tomorrow the context picker can show the observation. The scheduler suggests an apparent gap, and the user saves a ten-minute next step. In the later write flow the first approval could be for `{"id":"70cc8db4-981d-4f6c-8145-b4756227791a","name":"Open practice sheet","category":"study","estimated_duration_minutes":10,"preferred_dates":["2030-04-09"]}` at the selected account. A second approval covers incremental generation for April 9 in America/Creston, planned scope and the displayed fingerprint. If the user declines generation, the task exists without a new placement.
