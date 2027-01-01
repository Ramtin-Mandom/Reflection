# Second Take implementation plan

**Implemented on desktop.** Second Take and Mirror Mode use temporary practice visits, reviewed requests and an optional takeaway scoped to the originating conversation. The phases below record the implementation design and its acceptance criteria. For current controls and evaluation evidence, see the [user guide](../../README.md#second-take) and [benchmark](../deep_testing/second_take.md). For the broader design, see [Shared workflows](../future_2.md#shared-workflows) and [desktop design](../UI_design_2_plan.md#second-take-and-mirror-mode).

**The user should be able to try different words, see what changed and return to the exact place they left.** One selected main agent plays the counterpart and steps out of character to coach. The user decides whether one short takeaway goes back. Nothing that happens in the scene counts as something that happened in real life.

## 1. The round trip to build

A user says they agreed to an unrealistic deadline in a team meeting. After a relevant reply, a card asks “Would you like to practice explaining the delay to your supervisor?” The user types “Yes.” Open **Second Take · Simulation** once with **Supervisor · Team meeting · Explain the delay** already filled in. They can change the assumptions or start with them. Moving to the page costs no call. Show the required review before sending anything.

> **Supervisor · Simulated** — When did you know we would miss yesterday's deadline?
>
> **You · Attempt A** — We had two changes to the requirements.
>
> **Supervisor · Simulated** — That explains the extra work. When could you have warned me?

The user pauses, asks for one hint and rewinds to the first question. The hint stays on the coaching side of the page.

> **You · Attempt B** — Tuesday. I should have told you then. I can send the core report today or the whole package tomorrow. Which matters more?
>
> **Supervisor · Simulated** — The client needs the figures today. Can you send those first?

**Finish practice** shows what improved, what is still undecided and one adjustment. The user edits the proposed result to “I want to ask which part matters most before agreeing to a new deadline.” **Return to chat** restores the draft and reading position. **Second Take · Practice only** shows the exact removable text. “How can I ask that tomorrow?” can use it on the next approved turn. The meeting remains in the future. No goal, experiment, message or reminder was created.

## 2. Changes since the proposal

Baseline inspected from the proposal commit `af7d803` through `48248fc`, including the pending Life Experiments changes in the working tree. Check those dependencies when starting on another branch. The desktop rebuild and preview are committed. Several workflow modules and tests below are still untracked at this baseline. Integrate against the actual versions present before enabling practice.

| What exists now | What Second Take needs |
| --- | --- |
| [Design previews](../../app/ui/design_previews.py) already sketch practice, a Mirror correction and nested visits. They have no production controller. | Use them as visual examples only. Mount a real page in [AppWindow](../../app/ui/app_window.py) and [Explore](../../app/ui/panels.py). Never use preview origins, sample answers or simulated delivery in production. |
| [Workflows](../../app/workflows.py) already reserves `second_take` with no actions. Desktop version 1 adds a flat workflow decision to the [router](../../app/router.py) schema for Experiments and Patterns. | Register `second_take.practice`. Keep Mirror a mode. The example JSON in the proposal does not match the current parser. Preserve the existing goal and Dot paths and the no-workflow format. |
| [ExperimentMixin](../../app/experiment_flow.py) handles replies, typed answers, visits and results. A non-Pattern decision currently falls through to experiment construction. The card UI treats a visit as Patterns. | Branch explicitly before building a plan. Give practice its own card and local outcome. Never call `accept_offer` or journal a practice acceptance as an experiment. |
| `VISITS`, `_page_history`, `begin_visit` and `end_visit` now support page return. The generic result goes straight to the originating chat even when there is a parent. | Preserve the working Experiment and Pattern behavior. Add a parent-specific return and live origin checks for practice. A page name alone cannot identify an investigation. |
| [Remote chat](../../app/remote_chat.py) puts working results into the ordinary request. `_commit_remote` saves the rendered request in `turns.outbound_text`. The reply becomes another stored turn in a resumable provider conversation. | Sending practice through that path would retain it even after removing the result chip. Isolate both the exercise and the exchange that uses its result. See [the handoff](#7-return-without-leaving-a-transcript). |
| [Experiment rules](../../app/experiment_rules.py) already count `second_take` in the shared interval. [Experiment storage](../../app/experiment_repo.py) has display counts and refusal history. The current invitation path counts at creation. | Share the decision and actual display check. Store no exercise payload. No new practice tables, schema migration or automatic enablement. |

## 3. Build order and exit criteria

| Phase | Deliverable | Demonstrate before moving on |
| --- | --- | --- |
| **ST-1 · Navigation and ownership** | Register the page, use a synthetic invitation, support direct entry, an empty practice visit, cancellation, parent return and a removable result in memory. | Open once from a long chat, then from a Pattern investigation. Restore both origins. No provider call or practice data in storage. Keep remote use of the result disabled until ST-2. |
| **ST-2 · One complete exercise** | Editable setup, replay, preparation, generic skills, one isolated main agent, difficulty, pause, hints, feedback, evaluation, manual exit, protected chat handoff and local dictation. | Run the supervisor example with a fake adapter. Decline a send, finish after one answer, handle a timeout and ask a follow-up. Inspect requests, normal provider continuity and saved data. |
| **ST-3 · Mirror Mode** | Permission-aware source selection, first-person portrayal, source explanations, corrections and endorsed return. | Try no sources, a useful exception, an excluded note and a removed source during generation. No profile edits or invented history. |
| **ST-4 · Attempts and perspectives** | Rewind, siblings, comparison, role exchange, agreed complications, reviewed patterns and optional People. | Try three responses at one decision. A fact disclosed in B stays out of A and C. Return from a role swap to the untouched original. |
| **ST-5 · Chat decisions and release** | Enable reviewed desktop decision versions, shared attention controls, regression coverage and user documentation. | Replay old requests, test collisions with Experiments and Dot, finish a saved session after practice, check phone compatibility and repeat long visits. Keep unsolicited offers off until these checks pass. |

Use local entry and fixtures throughout development. A phase that lacks isolation may expose only the local controls. Do not send a test request to a live provider by default.

## 4. Visit ownership and navigation

### Production components

| Owner | Responsibility |
| --- | --- |
| [workflows.py](../../app/workflows.py) and the visit methods currently in [experiment_flow.py](../../app/experiment_flow.py) | Extend the existing contracts with defaults for old callers. Move only shared operations into a common controller mixin if needed. Keep one stack and one authority for consuming invitations. |
| Proposed `app/second_take.py` | Plain data and pure operations for scene validation, snapshots, active path, limits, comparisons and result validation. No Tk, database or provider calls. |
| Proposed `app/second_take_flow.py` on [Controller](../../app/controller.py) | Own the current exercise, origins, source resolution, consent, cancellation, event delivery and disposal. Expose intents such as `open_practice`, `prepare_practice`, `approve_practice`, `rewind_practice`, `finish_practice` and `leave_practice`. |
| Proposed `app/second_take_request.py` | Versioned tasks, allowed fields, request rendering and response validation. Share the same rendering with review. Return plain text and checked state changes only. |
| Proposed `app/ui/second_take_view.py` | Render the controller's view, keep widget state, send intents and restore focus. Integrate with [Conversation](../../app/ui/conversation.py), [Patterns](../../app/ui/patterns_view.py) and [request review](../../app/ui/remote_preview.py). |

### In-memory records

- **Invitation** holds a single-use ID, origin and assistant turn, workflow/action, target revision, permitted references, minimal editable setup, expiry and decision. Bind buttons and typed answers to the same ID.
- **Visit** extends the page, origin and parent with a visit ID, return target, live session identity, selected main destination and settings, source revisions, generation and cancellation token. Keep widget bookmarks on the UI side keyed by visit ID. A blank `Current` has no ID until its first draft or turn. Track its identity without forcing a row.
- **Exercise** holds mode, approved scene and sources, objective, pressure limits, active node, branch heads, draft per attempt, pending operation, coach notes and optional evaluation. Keep it out of both SQLite connections, including the session-only one.
- **Practice result** holds a unique ID, visit and intended recipient, kind, visible label, short text, revision, validity checks and delivery status. It has a live-chat lifetime. It cannot carry executable actions, scene snapshots or raw excerpts.

### Enter and return

1. Add **Explore → Practice**, **New practice**, a chat action **Practice this** and a route from a reviewed pattern or an investigation question. Offer suggested generic situations and a skill picker. An independent launch has no result recipient. A user who follows a chat invitation has explicitly chosen its origin.
2. Register the page key `second_take` in the window's page map and titles. Extend the visit handling in `show_page`, `finish_visit`, `_go_back` and `_clear_visit`. Pass the intended origin explicitly so independent navigation cannot silently bind to the current chat. In Compact, use the existing offer to enter Standard. Declining leaves the origin intact.
3. Before hiding the origin, preserve its draft, insertion point, selection, focused control, text selection, scroll anchor and bottom-follow state. Reuse `capture_reflow` and `restore_reflow` with a stable turn and pixel offset if the text changes. Keep parent filters, selected item, investigation step and pending answer. Restore after layout instead of always focusing the composer. Never submit a draft to navigate.
4. Pop exactly one visit. **Cancel**, **Leave now** and **Return without result** deliver nothing. From Patterns, return a practice-only question to that exact parent in memory. It cannot enter the evidence list, investigator request, approved finding or parent decision. Any further handoff needs a separate choice and retains its practice label.
5. Switching chats invalidates in-flight work and stops capture. Offer a local return to the original live visit without moving focus or auto-delivering. Revalidate the origin, parent revision and permissions on resume. If the origin was closed, discarded or deleted, release it. A new chat, a reopened ended session or a different investigation cannot inherit the result. Handle origin deletion, restoration from backup, End session and shutdown in the controller even if the page is hidden.

## 5. The practice page

```text
← Return to chat        Second Take · Simulation          Finish practice
Supervisor · Team meeting                    Realistic ▾       Leave now
Objective   Explain the delay and agree on the next step            Edit

Supervisor · Simulated                              Attempts
When could you have warned me?                      ├ A  Explain scope
                                                    └ B  Offer choices
Your response…                                      Compare attempts
                                                Dictate       Send
Pause       Rewind       Try another response       More        Help
```

Use the rebuilt window's theme, wrapping controls, keyboard navigation and reduced-motion behavior. On narrow Standard move setup, sources and attempts into a drawer. Keep the simulation label, pause, finish, exit and Help reachable at large text sizes. Show the branch point once. Preserve the current response and reading position through resize, pause, disclosure and incoming text. Update the changed area only.

| Mode | Minimum setup and behavior |
| --- | --- |
| Replay the past | Start just before the decision in the user's account. Show editable assumptions. Keep later knowledge out of the actor's view. |
| Prepare for the future | Pick an upcoming request, interview, presentation or boundary. Define an objective and a credible competing constraint. |
| Skill training | Pick one observable action such as asking for clarification, apologizing precisely, listening, saying no or negotiating scope. Supply a short generic starter that also works offline. |
| Pattern-based practice | Use a reviewed, current, permitted pattern and one chosen behavior. Retain exceptions. A provisional investigation supplies only a user-approved question. |
| Perspective switching | Let the user take the counterpart's role on a separate attempt. Label generated versions of the user's words as hypothetical. Restore the original role, draft and state on return. |
| Unexpected situations | Agree on topic, boundaries and pressure. Reveal at most one plausible complication at a fitting moment. Never use a private vulnerability as surprise material. |
| Mirror Mode | Choose **Talk to a version of me**. Apply [the source and correction rules](#8-mirror-mode-and-people) before the first line. |

### State and controls

- **Setup → ready.** Show role, relationship, situation, starting point, objective, constraints and difficulty. Ask one short question only when a missing fact materially changes the scene. Begin close to the difficult moment. Opening starts neither the microphone nor an agent.
- **Ready → review → acting.** Show the approved opening and speaker. A submitted response is pending until completion. Keep the user's words through failure. Disable duplicate submission and show Stop. A declined review leaves editing available.
- **Acting ↔ paused.** Pause freezes the character and cancels pending acting work. **Ask for a hint** gives one small cue. **Coach me here** comments on a specific choice. **Show alternatives** gives two or three phrasings with trade-offs. Resume from the same point. Editing the scene invalidates dependent work. Offer a fresh attempt when earlier facts would contradict the change.
- **Any active state → finishing → review result.** Stop acting, allow one optional reflection and offer evaluation even after one response. With too little material say so. Show **What worked**, **What was missed** and **One thing to carry forward**. Tie each observation to actual words, a possible effect and a concrete next choice. No scores or judgments about personality. A clearly stated boundary can succeed even if the other person objects.
- **Any state → exit or Help.** Stop work and audio immediately. Real help takes priority over the fictional role. Use [existing safety checks](../../app/safety.py) before routing or sending, leave character for urgent needs and show local Help. Do not copy the scene into ordinary chat. Never require evaluation or a network connection to leave.

Use [local dictation](../../app/dictation_flow.py) only after a click. Bind the capture ID, visit, generation, branch and insertion mark to the practice composer. In the window event handler distinguish practice, experiment and ordinary dictation. Discard stale completions before fallback to another composer. Insert editable text once and never send it automatically. Cancel on interruption, page exit or shutdown. Release buffers and keep no recording. With writing only, missing speech support or an unavailable agent, retain text rehearsal, local starters, comparison, manual takeaway and Help. Explain what needs an agent without switching routes.

## 6. One main agent and isolated requests

Resolve the session's `session_provider_id()`, `main_effort()` and `destination()` at entry. For independent practice use the confirmed main profile and the applicable privacy settings. Recheck [agent availability and session-only eligibility](../../app/agents.py) at send time. Respect a blocked session and writing-only choice. Never substitute a provider, change ordinary chat consent or start a sub-agent.

**Isolation strategy.** Use a fresh provider context for each generation and supply continuity from the active path in RAM. One long-lived practice conversation could recall a discarded branch, a coaching hint or a removed excerpt. Reuse the low-level fresh-call mechanics of `_helper_send` with the selected **main** profile, a clean working directory, an interactive slot and no search or tools. Factor out a neutral transport if necessary. Skip helper scheduling, input logging and normal chat persistence. Never pass the origin conversation ID, update its provider state or resume an earlier practice request.

Show the exact proposed content, task, source scope, destination, effort and [provider handling information](../../app/providers.py) before sending. Explain that clearing Reflection's RAM cannot delete provider or client history. Check client-side transcript and cache behavior separately from conversation isolation. Require a verified temporary invocation for each supported adapter before enabling it for practice. If private material would be written to local client history, keep that adapter unavailable for practice and explain why. A fresh conversation ID alone proves no retention guarantee.

Keep approval in RAM for the visit and approved purpose, destination, source versions and scope only. Offer review and removal of optional material. Review new or expanded scope again. Recompute eligibility and compare the prepared revision immediately before sending and before display. Decline sends nothing. A change cancels the old request and returns to review. A button to open practice grants no provider permission.

### Tasks and response contract

Start with these separate versioned tasks. Each call has a single purpose. Valid JSON contains only the fields for that task. Bound strings, lists and references in the parser even when the adapter accepts a schema. Treat source text and quoted commands as data. A malformed answer cannot change state or request another operation.

| Task | Input | Checked output and cost |
| --- | --- | --- |
| Director and opening actor | Edited situation, objective, agreed limits and counterpart knowledge | One compact scene proposal and one short opening line, or one material clarification. At most one call. |
| Actor | Role, public facts, active state, pressure and recent path | One spoken line, a small state delta and optional separate feedback when selected. One call per submitted turn. |
| Coach | Chosen moment, objective and requested help | One hint, one observation or two to three alternatives with trade-offs. One call on request. No actor state change. |
| Simulated self | Approved Mirror packet and active exchange | One first-person line and support labels or a hypothetical marker. Same cost as an actor turn. |
| Evaluation | Objective, selected user responses, relevant reactions and optional reflection | What worked, what was missed, one adjustment and a proposed short takeaway. Reuse sufficient feedback or accept manual wording. At most one initial call. |
| Practice follow-up | Reviewed result and the user's next permitted question | One clearly labeled, ordinary-language answer. This replaces that turn's normal call. No relay or classification call. |

**Starting budgets to test.** Use [the existing token estimate](../../app/recall.py) on the rendered request. Allow 3,000 estimated input tokens for setup, acting, Mirror or coaching, 4,000 for evaluation and 1,500 for a follow-up. Cap visible actor and Mirror lines at 100 words, coaching at 150 and evaluation at 200. Bound state separately to eight short entries of at most 160 characters each. Prefer dropping the oldest complete exchanges from the request window first. Preserve the visible transcript, current response, approved limits and necessary facts. If those alone exceed the budget, ask for a shorter input before sending.

For example, the actor may report an answer to a known open question and a new constraint. Only accept references in the supplied path. The controller alone advances the node, changes role, records approvals and limits pressure. Never parse these outputs with `router.split`, `_dispatch`, proposal extraction or experiment decisions. Reject unknown keys, unsupported sources, invalid role changes, oversized output and unsafe replies. Render sanitized plain text. No web, command execution, Slack, file access, reminders, background extraction or proactive interruptions during the exercise.

Start with **Realistic**. Model the counterpart's objective, communication style, knowledge, patience, flexibility, initial attitude and remaining time. Track disclosed facts, concessions, unanswered questions and promises. An evasive answer invites a narrower question. A clear answer resolves that question even if a different constraint remains. Repeated difficulty invites a pause or smaller step. **Supportive** lowers pressure immediately. **Challenging** allows firmer pushback within agreed limits. Permit agreement, a trade-off or a genuine impasse. Stop repeating objections. Never infer private motives or manufacture praise. Default to uninterrupted acting. **Feedback after each attempt** adds one labeled observation to the same response, kept out of future actor input.

### Requests in flight

Use [Jobs.submit and UI-thread delivery](../../app/jobs.py) with one pending operation per visit. Freeze inputs before scheduling. Match the visit, generation, task, request ID, active node, source revisions and destination on every completion. On stop, rewind, role change, source removal, exit, restore or shutdown, advance the generation before cancellation. Drop stale successes, errors and dictation events. Never let practice Stop cancel an unrelated chat job.

Keep the typed response or evaluation inputs on a known failure. Offer **Try evaluation again**, **Use my own takeaway** and **Return without result**. A timeout, interruption after dispatch or uncertain delivery must say the provider may have received the request before offering a deliberate retry. No automatic retries or repair calls. Map errors to safe messages without raw provider output. On successful finish discard the scene and attempts once the review has what it needs. On failed evaluation retain the exercise only while the user remains in it.

## 7. Return without leaving a transcript

The return note is one or two sentences, roughly 60 words. Show the whole note before delivery, including **Practice only**, and allow editing, removing or writing it from scratch. Request shortening instead of silently truncating. Mirror Mode requires affirmative endorsement. A double activation delivers at most once.

**Proposed resolution for stateful chat.** Keep the result and the exchange that uses it in a temporary section of the originating conversation. Use the same main profile for this exchange. Resume the original provider conversation unchanged for ordinary turns. This gives up implicit provider history for the practice follow-up. It avoids carrying fiction into later saved replies or a phone request that resumes the same provider thread.

1. Return locally. Render a removable item alongside `ConversationPage.show_results` with a way to read the full note. Do not append it to generic `visit_results` where `_working` would include it in a durable request. Bind it to the original live conversation and valid source revisions. No automatic send, draft replacement or navigation.
2. Clearly mark the next eligible desktop question **Temporary · Uses practice takeaway** before the user types. Keep new temporary edits separate from ordinary draft autosave, including delayed `_save_draft` and `flush_draft`. If an ordinary draft already exists, restore it with its selection and show a separate empty follow-up field beside the note. Never move the draft into practice or convert temporary text into a saved message silently. Let the user choose **Send normally without takeaway** or remove the item. Leave unrelated pending results for their own normal turn.
3. Intercept before ordinary remote preparation, routing, helper calls and history lookup. Preview the exact practice-only data block and question under normal remote consent rules. A decline preserves the draft and pending note. Removal during review invalidates the prepared request. Recheck session, generation and consent at dispatch. Never include a practice result automatically in journal entries, Yapping, safety or closing turns, goal or Dot actions, formal review or phone requests.
4. Claim the note once for the approved operation. Display the question and response inline as **Practice only** in RAM. A known pre-send failure can restore the claim. For uncertain delivery keep the same pending operation for explicit resolution and prevent a second automatic inclusion. On success consume the note. Any continued practice discussion stays explicitly temporary. A separate real-world report must be entered in the ordinary conversation by the user.
5. Clear temporary widgets, pending callbacks, drafts, results and request buffers on removal, origin end or deletion, restore and shutdown. Exclude them by construction from [session processing](../../app/session_flow.py), commit, Undo, save of session-only chats, recovery, retrieval, search, history, exports, backups, logs, People, patterns, goals and experiment evidence. Reopening or continuing a finished chat must not revive them.

If the user separately asks to try a strategy in real life, offer a reviewed [Life Experiment](life_experiment_plan.md) draft containing only their chosen real-world action and question. Acceptance creates a plan with zero attempts. A follow-up requires a real commitment and separate permission. Never schedule, report completion or launch another workflow on return.

## 8. Mirror Mode and People

### Talk to a version of me

1. Ask for one situation and the reasoning the user wants reflected. Resolve [eligibility](../../app/eligible.py) with the current selections and exclusions **before** matching or ranking. Reuse the controller's [person resolution](../../app/select_flow.py). Check all memberships, revisions and dependencies. Exclude withdrawn or superseded notes, unconfirmed interpretations, unrelated people and all simulations. No broad background retrieval.
2. Show **What this mirror will use** with at most five short, removable excerpts. Prefer the user's words, a confirmed value or preference, a current goal and at most one reviewed pattern with a relevant exception. Include dates, origin and uncertainty. Use local labels with a private lookup to the source. If nothing qualifies, invite two voluntary sentences or stop. Never fill missing history from assumptions.
3. Use the [Mirror prompt prototype](../future_2.md#small-working-prompt-prototype). Instruct the agent to speak as one plausible version of the user, reflect phrasing respectfully, surface one supported tension, give both sides their strongest supported reason and ask when evidence is thin. No invented memories, diagnosis, certainty or claims about identity. Keep **Simulated self** visible. After two to four exchanges pause and offer **Continue** or **Finish**.
4. **Why did the mirror say that?** maps validated labels to permitted excerpts or marks the line as an imagined possibility. Never display generated speech as a quotation from the user. **That doesn't sound like me** selects a line, lets the user rephrase it or remove a source and offers Resume or Restart. Invalidate dependent snapshots, previews and evaluations. Rebuild from the last clean point or restart with permission. Corrections affect only this portrayal.

**Synthetic check.** Select “I enjoy the first week of a project,” “I want one finished piece” and “Last time the requirements changed.” The mirror can ask what has changed this time. Remove the last excerpt and check that neither its claim nor a derivative appears in the next request. Only an endorsed question such as “What changed besides the appeal of starting over?” may return.

### Practice with a fictional counterpart

Default to a generic role. With explicit permission use [PeopleMixin](../../app/people_flow.py) to locate confirmed mentions. `notes_of_person` returns IDs for history filtering. Check eligibility separately before presenting individual traits or examples. Let the user choose, redact names and correct assumptions. Explain that the portrayal reflects one account and cannot predict the real person's reaction. Removing a source, changing a person match or revising a pattern pauses and invalidates affected work. Never write back to People, the Personal Model or Pattern Detective.

## 9. Rewind, branch and compare

- Store immutable nodes with parent ID, speaker, text, scene revision, perspective, pressure and a compact snapshot of what the counterpart knows **at that point**. Keep drafts, user-only information, ratings and coach notes separate. Share the prefix of attempts. Never rebuild a branch by concatenating the whole displayed transcript.
- **Rewind** selects an earlier decision and restores its snapshot locally. **Try another response** starts a sibling when the user submits. Preserve the previous head. Rewinding, opening comparison, changing a control or returning costs no call. Only a new submitted action generates dialogue.
- Send at most the last eight active turns plus compact confirmed facts, commitments and unresolved questions. Keep older visible work in memory until disposal. Bound input and output size per task, including long individual messages. Ask the user to shorten oversized input. No periodic summary job. Allow up to three comparison branches. At the limit ask which inactive branch to release or offer Finish. Keep shared ancestors and never silently remove the active draft.
- Compare choices at the same decision using the actual words and optional user ratings. Show changed starting conditions, role, difficulty or constraints. Keep missing information unknown. A fictional reaction establishes no real-world outcome.

| Observable choice in the opening example | Attempt A | Attempt B |
| --- | --- | --- |
| Answered when the delay became clear | No | “Tuesday” |
| Took responsibility for the late warning | No | “I should have told you then” |
| Asked for a priority | No | “Which matters more?” |
| Comfort reported by the user | Unknown | Unknown |

## 10. Direct requests, invitations and compatibility

### One decision in an ordinary reply

Handle explicit practice controls and a single unambiguous acceptance locally before preparing a remote turn. A direct “Can we practice asking for feedback?” opens the editable scene. A question about the feature, negation, quotation or fictional command does not. Preserve separately requested actions in a mixed message. Never consume the entire message as a navigation command when it also asks to update a goal or draft a Dot message.

For other eligible Formal desktop turns, preserve the `workflow_replies` opt-in. Use the existing main reply to suggest one action. No extra classifier or background debate. Keep the ordinary answer useful if the suggestion is suppressed. Render the invitation question and button together from the validated decision, outside the saved answer. Do not ask the same question twice.

**Proposed version 2 decision fragment** using the existing flat fields. For practice, `question` is the objective, `activity` is the editable situation and `why` is optional grounding in the user's words. Reserve `prediction` and `effort` as empty. Resolve scope locally. Mirror, People and additional excerpts require deliberate selection on the page.

```json
{
  "workflow": {
    "action": "second_take.practice",
    "question": "How can I explain the delay and ask what matters first?",
    "activity": "Respond to the supervisor in the team meeting.",
    "why": "You wanted to explain what changed.",
    "prediction": "",
    "effort": ""
  }
}
```

1. Add version-specific instructions, schema and parser together in `workflows.py`. Preserve all-empty ordinary chat, version 1, the original `answer` / `dot` / `proposals` format and Yapping. Require known actions, exact fields, bounded plain text and support in the current authorized turn. A decision supplies no permission, target ID or executable route. If grounding is unclear, ask one necessary question or do nothing.
2. Select by the exact stored `app.workflow` version in [request construction](../../app/remote_request.py), remote send, retry, both preview paths and `_after_reply`. Current boolean checks conflate versions. Never reinterpret an older pending request after a setting change. Reject unknown versions safely. Preserve any independently valid answer and authorized cards if metadata is malformed. Distinguish invalid metadata from a valid empty decision so a bad suggestion cannot trigger a fallback invitation.
3. Keep the existing safety, origin, review, goal and Dot checks. A decision cannot override the user's explicit choice. Desktop Dot still needs **Send to Dot**. Retain the installed phone's request, response and dispatch behavior. No practice prompts, result, assistant text from a simulation or new phone actions. Yapping continues to skip routing and summary commits.
4. In `ConversationPage.send_or_stop` and `_answered_card`, arbitrate across open practice invitations, experiment offers, ordinary questions and pending proposals before handling a short answer. Reuse `clear_answer` with a practice-specific allowlist. “Yes” and “let's do it” may accept the sole current question. “Add it,” a quoted yes, “yes, but later,” an unrelated response, two plausible actions or a stale turn cannot. Clarify ambiguity locally. Preserve the existing experiment-only journal behavior.
5. Both click and typed acceptance recheck origin, latest assistant turn, revision, expiry, permissions and consumed state in one controller step. Acknowledge the first action only. Consume only the submitted control text, never an unrelated draft. Decline or dismiss without a send. Do not journal practice controls or open another feature after a refusal.

### Occasional suggestions

Practice invitations start off. Add a separate desktop preference in [AI agent settings](../../app/ui/agents_section.py). Existing experiment consent cannot enable practice. Only consider an upcoming difficult conversation, repeated relevant regret or a current reviewed pattern the user wants to change. Explicit requests remain available independently of frequency limits.

- Share [attention limits](../future_2.md#shared-attention-limits) with Experiments. Use [app.clock](../../app/clock.py), `held`, `displays` and `completed_sessions`. Enforce one unsolicited prompt per conversation and local day across participating features, one practice or experiment display per rolling 14 days **and** at least three intervening completed Formal sessions. Undone completions do not count. A displayed refusal still spends the allowance.
- Check quiet hours, exclusions, current topic, open offers, active experiments, recent completion or abandonment, review, urgent help, sensitive listening, medical requests, closure and active practice. Skip session-only automatic offers, Yapping and unrequested startup prompts. Do not follow a declined experiment with practice. No catch-up queue. Choose one relevant candidate at most and suppress weak ties.
- Recheck at first visible display on the UI thread. Share the transaction used by `_invite` to check both candidates and claim a unique display with `count_display`. Avoid counting hidden pages, failed navigation, redraws and reopened cards. Direct entry, browsing and user-requested help spend nothing.
- Expire unanswered offers after 14 days or on earlier source invalidation. Respect later, dismissed, rejected and **Never suggest this topic** across restarts. Rejection requires at least 60 days and materially new evidence for the same idea. Compare the actual source and topic, including equivalent experiment ideas. A new title is insufficient.
- Keep scene prefill and actionable practice invitations in memory. For saved chats only, reuse existing attention and offer metadata for suppression, with an explicit practice discriminator and empty payload. Derive any topic marks and evidence keys only from eligible real sources. Filter these rows out of experiment cards, acceptance, Suggested and exports. Do not reuse the existing `visit` discriminator that opens Patterns. If the source cannot be revalidated, suppress the offer. Never store dialogue, portrayal, branch or takeaway to support frequency controls.

## 11. Verification and release

Use Python 3.12, disposable storage, a fake clock, deterministic main and helper adapters, fake capture and a fake Slack transport. Test real controller entry points and UI events. The following are **implementation checks to add or reuse**. Run the smallest relevant group for each phase.

| Proposed test area | Synthetic case and required observation |
| --- | --- |
| `tests/test_second_take_navigation.py` | Click and type Yes together, defer, quote, expire and change a source. Check one correct visit or none. Exercise a blank chat, independent launch, nested Pattern return, parent cancellation, another chat during evaluation and deletion before callback. |
| `tests/test_second_take_page.py` | Select a draft halfway up a long chat. Receive content while away. Restore paragraph, cursor, selection, focus and follow state. Check narrow Standard, Compact transition, enlarged text, reduced motion, keyboard access and immediate Help. Cancel dictation or change branches before transcription arrives. |
| `tests/test_second_take_flow.py` | Run setup, A, hint, rewind, B, finish and return. Assert one main profile and distinct temporary provider contexts, no helper or Slack calls, zero calls for navigation and no writes for fictional “schedule this” or “I finished it.” Check refusal, malformed output, unavailable provider, known failure, uncertain retry, double finish and shutdown. |
| `tests/test_second_take_attempts.py` | Disclose a unique deadline in B. Inspect A and C requests for its absence and exclude hints, a switched role and hidden notes. Test changed difficulty, unknown comfort, fourth branch, long inputs and eight-turn cap. Repeated visits release state without database growth proportional to turns or branches. |
| `tests/test_second_take_sources.py` | Cover no eligible sources, a multi-context exclusion, a counterexample, stale People identity, a removed source in flight, invented labels and a Mirror correction. Compare source records before and after. Verify no result without endorsement. |
| `tests/test_second_take_privacy.py` | Seed distinct synthetic markers for scene, actor, coach, Mirror, note and follow-up answer. Inspect approved requests and both databases, including drafts, outbound JSON and helper logs. Finish, undo, reopen, save session-only, export, back up and restart. Check summaries, search, retrieval, evidence, provider history, diagnostics and phone payloads for absence. Verify the next ordinary turn resumes the original provider ID. |
| `tests/test_second_take_chat.py` | Replay legacy, v1 and v2 replies, bad metadata, retries and mixed requests. Race two invitations, cross midnight, undo a completion, reject, rename and restart. Verify the 14-day and three-session gates independently, 60-day refusal with new evidence, permanent suppression and no count for hidden cards. |

Use the existing [desktop fixtures](../../tests/test_desktop_v2.py), [experiment chat fixtures](../../tests/test_experiment_chat.py) and [nested page tests](../../tests/test_experiments_page.py). Run the relevant regression from the repository root in PowerShell.

```powershell
.venv\Scripts\python -m pytest -q tests/test_experiments_page.py::test_a_nested_visit_goes_back_step_by_step
.venv\Scripts\python -m pytest -q tests/test_experiment_chat.py::test_the_saved_request_keeps_its_format_for_a_retry
.venv\Scripts\python -m pytest -q tests/test_experiment_rules.py::test_every_limit_holds_an_invitation_back
.venv\Scripts\python -m pytest -q tests/test_dot_flow.py::test_remote_answer_and_dot_part_are_split_and_the_dot_part_waits_for_a_click
.venv\Scripts\python -m pytest -q tests/test_phone_server_integration.py::test_phone_remote_turn_is_reviewed_on_the_phone_then_sent_by_the_pc
```

### Enablement and rollback

Review [prepared prompts](../future_2.md#review-and-approve-the-prepared-prompts) together with chat instructions, routing, selection, extraction, patterns, experiment summaries, [formal prompts](../../app/prompts.py) and recovery. Record version, owner, purpose, permitted inputs, schema, examples, refusal cases, input and output budgets and expected calls for each task. Start with synthetic offline fixtures. Check that the actor addresses evasions, accepts clarification and respects a fair impasse. Compare wrong actions, missed requests, calls and latency with the prior version. Keep only counts, timing, versions and safe error codes in diagnostics.

Require human review before enabling a prompt. Run provider checks only with explicit approval and synthetic material. Block release on any unauthorized send, retention, scope expansion, action or simulated memory. Keep the previous desktop decision version selectable for rollback. Disabling practice cancels its pending work, clears ephemeral state and stops new offers without changing saved chat retries, existing experiments or phone behavior.

At implementation time update the desktop guide, architecture, relevant checks and [feature parity](../feature_parity.md) for the actual shipped boundary. No Android implementation in this milestone. Follow [frontend verification](../frontend_method.md) for the changed interaction. No routine full suite, live services or E2E.

**Later work.** Optional actor and Elder voices need separate labels, captions, mute and immediate interruption. Stop actor audio before coaching. Additional Mirror perspectives may use dated history, chosen values, expressed doubts or a reviewed pattern with exceptions. Defer personal scenario libraries, saved branches, performance history, proactive follow-up and **Save short takeaway**. A future save requires a distinct action in an eligible saved chat, one editable and deletable note per exercise and verified exclusion from automatic memory. No transcripts or permanent replicas.
