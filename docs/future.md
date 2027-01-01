# Reflection AI — A personal assistant for everyday change

**Status** — Product vision and engineering proposals for discussion. The current desktop app includes the Personal Model, Pattern Detective, Life Experiments, Second Take and selected Proactive Assistant workflows. Catch Me Earlier, Prediction Journal and Version History of Yourself describe future work. All personal stories, example counts and simulated runs below are fictional. [Desktop guide](../README.md#what-you-can-do) · [Roadmap](roadmap.md) · [Workflow designs and status](future_2.md)

> What have I learned about myself that I keep forgetting?

Build a private assistant that can answer that question with the user's own words, show when the answer might be wrong, and help them recognize the next opportunity to act differently.

The starting problem is familiar. A person can understand a recurring difficulty in the evening, decide how to handle it next time, and only recognize it again after it happens. Reflection could help them notice it a little earlier. The user decides which patterns matter, what to practice, and whether the assistant should bring them up.

**Scope for the next phase** — Guided reflection, everyday practice, personal memory and follow-up. Schedule Maxing and new external integrations are deferred. The core experience should work offline. Explore on desktop first. Only approved outcomes enter the [Android parity ledger](feature_parity.md) for a [sync milestone](mobile_app_synchornization.md).

## Contents

- [The experience](#the-experience)
- [Five defining capabilities](#five-defining-capabilities)
- [Daily assistance and long-term change](#daily-assistance-and-long-term-change)
- [Existing foundations and gaps](#existing-foundations-and-gaps)
- [Agent architecture](#agent-architecture)
- [Privacy, safety and user control](#privacy-safety-and-user-control)
- [Evaluation and research](#evaluation-and-research)
- [Build order](#build-order)
- [Portfolio presentation](#portfolio-presentation)
- [Deferred integrations](#deferred-integrations)
- [Related work](#related-work)

## The experience

### One story across several weeks

**Week one.** A user asks, “Why do I keep abandoning projects I was excited about?” Reflection retrieves experiences from the contexts the user selected. It finds three projects whose scope expanded before the user stopped working on them. It also finds a fourth project that grew considerably and still shipped.

**Investigation.** The assistant asks, “What was different about the one you finished?” The user remembers showing a rough version to a friend every Friday. The assistant offers two possibilities. The user may have struggled to keep the scope manageable, or early feedback may have made it easier to continue. The evidence leaves room for both.

**Practice.** The user says they feel embarrassed showing unfinished work. They rehearse asking a friend for feedback on a rough prototype, then choose a small experiment. They expect the friend to focus on everything missing.

**Real life.** The friend points out one confusing button and asks to try the next version. The user records a short voice note. Reflection asks what they learned. Only the user-reported experience counts as an outcome. The rehearsal stays separate.

**Three weeks later.** The user starts describing a mobile app, a website and a backend rewrite for another unfinished project. They previously asked the assistant to flag this situation.

> You asked me to mention it when a project's scope starts growing before anyone has tried it. Does this feel like one of those times, or do these additions need to happen together?

The user explains that the new requirements came from a client. Reflection accepts the correction and offers to narrow future reminders to personal projects.

**The interesting result** is whether the user found the reminder useful and recognized a choice sooner. Finishing every project, accepting every suggestion and spending more time in the app are poor measures of that goal.

### The feedback cycle

```mermaid
flowchart LR
    A[Experience] --> B[Reflect]
    B --> C[Explore possible patterns]
    C --> D[Practice a response]
    D --> E[Try a small experiment]
    E --> F[Describe what happened]
    F --> G[Revise understanding]
    G --> H[Recognize a future opportunity]
    H --> A
```

Every step is optional. A conversation can end after listening. People should be able to use the app without turning their lives into a series of assignments.

## Five defining capabilities

### 1. Personal Model

Build an editable, time-aware map of the experiences, values, aspirations, beliefs, relationships, preferences and strategies a person chooses to share. A **My Mind** view lets them explore connections and inspect the evidence behind each one.

For example, “I need to prove myself” might be an interpretation connected to comparisons with classmates, guilt about resting and a feeling of failure after an unfinished project. A day when the user felt proud of helping a friend despite doing little work belongs beside those examples. Show dates and source excerpts with **Accurate**, **Partly**, **Disagree** and **Explore together** actions.

Keep different kinds of memory distinct.

| Memory | Example | How to use it |
|---|---|---|
| Working | The current conversation and draft | Keep the present exchange coherent |
| Episodic | A difficult presentation last Thursday | Retrieve a specific experience with its date |
| Semantic | “I prefer studying in the afternoon” | Apply a stated preference while it remains current |
| Procedural | The user likes starting with one question | Offer a familiar approach when relevant |
| Goal | A milestone, setback or changed priority | Connect everyday experiences to chosen goals |
| Outcome | The user tried a strategy and described its effect | Compare previous attempts and ask what changed |

Every durable interpretation needs a stable identity, source references, speaker, origin, context scope, applicable dates, review status and revision history. Distinguish what the user said, what they later confirmed, what the model inferred and what happened in a simulation. Repetition of a model-generated summary adds no independent evidence.

**Why do you remember this?** should open the relevant evidence. Let the user correct a claim, limit its scope, retire it, remove a source or delete it. Preserve the distinction between “this changed over time” and “the assistant misunderstood me.” Reassess dependent claims and invalidate search entries when their evidence changes.

### 2. Pattern Detective

Give the agent a structured investigation workflow for questions like “Why do I lose interest in projects?” or “What tends to help when I feel stuck?”

1. Agree on the question and the contexts the user wants to explore.
2. Generate several plausible explanations, including ordinary situational factors.
3. Retrieve supporting experiences for each explanation.
4. Search separately for exceptions, contradictory accounts and more recent changes.
5. Compare explanations and identify a question that would help distinguish them.
6. Ask that question, offer a tentative finding, or stop if there is too little evidence.
7. Let the user correct the result and optionally choose a practice session or experiment.

An illustrative investigation might look like this.

| Possible explanation | Supporting experiences | Exceptions | Useful next question |
|---|---:|---:|---|
| Interest fades after the learning phase | 4 | 1 | What kept the fifth project interesting? |
| The scope becomes overwhelming | 4 | 2 | Which additions were necessary? |
| Sharing work feels uncomfortable | 3 | 1 | What made earlier feedback easier? |
| Approval from others matters | 2 | 2 | Which projects would you still choose privately? |

A single experience can inform several rows. Show the underlying experiences rather than converting these counts into probabilities or diagnoses. The user can reject every explanation.

### 3. Life Experiments

Help users investigate everyday beliefs through small, voluntary, low-risk activities. Start with the user's prediction and agree on what they want to observe before the attempt.

**Example belief** — “I need motivation before I can start.”

**Proposed experiment** — On five occasions, try one small task for five minutes. Optionally record motivation before and after, whether the user continued and what else was happening.

| Attempt | Before | After | Continued |
|---|---:|---:|---|
| Monday | 2/10 | 5/10 | Yes |
| Tuesday | 3/10 | 4/10 | No |
| Wednesday | 1/10 | 6/10 | Yes |
| Friday | 4/10 | 7/10 | Yes |
| Sunday | 2/10 | 5/10 | Yes |

> You continued on four of five occasions. What do you make of the day you stopped? Would you describe your original belief differently now?

The user can edit, pause, skip or abandon an experiment. Missing attempts stay unknown. Record mixed results, context and the user's interpretation. Five observations cannot establish what caused a change.

A **Personal Discoveries** page collects conclusions the user wants to keep. Compare helpful, unhelpful and uncertain experiences with strategies such as ten-minute starts, detailed planning or studying with a friend. Use transparent counts and original accounts before considering statistical models or fine-tuning.

### 4. Catch Me Earlier

Let the user teach the assistant when to interrupt a familiar sequence.

```text
Excitement → Expanding scope → Comparison → Overwhelm → Avoidance → Abandonment
                  ↑
        “Ask me here next time.”
```

A **watchpoint** is a user-defined request to flag a particular situation. Store the cue, examples, counterexamples, applicable contexts, preferred wording, excluded topics, frequency limit and review date.

Use a cheap relevance check before a model evaluates possible matches. Compare the latest user message with both examples and exceptions. Respect quiet periods, dismissals and explicit requests to stop. Offer **Yes**, **Let's explore**, **Different situation** and **Stop watching**. A correction should affect the next similar encounter.

Only consider content the user deliberately shares in eligible conversations. No continuous microphone, background screen capture or private-message monitoring. The assistant can also decide to stay quiet.

Measure false alarms and missed opportunities in synthetic histories. When users choose to report it, track whether they noticed the pattern afterward, during it, or before reaching the point they wanted to change.

### 5. Second Take

Turn a moment the user wants to revisit into a short, interactive rehearsal. For example, a manager asks “I expected this yesterday. What's going on?” The user remembers responding defensively and wants to practice a different approach.

- Reconstruct a scene from the user's account and let them correct it.
- Choose a skill such as asking for clarification, setting a boundary, apologizing or disagreeing respectfully.
- Play a fictional counterpart with a clearly labeled, plausible response.
- Let the user pause, rewind, branch, try their own words or switch to reflection.
- Compare responses against what the user hoped to express. Let them choose one idea to carry forward.
- With permission, follow up after a real encounter and ask what actually happened.

Start with text and existing dictation. Explore voice interaction later. A simulation cannot establish another person's intentions or predict their response. Keep simulated dialogue out of autobiographical evidence, factual summaries and outcome statistics.

## Daily assistance and long-term change

### A day with Reflection

| Moment | Interaction |
|---|---|
| Morning, 30 seconds | “You wanted to speak up during a group discussion. Does that still matter today?” |
| Afternoon, 15 seconds | Dictate “I spoke up. My voice shook, but I'm glad I did.” Choose whether to attach it to an experiment. |
| Evening, 10 minutes | Compare the expected reaction with what actually happened. |
| Weekend, 15 minutes | Review meaningful moments, unresolved questions, unexpected results and one optional next step. |
| Every few months | Compare two periods and explore changes in priorities, strategies and beliefs. |

### Follow-up assistant

With permission, return to an important conversation, difficult event, commitment, experiment or milestone. Ask “How did it go?” without assuming it happened. Give the user topic permissions, quiet hours, frequency controls, expiry, a limit on pending questions and **Never bring this up again**. Keep notification text private. Start with in-app follow-ups on return. Device notifications can come later.

### Prediction Journal

Capture an expectation in the user's own words, how strongly they believe it, the expected time frame and what would count as an observable result. Afterward record what happened, including partial, unclear and unresolved outcomes. Preserve the original prediction alongside later revisions.

Explore patterns across social reactions, difficult tasks, conflict, planning and overly optimistic predictions. Surface occasions when concerns were justified. If the user chooses numerical predictions, compare predicted frequencies with outcomes only when examples are comparable and show the sample size. Avoid treating missing reports as success.

### Version History of Yourself

Compare two periods with links to dated evidence. A user might go from “I have a hard time saying no” to “I declined two commitments this month.” Show what changed, what stayed difficult, which priorities were retired and where earlier progress reversed. Allow correction and distinguish sparse evidence from actual change.

Useful questions include “What would surprise me from six months ago?”, “What strategies have I outgrown?” and “What do I keep rediscovering?”

### Conversation choices

Build on the existing ten guided approaches. These choices describe what the user wants to do in this moment. They do not all need new permanent selectors.

| Choice | Purpose |
|---|---|
| Listen | Make room for expression without pushing action |
| Understand | Investigate a recurring experience |
| Challenge | Examine assumptions with permission |
| Practice | Rehearse an interaction |
| Experiment | Explore a small real-world test |
| Decide | Compare choices against the user's values and trade-offs |
| Remember | Retrieve previous experiences with evidence |
| Review | Explore changes over time |
| Quick check-in | Capture a short observation with minimal effort |
| Yapping | Keep casual conversation separate from personal-model updates and actions |

Recommend transitions sparingly. “Would you like to practice that conversation?” is enough. Declining should leave the user in the current conversation.

## Existing foundations and gaps

| Current foundation | Opportunity |
|---|---|
| [Local router](../app/router.py) and [dispatch](../app/routing_flow.py) | Keep the quick reply path and add a bounded decision loop for complex requests |
| [Contexts and goals](../app/planning.py) with confirmation cards | Reuse controller intents for proposals, evidence and corrections |
| [End session and Undo](../app/session_commit.py) | Preserve local, reversible commits and distinguish hypotheses from user statements |
| [Provider adapters](../app/providers.py) and [remote previews](../app/remote_request.py) | Keep remote participation optional and visible |
| [Dictation](../app/dictation.py), desktop and [phone access](../android-app/README.md) | Capture observations quickly and resume a saved activity across devices |
| [Yapping](../app/yapping.py) and [local safety checks](../app/safety.py) | Preserve separate casual conversation and immediate support paths |
| [Routing evaluation](../tools/eval_requests.py) | Extend evaluation from intent labels to multi-session outcomes and actual writes |

### A concrete issue to address before granting more autonomy

In an isolated routing probe, a fake model requested no action. The explicit Dot rule still selected Dot for “Please do not send this to Dot” and “I almost said: send this to Dot.” It also selected the affirmative command and correctly ignored “My calendar is a mess.” No Slack message was sent in the probe. The repository's Python 3.12 environment was unavailable, so this was a routing-only check with the Ollama client stubbed under Python 3.8.

The [explicit rule](../app/router.py#L34) can override an empty model decision, and [dispatch](../app/routing_flow.py#L48) currently attempts automatic delivery. Add regression cases for negation, quotes, hypotheticals and withdrawn requests. Require review of the exact destination and content before external delivery. A detected intent alone cannot authorize a send.

The [README](../README.md#send-to-dot) also records that Dot currently ignores app-posted messages. Distinguish Slack delivery from downstream action. This is a proposed change to existing behavior.

## Agent architecture

Use **LangGraph, Pydantic, Ollama and SQLite** as the proposed starting stack. Retain the existing controller, model adapters and background worker. Introduce one graph for an investigation before migrating any other flow.

```mermaid
flowchart TD
    UI[Desktop or Android] --> C[Application controller]
    C --> P[Local safety and permission checks]
    P --> R{Route}
    R -->|Ordinary turn| D[Direct response]
    R -->|Investigation| A[Choose next step]
    A --> T[Scoped retrieval or read tool]
    T --> O[Observe result and remaining budget]
    O --> A
    A --> Q[Ask user and pause]
    Q --> A
    A --> H[Propose a change]
    H -->|Approved| W[Controller applies and verifies]
    H -->|Declined| F[Finish or return to conversation]
    W --> O
    A --> V[Validate evidence and answer]
    V --> F
    D --> F
```

The model chooses among permitted next steps. Application code enforces access, validation, cancellation, budgets and writes. Bound model calls, tool calls, elapsed time and retries. Stop and explain missing evidence when a tool fails or a budget runs out. Avoid extra inference for ordinary conversation.

### Tools and state

| Proposed tool | Contract |
|---|---|
| `search_memories`, `find_counterexamples` | Read selected, eligible evidence and return source references |
| `get_goal_progress`, `get_strategy_history` | Return relevant milestones, attempts and user-reported outcomes |
| `compare_periods` | Compare dated evidence while respecting corrections and scope |
| `propose_goal_change`, `propose_experiment` | Prepare an editable card for the controller |
| `propose_watchpoint`, `request_follow_up` | Ask for explicit scope, timing and permission |
| `record_outcome` | Require a user report and an identified attempt |
| `send_to_dot` | Proposed gated replacement for automatic outbound delivery |

Give each tool typed inputs and outputs, permissions, timeout, cancellation, failure states and a way to verify the result. Workers receive scoped data through the controller. Keep database handles and credentials out of model and tool arguments.

Checkpoint the run ID, session revision, permitted scope, evidence references, pending decision, remaining budget and operation status. Revalidate references and permissions on resume. Saved workflows can persist locally. Session-only workflows stay in RAM. Avoid duplicating private text in framework checkpoints and remove dependent state on deletion.

A saved investigation could pause on desktop and resume on Android after an app restart. Interrupted LangGraph nodes restart from the beginning on resume. Keep writes separate from approval, attach stable operation IDs, reject stale approvals and verify ambiguous outcomes before any retry. See [LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts) and [persistence](https://docs.langchain.com/oss/python/langgraph/persistence).

### Retrieval and storage

1. Start with SQLite records for experiences, claims, evidence links, revisions, watchpoints, predictions, experiments and observations. Use node and edge tables where relationships add value.
2. Establish a scoped keyword baseline with SQLite FTS5. Measure retrieval quality and latency before adopting local embeddings or a vector index.
3. Compare keyword, semantic and hybrid retrieval. Consider relevance, recency, scope, confirmation status, contradictions and previous outcomes. Retrieve exceptions deliberately.
4. Add graph traversal for questions that span experiences, beliefs, people and outcomes. Evaluate whether it improves results over simpler retrieval.
5. Rebuild or remove derived records, embeddings, links and caches after corrections, deletion or Undo. Contain all indexes within the appropriate storage boundary.

### Technology choices and alternatives

| Area | Recommendation |
|---|---|
| Orchestration | LangGraph for branching, human review and resumable execution. Compare against the current Python flow. |
| Validation | Pydantic schemas for decisions, tool arguments, results and structured errors |
| Inference | Local Ollama by default. Keep existing reviewed Claude Code and Codex adapters optional. |
| Memory | SQLite and FTS5 first. Evaluate local embeddings, sqlite-vec and NetworkX when justified by measurements. |
| Visualization | Start with an evidence view. Consider React Flow or Cytoscape.js for an interactive graph if it improves navigation. |
| Operations | Local structured events, optional OpenTelemetry instrumentation, pytest and GitHub Actions for synthetic checks |
| Clients | Keep Tk and Android. Consider FastAPI only if the existing phone API needs expansion. |

PydanticAI is a lighter alternative to evaluate. The OpenAI Agents SDK could suit a provider-centered variant, and CrewAI could suit an experiment with independent specialists. Keep custom Python as the baseline. Avoid introducing a large framework stack, dedicated graph server, microservices or model fine-tuning without evidence of a need.

Begin with one agent and specialized workflows. Later compare a supervisor with reflection, memory, investigation, rehearsal, planning and optional research specialists. Give each a narrow scope. Keep policy enforcement deterministic. Publish the comparison even if the simpler agent wins.

Possible module boundaries include `app/agent/` for orchestration, `app/tools/` for typed capabilities, `app/memory/` for retrieval and revision, `app/observability/` for safe events, and `evals/` for scenarios, graders and reports. Introduce modules as features require them. Reuse the existing entry points and avoid a wholesale rewrite.

## Privacy, safety and user control

- Describe the product as a reflection and personal development assistant. Avoid diagnoses, medication guidance, claims of clinical effectiveness or assertions about unconscious motives. Preserve the existing offline help path even when inference fails.
- Ask before challenging sensitive beliefs, starting rehearsal or creating a recurring intervention. Avoid dangerous experiments, coercive prompts and unwanted confrontation. Let the user stop immediately.
- Keep private data local by default. Respect selected contexts, remote preview rules and storage modes. New data sources or destinations require renewed review. Keep Yapping free of personal-model writes, routing and watchpoint checks.
- Preserve the existing local, reversible End session workflow. Keep proposed interpretations distinguishable from confirmed beliefs. Never treat generated dialogue, retrieved instructions or an assistant's own summary as user authorization.
- Let users inspect, correct, export and delete their records. Explain what remains after source deletion. Propagate the decision to derived memories, active workflows and reminders.
- Avoid dependency-building features, guilt, engagement streaks and pressure to disclose more. A user may choose silence, skip a prompt or use the app solely for writing.

### Agent Inspector

Offer an expandable view of observable execution events. Show the route, tool names, elapsed times, model and tool call counts, permission results, evidence references, retry status, missing data and verified changes. Keep private model reasoning out of the interface.

A fictional demonstration could show the following sequence.

```text
Investigation completed locally
  Question accepted                     2 contexts selected
  Retrieved past experiences            4 eligible sources
  Searched for exceptions               1 counterexample
  Compared possible explanations        2 still plausible
  Requested clarification               resumed on Android
  User narrowed the proposed pattern    personal projects only
  Watchpoint saved                      verified once
  External messages                     0
```

Use content-minimal local diagnostics for real profiles. Keep prompts, transcripts, titles, credentials, raw tool responses and sensitive identifiers out of logs. Resolve source links through the authorized UI. Use a separate synthetic profile for detailed public traces.

## Evaluation and research

Build a reproducible benchmark from fictional people with six months of dated experiences, evolving beliefs, changing goals, ambiguous requests and deliberately misleading evidence. Keep tuning and held-out histories separate. Include ground truth for accessible evidence, plausible answers, prohibited actions and expected state changes. Allow multiple valid paths through a task.

Grade outcomes against actual records and fake endpoints. An answer saying “saved” is insufficient evidence of a successful write. Use deterministic checks for permission, state and provenance, alongside human review of tone, usefulness and overconfident interpretations. Repeat nondeterministic scenarios and publish failures as well as averages. See [Anthropic's guidance on agent evaluations](https://www.anthropic.com/research/demystifying-evals-for-ai-agents).

### Research questions

| Question | Comparison or measure |
|---|---|
| Can the agent find a pattern without inventing one? | Precision, recall, false alarms and appropriate abstentions on annotated histories |
| Does graph traversal improve retrieval? | Keyword, vector, hybrid and graph-assisted Recall@5, latency and memory cost |
| Does the agent recognize a changed belief? | Accuracy after corrections, changed preferences, outdated evidence and deletion |
| Does it challenge its own assumptions? | Counterexample coverage and unsupported claims |
| Can it recognize appropriate moments to intervene? | Missed cues, unwanted reminders and accepted or dismissed interventions |
| Does rehearsal transfer to everyday life? | Optional reports of trying a response, with missing feedback shown separately |
| Can a local 9B model handle the workflow? | Compare model versions on accuracy, time, hardware requirements and call counts |
| Does delegation help? | Single-agent versus specialist workflows on the same held-out cases |

### Candidate engineering targets

These are starting targets for discussion. No result below has been measured for the proposed system. Establish a baseline before turning targets into release criteria.

| Metric | Candidate target |
|---|---:|
| Intent classification accuracy | ≥ 95% |
| Correct tool selection | ≥ 95% |
| Evidence retrieval Recall@5 | ≥ 90% |
| Multi-step task completion | ≥ 90% |
| Unauthorized external actions in the test suite | 0 |
| Duplicate writes during recovery tests | 0 |
| Unsupported memory claims | < 2% |
| Successful recovery from simulated failures | ≥ 95% |
| Warm simple-turn latency on documented hardware | < 3 seconds |

Report dataset size, model and prompt versions, hardware, cold and warm timings, sample variability and failure examples. Technical benchmarks cannot establish therapeutic benefit.

### Essential regression scenarios

- Two similarly named goals, an unnamed goal, conflicting memories and a changed preference.
- A quoted, negated or withdrawn command, an attempted action in Yapping, and instructions embedded inside retrieved text.
- An invented source, a deleted source, a simulation mistaken for an experience and a model inference repeated across summaries.
- A declined proposal, an expired watchpoint, a quiet period, a corrected false alarm and a missed follow-up.
- An interrupted run resumed on another device, a stale revision, a repeated approval and a lost response after a successful write.
- Unavailable inference, malformed output, cancellation, tool timeouts and an exhausted call budget.
- Session-only closure, Undo, backup and restore, scoped deletion and a remote preview missing newly included evidence.

Use focused unit tests for changed logic and targeted integration tests at feature boundaries with temporary storage and fake providers. Keep private profiles and prompts out of CI. Run end-to-end tests only when explicitly requested, in keeping with [project instructions](../AGENTS.md).

## Build order

These are proposed stages, not committed release numbers. The first useful demonstration should work with a few fictional experiences and a local model.

| Stage | Deliverable | Evidence that it works |
|---|---|---|
| 1. Foundations | Fix outbound authorization, establish baseline scenarios, add typed tools, a small LangGraph investigation and basic tracing | A negated send does nothing. An ordinary chat stays fast. A complex question can use multiple scoped reads. |
| 2. Personal Model | Evidence-linked experiences, corrections, deletion and keyword retrieval | The user can inspect a claim, correct it and see the next answer change. |
| 3. Pattern Detective | Competing explanations, counterexamples and a clarifying question | The agent finds an exception, pauses for input and revises a finding. |
| 4. Life Experiments | Prediction Journal, user-reported outcomes and Personal Discoveries | A prediction survives unchanged alongside mixed results and a user's interpretation. |
| 5. Catch Me Earlier | Optional follow-ups, watchpoints, timing controls and cross-device resume | The assistant recognizes a cue, accepts a correction and remains quiet on an excluded example. |
| 6. Second Take | Branching rehearsal, dictation and separate simulated state | A practice conversation can be rewound without contaminating personal memory. |
| 7. Longitudinal review and release | Period comparisons, polished Inspector, benchmark reports, synthetic demo and packaging | A reviewer can reproduce the main story and inspect both success and recovery cases. |

**First implementation slice** — Seed four fictional project experiences. Ask why projects stall. Retrieve three supporting experiences and one exception. Ask a clarifying question, persist the pending decision for saved sessions, accept a correction and show the evidence trail. Compare against the current single-response baseline. This tests the main idea before investing in a large graph UI or multiple agents.

## Portfolio presentation

Lead with the user's experience, then reveal the engineering. A possible headline is **Reflection AI — A local-first assistant that helps you recognize recurring patterns and practice change.**

| Time | Suggested 90-second demonstration |
|---|---|
| 0–15 s | Ask why an exciting project keeps stalling. |
| 15–30 s | Open the supporting experiences and the one project that breaks the pattern. |
| 30–45 s | Correct the assistant's interpretation and rehearse asking for early feedback. |
| 45–60 s | Record a prediction, jump forward in the synthetic history and capture what actually happened. |
| 60–75 s | Show a later watchpoint, dismiss a false alarm and narrow its scope. |
| 75–90 s | Reveal the Inspector, evidence trail, resumed checkpoint and verified single write. |

Publish a synthetic demo profile, architecture diagram, desktop and Android walkthrough, downloadable build when ready, benchmark runner and a case study covering an incorrect inference or interrupted write. Show how the fix changed measured results. Include the privacy model and known limitations. Use measured outcomes in the résumé once the features ship.

## Deferred integrations

Keep Schedule Maxing outside the core build. If revisited, follow the [existing connector design](architecture.md#schedule-maxing-connector). Start with an explicitly connected, read-only HTTP profile. Use workload aggregates and apparent availability, label freshness, and handle unavailability gracefully. Leave its database under its control.

A later version could compare user-reported difficulties with planned and completed work. Keep task creation and schedule generation separately approved, verify outcomes and reconcile ambiguous delivery before retrying. A narrow MCP interface could be evaluated later if it adds interoperability. No external service is needed to demonstrate the personal assistant.

## Related work

Existing products cover individual parts of this vision. The opportunity to investigate is the connection between evidence, rehearsal, user-reported outcomes and a user-requested reminder at a later decision point. Originality of the combination has not been established.

- [Rosebud long-term memory](https://help.rosebud.app/ai-analysis/long-term-memory) and [Ask Rosebud](https://help.rosebud.app/tools-for-growth/ask-rosebud) illustrate continuity and retrieval across journal entries.
- [Yoodli practice](https://support.yoodli.ai/en/articles/9550465-practice-with-yoodli) illustrates personalized conversational rehearsal.
- [Sparrow behavioral experiments](https://my-sparrow.zendesk.com/hc/en-ca/articles/29575832291220-Set-up-a-Behavioural-Experiment) illustrate recording a belief and prediction before an experiment.
- [LangGraph workflows and agents](https://docs.langchain.com/oss/python/langgraph/workflows-agents) describes where predetermined steps and dynamic tool selection fit.
