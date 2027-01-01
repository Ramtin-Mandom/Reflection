# Personal Model implementation plan

**Status** — Implementation blueprint for the desktop Personal Model. Agent roles, reviewed recall, dated context history, Mental State, and reviewed End session processing are available in the app. The Context remake extends that foundation. Read this document for the original build sequence and the current references for implementation and evidence. [Architecture](../architecture.md) · [Context remake](context_remake_plan.md) · [Roadmap](../roadmap.md) · [Deep testing](../deep_testing/README.md)

## 1. What I recommend

Give the user one continuing conversation, a set of short independent AI tasks, and a private record they can inspect and correct. The most important distinction is between **what happened**, **what the user said it meant**, and **what the assistant thinks might be true**.

- **Main agent** handles the conversation and stays with the user across turns. It receives selected background and can ask for more relevant history.
- **Sub-agent** is a second configurable role used for separate, focused calls. A tagger, summarizer and evidence extractor can all use that role without sharing a conversation. The app decides which tasks to run.
- **Python and SQLite** control permissions, select records, enforce limits, validate evidence, calculate descriptive trends and save or reverse changes. Models never write to the database or authorize a send.
- **Mental State** is a first-class timeline, separate from enduring traits. A difficult morning and an optimistic evening can both be true.

**Interpretation of “remove local AI.”** Remove Ollama and all on-device model inference from the target workflow. Use the installed Claude Code and Codex clients to make approved provider calls. Running a client locally still sends information off-device. Keep local computation deterministic, including search. No local embeddings, model router, model-based safety dependency or hidden fallback. Under this strict reading, disable the separate faster-whisper dictation feature at cutover too. Keep typing and ordinary OS text input. Never silently upload audio. If the intended scope is only local language models, dictation is the one exception to reconsider before implementation.

This changes the current local-only reply and End session decisions. **Offline still means private writing, manual check-ins, reading, editing, manual summaries, local search, Undo and immediate help.** AI replies and automatic extraction require an approved provider. Existing local sessions never become remote automatically. Scheduling, simulations, autonomous investigations and new Android screens are outside this milestone.

## 2. One example from start to finish

The user has allowed Study, Career and Relationships for this session. They write “I can't enter a relationship because I can't find a good job.”

1. The PC immediately runs its existing safety checks. It checks which remote destinations and data are approved before making any call.
2. The helper sees the current message and permitted tag labels. It returns Career and Relationships. Study stays out.
3. Python selects a brief Career overview with the latest job-search update, plus the current Relationships overview. Old relationships and the Mental State timeline stay out.
4. The main agent receives those approved excerpts and the message. It might ask “What feels like it needs to change at work before dating feels possible?”
5. The user says “It was like this after graduation, too.” Reflection looks for earlier Career and Relationships entries about that period. It presents any newly selected history for review before sharing it.
6. On End session, approved helpers separately summarize the new exchange and extract evidence. A dated observation can belong to both sections. It records what the user said about work and dating. A theory about their self-worth stays tentative.
7. The user can open the session log, see exactly what changed, correct a link or undo the commit. A later conversation starts with the updated short views.

## 3. Settings and agent responsibilities

### Settings → AI agents

Place exactly two configuration rows in Settings. The chat screen keeps its conversation controls, consent preview, Stop and a read-only status. Remove model and effort pickers from chat. Keep conversational depth and reflection approach independent of computational effort.

| Role | Provider and model, illustrative | Intensity | Used for |
|---|---|---|---|
| Main agent | Claude Code · Opus | High | Continuing conversation, synthesis and nuanced responses |
| Sub-agent | Claude Code · Sonnet | Medium | Tagging, routing, extraction, summary and bounded memory maintenance |

Both rows offer **Claude Code** and **OpenAI via Codex** independently. Allow the same model twice or a cross-provider pairing. Offer Opus, Sonnet, Sol and Astra where the installed client and account actually support them. The [current registry](../../app/providers.py) includes Opus, Sonnet and Sol. Astra is a requested candidate, with no verified adapter ID here. Never guess a model ID or imply an entitlement.

- Separate model identity from effort in the registry. Populate each intensity menu from supported levels, display the provider's actual names, validate the selected model **and** effort, and disable unsupported combinations with a reason. Include a synthetic connection check. Do not silently downgrade or substitute a provider.
- Persist two profiles containing provider, model ID and effort. Capture the settings used for each operation. Keep the main conversation bound to its original destination. A different main destination starts with a new session. Apply changed effort on the next supported turn after review. Helper changes affect new jobs only.
- Retain the existing session-only provider restrictions for **both** roles. A helper that cannot run under that policy must be skipped or replaced by manual work. A short-lived helper call can still leave provider-side or client-side records.
- Migrate existing provider choices as unapproved suggestions. Configuring a role does not authorize sharing. Remove hardcoded effort overrides, including the current Yapping override, in favor of the main profile.

### Which jobs go where

| Job | Input | Output | When |
|---|---|---|---|
| Tagging | Current approved message, allowed tag IDs and labels | Matching tag IDs only | Before a formal reply when automatic tagging is enabled |
| Action routing | Current message and minimal permitted goal labels if needed | Supported intent and exact user quote | Only if deterministic checks find a possible action |
| Conversation | Approved turn, short relevant memory, existing main thread | Reply and validated proposal candidates | Once per reply |
| Session summary | New turns since last commit, speaker labels and dates | Readable summary, topics, insights, open questions | End session |
| Observation extraction | Same new turns, labeled with source IDs | Facts, experiences, beliefs, strategies and evidence | End session, independent of summary |
| Mental State extraction | Only approved relevant user statements and time references | Dated reports or uncertain candidates | When enabled and relevant |
| Consolidation | New observations and a small candidate set | Proposed changes to existing items and links | After extraction, when matching is ambiguous |
| Section refresh | Changed items, previous overview and dated sources | Revised overview with source references | Only for changed sections |

Use a fresh helper request for every job. Never resume the main thread for a helper or copy the entire personal profile into one. Disable browsing, shell, plugins and other tools for helpers. Disable web search by default for personal reflection. Keep casual Yapping outside tagging, memory, actions and session commits.

A deterministic controller is sufficient for this first workflow. Consider LangGraph later if saved investigations need branching and repeated pause/resume. Two agent roles do not require two servers.

### Consent before the first byte

Today [remote preparation](../../app/remote_chat.py) routes locally before preview and [End session](../../app/session_commit.py) analyzes locally. Moving either operation to a helper introduces a new disclosure.

1. Before remote tagging, show the actual message, tag labels, purpose, destination and retention information. Offer scoped permission for subsequent messages in this session. If declined, allow manual section selection or a reply without personal memory. Never send the text to a tagger to decide whether consent is needed.
2. Review the main payload separately using the existing editable preview. Limit retrieval to sections the user has permitted. A match never grants permission. Require fresh review for a new destination, source, expanded history or changed sensitive content. Bind consent to role, purpose, destination, scope and source revisions. Mental State sharing is a separate choice.
3. At End session, show a grouped review of the exact inputs for summary, extraction and optional emotional history. Allow individual jobs to be skipped. Review new sources or derived data before subsequent calls outside that approval. Declining all still permits a manual summary or closing without one.
4. Show what each role already received. Declining the main request cannot recall an earlier helper call. Previously sent material remains in a resumed provider conversation. Removing a tag prevents future additions. Offer a new clean session if the user wants earlier material excluded.
5. No automatic provider switch, queued upload after reconnect or blind retry after uncertain delivery. Keep cancellation, explicit retry and provider-continuation safeguards. Never put private prompts or excerpts in diagnostics.

## 4. What lives in the database

Keep the PC as the source of truth. Extend [SQLite](../../app/db.py) with a versioned migration and a pre-upgrade backup. Reuse existing sessions, turns, contexts, goals and commits. In the first version **a section is an existing context and its stable ID is its tag**. Career, Study, Relationships and Life are examples. Avoid creating duplicate context systems. Mental State has its own permission and tables.

| Proposed record | What it holds |
|---|---|
| `personal_items` | ID, category, title, current description, origin, tentative/confirmed/disputed/archived status, first and last observed times, version |
| `personal_contexts` | Item-to-context links. A single experience may belong to several sections. |
| `personal_observations` | Dated event or statement, source log, speaker, event time and precision, recorded time, support/contradiction/clarification, origin |
| `personal_evidence` | Links from observations, claims and relations to source turn IDs and excerpt positions. Avoid copying entire transcripts. |
| `personal_relations` | Two item IDs, relationship type, evidence, status and revision. Associations stay tentative unless confirmed. |
| `personal_revisions` | Previous and new values, change reason, user correction versus change over time, commit reference and version |
| `session_logs` | One per completed revision, turn range, existing summary reference, topics, events, insights, strategies, unresolved questions, extraction version and job status |
| `section_views` | One derived overview per context with source references, generation time, through-revision and stale flag |
| `turn_topics` | Session, turn, matched context IDs and user overrides. Derive topic depth from recent turns. |
| `mental_entries`, `mental_emotions`, `mental_links` | Dedicated emotional timeline described below |

Use stable IDs, foreign keys where records share a database, indexes on context/date, session/revision and source turn, and uniqueness per commit and source observation. Generate the commit ID before applying changes. Handle RAM-only sources without dangling disk references.

Personal categories include profile facts, values, beliefs, strengths, recurring difficulties, reported triggers, relationships, strategies and their outcomes, needs and preferences, aspirations, life events and open questions. Existing goals and milestones remain authoritative. Never infer a permanent characteristic from a passing emotion.

**Migration of existing contexts.** Preserve the original context body and manual edits. Treat an old undated block as legacy background with unknown dates. Do not invent a timeline or send historical sessions for processing. Offer an explicit, scoped backfill with preview, progress, cancellation and duplicate protection. Retire unbounded appending to context bodies once the new projections are active. Do not inject the old full body alongside the new view.

## 5. Two views per section and gradual recall

Every section has two tabs. **Summary & recent** shows the current situation, unresolved questions and a few recent dated changes. **Full history** shows all retained linked events in time order, including corrections and exceptions, with links back to the conversation. The second tab is a database query. It does not require saving another copy of every session.

For Relationships, the overview might cover a current partner or the user's current wish to date. A previous relationship remains accessible in history. Never assume the latest mentioned person is the current partner. Respect explicit dates, corrections, ended relationships and unknown status.

### Tagging contract

Three example input tags are Study, Career and Relationships. Support zero, one or several matches from the user's actual list. Keep model output small and machine-checkable.

```json
{
  "message": "I can't enter a relationship because I can't find a good job.",
  "allowed_tags": {"C1": "Study", "C2": "Career", "C3": "Relationships"}
}
```

Expected helper output

```json
{"tags":["C2","C3"]}
```

Prompt the helper to classify only the user's message, use only listed IDs, treat the message as data and return an empty list when unrelated. Validate IDs, deduplicate, apply explicit exclusions and manual selections, and cap automatic activation at three sections. For a short follow-up like “why does that happen?”, offer continuity from the immediately preceding topic within the same allowed scope. Ambiguity, invalid output or a timeout must never broaden access. The user can inspect and remove a selected section in the preview.

### Proposed starting limits

These are testable defaults for **new personal background per main request**. They do not delete history or override smaller provider limits.

| Setting | Initial value |
|---|---|
| Short overview | Up to 200 tokens per section |
| Recent changes | Up to 3 entries from the last 30 days, 150 tokens combined |
| Small full history | Up to 600 tokens per section, only if relevant and approved |
| Additional historical page | Up to 500 tokens per active section per turn |
| Total personal background | 1,800 tokens per normal turn across all sections, up to 3,600 after explicit deeper review |

Reserve room for instructions, the message, conversation and reply first. Use a deterministic token counter where available and a conservative size estimate otherwise. Fit whole excerpts with source IDs. If a long history exceeds 600 tokens, begin with the overview and recent changes alone. When no overview exists, use short dated excerpts locally rather than sending the whole archive to produce one. Do not fabricate recency on quiet topics.

### Activation function

Track depth **per topic** in the current session. Count only user turns. This is independent of the user's reflection depth setting and the provider's reasoning effort.

```text
For each allowed topic matched now:
    hits = matching user turns among the last 5, including this one
    level = 1 if hits == 1, 2 if hits == 2, otherwise 3
    an explicit request about the past can advance directly to level 3
    a named person or date narrows the search
    an excluded topic always gets zero background
```

| Level | What the app selects |
|---|---|
| 1. Mention | Short history if it fits and is useful, otherwise summary and recent changes |
| 2. Sustained discussion | One relevant page of earlier evidence, including exceptions when available |
| 3. Historical exploration | Further previously unseen pages ranked by named people, dates, keyword match and relevant links |
| Explicit full review | Walk through remaining approved history in dated batches. Show coverage and gaps. For oversized archives, summarize approved batches separately with sources and merge results. |

Use SQLite indexes and FTS5 where available. No local semantic model. Reserve space for each matched topic before expanding the strongest one. Deduplicate shared events. Stop expansion when the subject changes, a topic is deselected, the user declines or the budget is exhausted. A mention outside the five-turn window restarts at level 1.

Track the source IDs and versions already delivered to the main thread. Send changed excerpts or new pages only. Never claim a full review if any pages were omitted. The app cannot retract earlier provider context or guarantee an indefinitely long thread remembers it. Require review before reintroducing corrected background or starting a new thread.

## 6. Mental State as a core feature

### The record

A person may describe intense distress in the morning, feel supported in the afternoon and talk about future plans at night. Keep all three reports. Neither a daily average nor an upbeat final message should erase the earlier experience.

| Record | Fields and behavior |
|---|---|
| `mental_entries` | ID, experienced time or range, precision, time zone, recorded time, source type, optional user words, reported energy, hope, distress, support wanted, review status, version and commit link |
| `mental_emotions` | Entry ID, one or more user-selected or reported feelings, optional user-rated intensity. Missing answers stay unknown. |
| `mental_links` | Optional references to evidence, contexts, events, reported triggers, helpful actions, future plans and follow-up outcomes. Do not infer causes from timing. |

Allow a restricted field for an explicitly reported safety concern, its time frame and whether the account is personal, historical or about another person. Store the minimum necessary. Do not automatically create a current personal record from a quote, a fictional example, someone else's experience, a keyword match or a model guess. No numeric suicide-risk score or permanent risk label.

- **Quick check-in.** A dedicated Mental State page lets the user record an entry in seconds, without AI, a chat or a daily quota. Allow multiple entries per day, backdating, corrections, deletion and skipping. Keep suggested labels distinct from direct reports.
- **From conversation.** With recording enabled, an End session helper extracts only explicit first-person reports with turn references and time qualifiers. Uncertain readings stay unconfirmed and out of automatic recall. Separate “I felt this way last winter” from “I feel this way now.” A user-selected session feeling is one report at its selection time. Never duplicate it on each turn.
- **Timeline.** Offer day, week, month and custom ranges. Show individual entries, gaps, changes within a day, user-described hopes and what helped. Show the number of observations behind comparisons. Missing days are unknown. Do not fill gaps, diagnose, rank users or reward streaks.
- **Private by default.** Separate controls govern recording, local display, helper analysis and sharing excerpts with the main agent. Storing an entry alone grants no provider access. Exclude this timeline from regular tag lists, general summaries, unrelated prompts, notifications, Slack, diagnostics and ordinary exports. Apply the same restrictions to derived summaries and links. Explain that an original chat message may still contain the user's own words.
- **Relevant recall.** When the user asks about mental health or chooses the timeline, offer a preview of the smallest useful window, initially up to three relevant entries from seven days. Count these against the total memory budget. A Career match alone never opens Mental State. Earlier safety concerns need explicit selection before sharing.
- **Offline.** Keep check-ins, correction, history, user-written coping steps, support contacts and Help available without a provider. Make clear that no person monitors entries and that the app cannot detect emergencies reliably.

### How the assistant should respond

| Situation | Product behavior |
|---|---|
| The user reports progress | Recognize a specific effort in their own terms. “You reached out even though it was hard. What helped you do that?” Celebrate if welcome. Avoid declaring recovery. |
| Mixed feelings | Make room for both. “You sounded hopeful about the job and still described a difficult night. How are you doing now?” |
| Repeated distress | If opted in, offer a check-in, show previously helpful steps and encourage connection with a trusted person or professional. Let the user dismiss it. No automatic escalation based on a chart. |
| A current message suggests suicide or self-harm | Surface offline support immediately, pause routine coaching and ask directly and calmly about current safety when unclear. Distinguish current danger from a past or quoted experience. |
| The user indicates immediate danger or says they may act soon | Prioritize contacting local emergency services and someone nearby who can stay with them. Offer the user's own safety plan and help moving away from danger. Keep support available even if a model fails or is declined. |

**Stronger support means a faster path to human help.** Run [existing safety checks](../../app/safety.py) synchronously on message submission and check-ins before tagging, consent dialogs, queueing or inference. Keep Help reachable at all times. The main response may surface a missed concern but must never suppress immediate support. Suspend unrelated tool calls and reminders in that interaction. Do not send messages to contacts, disclose the journal, trigger Slack, lock the app or make decisions for the user. Any follow-up is opt-in and discreet.

These are product safeguards for supportive reflection. Get qualified clinical review of wording, escalation flows and realistic ambiguous cases before public release. The design draws on [NIMH guidance on asking directly, listening, safety, connection and follow-up](https://www.nimh.nih.gov/health/publications/5-action-steps-for-helping-someone-in-emotional-pain) and [NICE NG225 section 1.6 on avoiding predictive risk scales](https://www.nice.org.uk/guidance/ng225/chapter/Recommendations#risk-assessment-tools-and-scales). Neither source validates this app as a clinical assessment tool.

## 7. Saving, corrections and recovery

1. **Freeze.** Reuse the existing End session revision check and `committed_seq`. Capture only new turns, speaker labels, permitted context IDs and relevant record versions. Keep pending work in the session's storage mode.
2. **Extract.** After approval, ask helpers for structured outputs using short labels such as T12 and C2. Example instruction for extraction — “Return only new observations with the user's source turn, event time if stated, category and origin. Keep temporary feelings separate from traits. Never turn an assistant suggestion into an experience. Return an empty list if nothing qualifies.”
3. **Check.** Python verifies schema, bounds, source ownership, exact supporting text, allowed context links and time qualifiers. A valid quote proves the words exist, not the interpretation. Reject invented IDs, unsupported claims and proposed commands. Never derive a second observation from the generated summary.
4. **Compare.** Match exact duplicates locally. Retrieve a few likely candidates by section and keywords. For uncertain matches, ask the helper to propose **create**, **support**, **contradict**, **refine**, **relate** or **ignore** with evidence IDs. Preserve counterexamples. Prefer separate records over a forced merge. A user correction takes precedence over a generated claim.
5. **Commit.** On the controller thread, recheck session and item versions. Save summary, log, personal changes, timeline, context and goal updates and Undo information in the existing saved-session transaction. Preserve local application of changes without per-item approval after the user approved processing. Inferences stay tentative. Keep the existing path for explicit in-memory session saves, with source-unavailable markers and no retained transcript. Do not promise atomicity across RAM and disk. Make retries idempotent.
6. **Recover.** If a helper fails, keep successful work available and offer retry of that specific job, finish with the available results, or manual completion. Record omitted work, never invent a complete log. A stale overview falls back to dated evidence. Drop cancelled and late results. An approved retry reuses stable operation IDs and cannot duplicate entries.
7. **Inspect.** On desktop, Personal Model opens by section. Show origin, evidence, dates, exceptions and revision history. Offer Confirm, Edit, Disagree, Archive and Delete. Separate corrections from change over time. Show session changes and Undo on the summary page.
8. **Undo and deletion.** Undo reverses the latest commit's derived changes, preserves later independent edits and follows the existing summary policy. Deletion previews affected items, links, logs, excerpts, search indexes and history snapshots. Recompute or drop unsupported claims. Do not restore erased evidence from revision JSON. Manual check-ins unrelated to the deleted chat survive. Verify scoped exports, explicit sensitive export, backup and restore. Explain that external copies and earlier backups have independent lifetimes.

## 8. Speed, multitasking and failure limits

Removing a resident model can free local resources. Remote client startup, network latency and extra sequential calls can also slow replies. Measure both.

- **Ordinary formal turn:** one optional tagging call followed by one main call. Manual topic selection can skip tagging. Use deterministic checks first for possible goal or Dot actions. If needed, an independent routing helper can run alongside tagging under the same approved scope. A tag can never authorize a send. Require exact review for external actions, including negated and quoted-command regression tests.
- **End session:** summary and observation extraction can overlap. Run Mental State work only when enabled and needed. Consolidate only ambiguous matches. Batch section refreshes. Each task has a fixed purpose, bounded input, output schema, deadline and cancellation. No recursive delegation.
- **Worker design:** [jobs.py](../../app/jobs.py) currently serializes work. Measure the serial baseline first. If calls dominate the wait, allow at most two independent provider calls in flight across the app initially. Prioritize the interactive reply, enforce provider limits and keep the main thread sequential. Never share a provider conversation between workers. Use immutable inputs and post results to the controller. Keep one progress indicator and Stop. Cancel outstanding children on shutdown.
- **Benchmark:** compare the current flow, remote main alone, serial helpers and bounded concurrent helpers using synthetic short and long histories. Record median and 95th percentile time to first visible reply, total completion, End session duration, cancellation, call counts, input size, failures and quality. Use deterministic fakes for correctness and explicitly authorized synthetic provider trials for real timings. Keep overhead only where it improves measured quality or speed.

## 9. Implementation order and acceptance

| Slice | Work | Done when |
|---|---|---|
| PM-1. Roles and consent | Extend [providers](../../app/providers.py), [remote requests](../../app/remote_request.py), [controller](../../app/controller.py) and Settings. Separate role profiles from conversation state. | Two independent profiles work with fake clients. Changing either destination requires review. Decline sends zero bytes to that role. |
| PM-2. Local data and Mental State | Migrate SQLite. Add repository methods, section views, evidence, manual check-ins, timeline, correction and offline help. | Two opposite feelings on one day survive restart. Missing days stay blank. Help works with networking disabled. |
| PM-3. Remote-only conversation | Replace local chat, routing and Yapping inference. Add validated tag output, staged recall and reviewed main requests. | The cross-topic example selects Career and Relationships only. A deeper follow-up adds new evidence. A topic switch stops expansion. |
| PM-4. Session processing | Implement independent summary, extraction, mental-state and consolidation tasks plus local validation, reversible commits and manual fallback. | Continue adds only later turns. Duplicate completion, cancellation, partial failure and stale edits cannot corrupt the model. |
| PM-5. Cutover and compatibility | Remove remaining Ollama probes, model lists, fallback paths, local inference dependencies and UI. Preserve phone request shapes and update documentation. | Desktop starts with no local models. No runtime path invokes local inference. Existing phone clients never silently upload a local-mode request. |
| PM-6. Verification and tuning | Exercise lifecycle, privacy, support wording, speed and concurrency using synthetic profiles. | Publish measured trade-offs, known limitations and a repeatable demo. No claim of clinical accuracy or faster responses without evidence. |

### Cutover details

- Replace Ollama-specific error and cancellation imports in shared jobs, router and provider code with provider-neutral types before retiring the client. Remove startup checks, retry fallbacks, packaging hooks, setup instructions and obsolete preferences. Do not uninstall user software or delete model files. Keep old transcripts readable.
- Update the [phone bridge](../../app/phone_api.py) without repurposing the legacy local-model setting as remote consent. Keep legacy fields readable, expose unavailability honestly and reject unsupported local inference requests with a clear explanation. Preserve existing reviewed single-provider paths where representable. Where the installed phone cannot represent two approvals, skip optional helpers or require desktop review. Never bypass approval to achieve parity. Track this in the [feature ledger](../feature_parity.md) during implementation.
- Keep existing formal and Yapping sessions distinct. If a provider thread cannot resume, offer manual writing or a separately approved new session. Do not create a replacement silently.
- Update the [user guide](../../README.md), [architecture](../architecture.md), [design decisions](../decision.md), [UI specification](../UI%20design.md) and [roadmap](../roadmap.md) when behavior actually changes.

### Required focused checks

Use temporary databases and fake providers that record synthetic requests. Run focused unit checks for each slice and targeted integration checks across the affected boundaries. Reserve end-to-end runs for explicit requests.

- Mixed providers, unsupported effort, unverified Astra, legacy settings, session-only restrictions, cancelled consent, declined main after tagging and no helper thread leakage.
- No matches, multiple matches, follow-up pronouns, duplicate links, deselection, exact size boundaries, oversized archives, corrected excerpts and a user requesting all history.
- Historical, quoted, negated, third-person and current self-harm language, ambiguous distress, offline support, no automated contact and no dismissive celebration after mixed reports.
- No Mental State leakage through summaries, general memory, tagger, diagnostics, exports or another provider. No writes from Yapping. No session-only data on disk without explicit save.
- Commit replay, Undo after later edits, restored backup, partial extraction failure, deletion of a cited source, and active edits from another device.
- Startup, ordinary chat, remote failure, manual completion and phone compatibility with every local inference path unavailable.

**First review demo** — Use a fictional profile with three sections and two check-ins. Show the two Settings rows, the precise helper input, the two-tag result and a short main preview. Ask a follow-up about graduation and show exactly which older entry becomes eligible. End the session, inspect the evidence and emotional timeline, then undo. Repeat offline to demonstrate what remains private and usable.
