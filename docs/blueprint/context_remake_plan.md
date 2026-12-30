# Context remake plan

**Implemented on desktop, milestone complete since 2026-12-30.** Broader live validation is [deferred](../deep_testing/context_remake.md#still-open). Sections are chosen in one compact request instead of the staged descent described below, as section 4 allowed for ([decision](../decision.md)). This extends the [Personal Model plan](personal_model_implementation_plan.md) and prepares for [Pattern Detective](../future.md#2-pattern-detective). The [architecture guide](../architecture.md) describes the current implementation. All examples are fictional. The limits below are starting points to measure.

The user can open a conversation with a question and let Reflection find the relevant history. Start with ten broad sections. Ask the sub-agent to narrow the search, give the main agent a small amount of evidence, and follow a connection only when the conversation gives a reason. Build and revise the organization of memory after **End session**.

## Where Group B fits

The [V2.1 extended cases](../deep_testing/personal_model_benchmark_v2_1.md#8-new-cases) exposed three different questions. Can Reflection find a saved loan when the user only mentions a projector (R02)? Can it tell a wrong date from a second occasion (R10)? Can it keep track of who felt what when the day is unknown (R14)?

**Group A** owns the immediate fixes for distinctive words, explicit corrections, uncertain dates, undated feelings and benchmark scoring. Check what has landed before implementing this plan. Reuse those rules and regression cases. They must work with flat contexts and without any graph.

**Group B** adds stable identities, relationships over time, cross-session events and an inspectable history of changes. Build these on the same saved observations. A person can appear in five contexts without five copies of their life story. A user can correct one event without rewriting every fact about that person.

## 1. One conversation through the system

> I keep adding features to Reflection instead of showing anyone the prototype.

1. The sub-agent sees the message and an approved directory of root names and short descriptions. It chooses **Projects & Aspirations**. It has seen no journal excerpts yet.
2. The app resolves **Reflection** locally because the user named that child unambiguously. It retrieves a short overview and a dated entry about delaying a demo. The main agent can ask what still feels unfinished.
3. The user adds “I'm worried my classmates will think it's amateur work.” An existing link from **Reflection** to **Self & Identity → Fear of judgment** now has a matching cue. The sub-agent selects that neighbor. The app offers one relevant earlier incident for review. A link to **Career → Internship** stays unused.
4. The user clarifies “Actually, this demo was postponed because the test server was down.” Drop the judgment branch for this turn. At End session, preserve the correction about this demo. Keep earlier incidents separate and reconsider any link that depended on this incident.

A good result here is a narrower interpretation and less background on the next turn. Counting every delay as evidence of fear would make retrieval worse over time.

## 2. Ten starting sections

Seed these once per profile. The right column is the initial text the selector can see. Users can edit it, pin a section, exclude it from automatic use or keep it manual.

| Root | What belongs here |
| --- | --- |
| Self & Identity | Self-image, confidence, values, beliefs and comparisons with others |
| Family | Family relationships, upbringing, expectations and childhood experiences |
| Relationships | Friends, partners, classmates and social interactions |
| Education | Courses, study, exams, academic projects and independent learning |
| Career | Work, internships, applications and professional development |
| Projects & Aspirations | Personal projects, hobbies, ambitions and unfinished ideas |
| Health & Wellbeing | Everyday routines around sleep, exercise, food and self-care |
| Emotions | Feelings and triggers the user describes in ordinary reflections and chooses to save here |
| Habits & Productivity | Planning, procrastination, motivation, attention and daily routines |
| Life Circumstances | Housing, money, moving, major transitions and practical constraints |

**Emotions** never imports the separate Mental State timeline. Keep its existing sharing controls and restrictions. Safety records never enter the directory, evidence for links or summaries.

### What a context holds

| Layer | Contents | When read |
| --- | --- | --- |
| Directory | Stable ID, parent ID, editable name and a 20–50 token description of scope | Selection, with request-local labels in place of IDs |
| Overview | Up to 200 tokens, dated where relevant, with source IDs and versions | After selection, when current and allowed |
| History | Original observations, dates, corrections, evidence, linked items and goals | Retrieve relevant excerpts within the turn budget |
| Connections | Reviewed links to other contexts with evidence and status | Candidate selection after a relevant node is active |

A parent can hold its own general entries and a directory of children. Its overview must be safe to show without reading those children. Never copy private child details upward. Keep a user's own description or overview intact. A generated alternative is a separate suggestion.

Each context has one parent at most. One observation can belong to several contexts through existing membership rows. Store its text once. A link across branches is a separate relationship. No ancestry, access, goal assignment or automatic write follows from that link.

For existing profiles, preserve context IDs, names, histories, goal links and session choices. Offer a local mapping review to reuse an existing section as a root or place it under one. Leave unresolved contexts available manually. Never guess from a name, reparent silently or send old history to initialize the tree. Keep a stable seed key so renaming or hiding a root won't recreate it.

### People, events and relationships

Keep four questions separate. Each has a different answer in the projector example.

| Question | Record | Example |
| --- | --- | --- |
| Where should I look? | Context and memberships | Career → Teaching |
| Who or what is involved? | Stable local entity ID and reviewed names | Tom the teacher and Tom the partner have different IDs |
| What happened? | Event with one or more observations and participants | The teacher lent the user a projector until the holidays |
| What was true over time? | Evidence-backed relationship or state with a period | The loan was agreed. Its deadline alone cannot establish that the projector was returned. |

Start with people, organizations and projects. Give a recurring object its own ID only when the user needs to distinguish it or track it across events. A one-off projector can stay in the observation. Keep a profile-local reference for the user so “Elena felt ashamed and I felt calm” has two distinct subjects even though the user reported both. Never create someone else's Mental State entry.

Names, nicknames and roles are evidence about an identity. Several people may share a name, and one person may change jobs or relationships. Keep each alias tied to its source and scope. A name match can suggest candidates. It cannot merge people, establish a role or expose their other contexts. A mention can remain unresolved indefinitely without blocking the save.

## 3. Getting the first reply right

Today [the helper](../../app/agents.py) tags a message against manually selected names. [Remote chat](../../app/remote_chat.py) loads excerpts using [gradual recall](../../app/recall.py). Extend that path with **Automatic**, **Manual** and **No background**. Keep existing session choices on upgrade. Automatic requires an approved directory and a configured sub-agent.

### Ask the selector in stages

Run local safety checks first. Skip automatic selection for Yapping, writing only, a closing message or a request for no background. Use the configured sub-agent in a fresh, tool-free job. Each question below is for the agent. The person only needs to clarify when it matters to the reply.

1. **Which areas could answer this message?** Offer the ten root cards minus exclusions. Rank the primary area first. Allow no match. “I feel stuck” alone gives little reason to open records. Ask what feels stuck in the conversation.
2. **Is the parent enough, or which children would add useful detail?** Batch the chosen branches into one request per level. Include the original question, selected paths and up to eight permitted child cards per parent, within the directory budget. If a permitted child is explicitly named and uniquely matches within the chosen branch, resolve it locally. Skip empty branches and further calls once the answer is specific enough.
3. **What evidence would change the reply?** The selector can request a recent example, earlier comparison or exception in the same response. Locally rank actual entries by topic, named events, time and corrections. Include a relevant exception when comparing experiences. Prefer an original account to its summary. A selector cannot invent an observation or fetch a record itself.

For wide branches, prioritize explicit matches, then local overlap with permitted descriptions and recent user-selected paths. Mark incomplete directories. If coverage is poor, offer the parent or a manual choice. A limited search cannot establish that an experience never happened.

### When the question names a person or object but no section

In one [standard benchmark run](../deep_testing/README.md#live-results-so-far), the names-only selector returned no section for 17 of 50 messages where a match was expected. A question like “What did I agree with Tom about evenings?” might still defeat ten general descriptions. A wrong first choice would hide the right child from every later step.

For explicit recall questions, check permitted history locally for a distinctive term or a combination such as a name plus an activity or date. If a strong match exists, mark up to two root cards as having a possible match in the first reviewed request. Keep the matching passage local. If a valid selector answer misses both, retain the strong match for review under the Group A rules. Use a remaining descent call to compare permitted child descriptions only if that would resolve ambiguity. A common name alone never opens a branch. Measure missed matches and false inclusions separately.

**Work from the event when possible.** After an unrelated conversation, “Whose projector do I have, and until when?” can find the approved loan directly. Use the lender role on that event to identify Tom the chemistry teacher. Send the loan, the supported identifying detail and “until the holidays”. Omit the partner, unrelated teaching history and an invented calendar deadline. If two eligible loans fit, ask which projector the user means. If the loan is excluded, give no hint that another record exists.

### One set of eligible records per turn

Have the controller resolve a single set of permitted source IDs, versions and time constraints for the turn. Use it in the [local index](../../app/memory_index.py), [section ranking](../../app/retrieval.py), [continuity](../../app/continuity.py), overview selection, graph expansion and final preview. Keep the existing manual path available while rolling this out.

1. **Restrict first.** Separate permission to show a directory card from permission to search its records locally or share an excerpt. Apply explicit exclusions before computing alias matches, rarity, counts and ranking. A shared record with a blocked membership stays out. An unrelated unselected membership alone need not veto an allowed one. Recheck every source of a derived description or omit it.
2. **Resolve the question locally.** Determine whether the user asks about now, a past period, a particular event, a comparison or the record's edit history. Use the most specific supported match. Prefer direct evidence over a neighboring topic. If the answer depends on an unresolved identity or period, ask a short clarifying question without listing private alternatives.
3. **Assemble the smallest useful answer.** Include the relevant event, participant roles, time precision and any material exception. A direct event lookup uses the same context and token limits as ordinary recall. It grants no further traversal. Attach the reason and source versions locally. Use request-local labels in the preview and model input.
4. **Check again before sending.** If a record, identity, permission or path changed during selection, drop the affected results and rebuild the preview. Never silently substitute another person's history. A failed helper call cannot authorize a wider search.

Example first response from the selector, using labels scoped to one request.

```json
{
  "primary": ["R6"],
  "secondary": [],
  "inspect_children": ["R6"],
  "evidence": "recent"
}
```

Validate labels, permitted parentage, counts and evidence choices locally. Treat all supplied text as data. Invalid output, cancellation or timeout stops expansion. Use only a previously validated selection still relevant to this turn, or answer without background. Never fall back to sending every context.

### Proposed budgets

Use **Normal** for Light and Standard. Let the existing **Deep** setting offer broader recall with an explicit explanation and opt-in. Preserve its conversation style even when broader recall is off. More depth never changes permissions.

| Limit per user turn | Normal | Deep |
| --- | ---: | ---: |
| Root branches considered for descent | 2 | 3 |
| Selector calls on opening or a clean topic switch | 2 | 3 |
| Selector calls on a continuation | 1 | 2 |
| Contexts contributing new excerpts, including neighbors | 2 | 4 |
| New neighbors among those contexts | 1 | 2 |
| Total directory tokens across selector calls | 1,200 | 2,400 |
| Total context evidence tokens for the main agent | 1,800 | 3,600 |

The first selection usually needs one call on a shallow tree. Two branches never mean two independent chains of requests. Stop on a specific match, no gain, exhausted time or either budget. A deep leaf that cannot be reached this turn stays unopened. Let the user pick it or narrow further on a later turn. Count parent excerpts toward the same limits. These are ceilings, not quotas. Reuse the current token estimator and account separately for chat, instructions, goals and other agent jobs.

### Following a conversation

Keep active paths, previously delivered record versions and excluded IDs per session. For a clear continuation such as “What happened next?”, reuse the last relevant path and load only missing evidence if needed. For a new cue, send one small menu containing active nodes, relevant children and eligible neighbors. Ask which to keep, add or drop. Include the current message and only the reviewed recent user wording needed to resolve a reference.

- A neighbor needs both an active link and a cue in this turn. Compare the cue with the neighbor's scope and the reviewed reason for the link locally. Show only permitted names and descriptions to the selector. Direct topic matches take priority.
- Expand one graph hop per turn. Never use a newly suggested neighbor as a bridge in that same turn. A clear topic change starts from roots again. Replace the active set instead of accumulating every earlier topic.
- Deduplicate by observation ID and version across paths and previous sends. If a relevant fact changed after delivery, offer the correction with its date. Removing a context blocks future sends for this session. It cannot erase what the provider already received.
- Show the selected path and a short reason such as “You mentioned classmates and a demo.” Offer remove, pin, choose manually and no background. If an explicit selection exceeds the budget, ask which to prioritize.

Review the exact helper input before new disclosure, including descriptions and any recent wording. Tie reuse of permission to destination, purpose, allowed IDs and directory content versions. A new child or edited description needs fresh coverage. Keep the main request review separate. Exclusions apply before ranking, including to paths, shared observations, overview sources and graph candidates. A second membership must never expose an excluded record.

## 4. Updating memory after End session

During chat, selection is read-only. Run all AI work that changes the organization or contents of memory **after the user chooses End session**, through the reviewed sub-agent flow. No periodic AI scan, shutdown processing or unreviewed follow-up call. Reading a context grants no permission to write there.

Use the existing [session flow](../../app/session_flow.py), [extraction checks](../../app/session_extract.py) and [transactional commit](../../app/session_commit.py). The controller freezes the session revision, uncommitted turns, permitted destinations and record versions. Show the actual coverage if the current 48,000-character window omits older turns. The user can change the proposed filing locations, select none, write a summary manually or close without processing.

### A. Extract once for the whole session

Keep the existing summary and optional feelings jobs separate. Extend the **observations** call with the approved context directory and active paths. Give it user-authored turns with local labels. Ask for each distinct event, an exact supporting span, event time if stated, proposed memberships, any explicit link between topics and an optional recurring topic label. When relevant, include mentions and roles such as lender and borrower, who experienced a feeling, and whether the statement describes a plan or something that happened. Allow “unfiled”. A new topic label is a suggestion to evaluate later.

Locally verify quotes, speaker, dates, scope and duplicates. Preserve negations and uncertainty. An assistant interpretation, rehearsal, summary or repeated retelling cannot supply independent evidence. Hold ambiguous entries for review. If no context is approved, skip context jobs. Never silently file leftovers under Life Circumstances.

### B. Reconcile and refresh only changed contexts

Prepare a second exact preview from the validated proposals. Retrieve a small comparison set per new entry from the proposed destinations and relevant approved neighbors. Prefer a matching event or item, a possible contradiction and a recent change. Include only records the user approved for this review.

Run **one batched reconciliation call** across the changed branches. It extends the existing comparison job with membership, identity, event and relationship proposals. Include only the minimum approved distinguishing evidence for each candidate. Require a cited match, a new identity or “unsure”. Never send the whole list of people. Keep all proposals within the comparison budget.

The **overview call** can run alongside reconciliation for independent changes. For a possible correction, identity merge or change of period, wait until the affected facts are resolved or skip those overviews. An overview drafted from two conflicting versions could keep the old claim alive after a successful correction.

| What the reconciliation call finds | Proposed result |
| --- | --- |
| Same occasion described again | Add a source to the original observation. Count the occasion once. |
| Similar experience on another day | Add a dated observation and optionally group it with the earlier item. |
| “That detail was wrong” | Offer a correction to the identified record and invalidate dependent views. |
| “That used to be true” | Keep the old period and add a dated change. |
| Conflicting accounts or unclear destination | Show both for review or leave the entry unfiled. |
| A connection or recurring subtopic | Return evidence labels for a link or a possible split. |

#### How time and revisions work

Track **when something happened or was true** separately from **when Reflection learned or revised it**. Preserve the user's time wording and precision, including unknown bounds. Only close a period when supported. A due date, plan or missing end date cannot establish a present state. A later mention of an old event cannot override a newer change.

| User statement | What to keep | What a later answer should say |
| --- | --- | --- |
| “Viktor told me in August, not September.” | Correct the date of the identified feedback event. Keep the previous version in local revision history and date the edit separately. | “August” even when asking about the past. September appears only when inspecting the correction. |
| “Tom taught me from March through June. In July we became colleagues.” | Keep both roles for the same person with their stated periods. | Use the teacher role for May and the colleague role for July. Avoid assuming either role today without support. |
| “I might return it Friday.” | Record an intention with its source. | Return remains unconfirmed. |
| “I returned it yesterday.” | Link the completed return to the identified loan. Resolve “yesterday” against the source turn's local date. | Explain the earlier loan when asked and omit it from outstanding loans. |
| “I may have mixed up the two Toms.” | Flag the disputed assignment for review. | Leave the lender uncertain until resolved. |

Use the existing correction mechanism for a wrong fact and a separate observation for a real change. Link each change to the specific fact it affects. Preserve unrelated facts on the same event or personal item. For a withdrawal, remove the claim from ordinary recall and recheck dependent relationships. If the target changed after review, require a fresh decision. Never save a stale correction as a new independent fact.

Treat a question about what happened in May differently from “What did I originally record?” Use the best corrected evidence for May. Offer a local version comparison for the second question. Old wording stays out of routine model input, including follow-ups and summaries.

#### Checking the draft

Validate every proposed reference against its input set. Resolve duplicate labels to their surviving IDs. If reconciliation, rejection or an edit changes the meaning or membership of an overview's inputs, discard that draft and mark the generated view stale. Until a later approved refresh, use source excerpts. Don't ask the model to rewrite an unchanged overview.

**Bound the work.** Start with at most three earlier candidates per new observation, four changed contexts and 4,000 estimated evidence tokens per second-round job. Share duplicate candidates across entries. Prioritize corrections and directly discussed contexts. If material is omitted, leave unmatched observations distinct, keep affected views stale and show what was deferred. Never infer a merge or absence from a truncated batch.

### C. Optional structural review

Most sessions finish after A or B. If a branch qualifies for restructuring, show why, what would be sent and **Review organization** or **Keep current structure**. Run at most one additional sub-agent call on one approved branch. Return a complete proposed change in one response. The split and merge rules below define its contract.

The user can save the ordinary session without waiting for C. If they choose C before saving, validate it against the reviewed draft and commit the accepted parts together. Saving first closes this run. Keep only a local flag and branch version for reconsideration at a later End session. Never send deferred work automatically.

### Time and call costs

| Path | AI jobs for context work | Additional work beyond existing jobs |
| --- | --- | --- |
| No approved context or no new evidence | Zero or one extraction | None |
| Typical update | One extraction, up to one comparison and one overview | Extra fields in existing calls |
| Split or merge review | Typical update plus one branch analysis | One optional call |

Summary and opt-in feelings can add two jobs to these totals. With two available slots, three first-round jobs take at least two waves. Round B depends on A and takes one wave for independent work or two if an overview waits for reconciliation. C adds a final serial wait only when requested. Reviews and queue time are visible separately. Avoid one call per person, context, entry or edge.

Start with a **shared** automatic selection deadline of 5 seconds in Normal and 10 seconds in Deep, across all selector calls. At End session, offer to finish with validated results after 30 seconds of provider wait, with a separate 20-second target for C. These are proposed UX thresholds. Retain Stop and the existing worker timeouts. Never silently apply an incomplete result. Cancel outstanding work when the user finishes early and reject late answers. Retry only the failed job on the same approved snapshot.

The [existing measurements](../research/personal_model_measurements.md) used simulated durations. Two serial selectors could consume the entire Normal budget. Measure how often descent completes. If it routinely times out, include a few locally matched, approved child cards alongside their roots in the opening request and compare accuracy with staged selection before raising the deadline.

## 5. Growing and balancing the tree

Balance for **retrieval cost and meaningful topics**. A large single-topic history can stay together and use paged recall. A busy project branch may grow several levels while Family stays a single node.

Measure the estimated tokens in each node's directly attached, eligible, distinct observations and background. Exclude child histories, generated summaries and duplicate memberships within the node. Recompute only changed nodes. Use the following initial rules to decide when to invite the AI to analyze a branch.

| Signal | Decision |
| --- | --- |
| Under 2,000 tokens | Leave it alone unless the user requests a child or a distinct topic recurs. |
| 2,000–4,000 tokens | Track growth and recurring topic proposals from reconciliation. |
| Above 4,000 tokens | Offer a split analysis if new material arrived since the last review. |
| A named topic appears across three independent sessions | Consider an early child even below the size threshold. |
| Siblings overlap repeatedly or a user asks to consolidate | Consider a merge in the same optional slot. Inactivity alone is insufficient. |

**Choose a branch.** Prefer user requests, then the most overloaded changed node with repeated topics. After a declined or unhelpful analysis, suppress the same proposal until the user asks, the branch grows by 25% or three further sessions change it. Keep a permanent “keep together” option. Never split a new child recursively in the same run.

**Give the sub-agent enough evidence.** Supply the parent scope, sibling and child descriptions, current memberships, reviewed event labels with dates and text, and affected link references. Cap branch evidence at 6,000 estimated tokens. For larger nodes select a coherent candidate topic plus nearby ambiguous examples and a spread of older and recent entries. Identify partial coverage explicitly. Unseen entries stay where they are. No whole-branch merge from partial input.

**Ask for a partition the user can inspect.** The result may be “keep together”, reuse an existing child, propose up to two new children, or merge two siblings. Require names, descriptions, a reason, exact membership changes, suggested overviews with sources and the evidence affected by each changed link. Use temporary labels until commit.

**Validate before showing Apply.**

- For an AI-proposed child, require a coherent topic with at least three distinct events across two sessions and about 600 tokens of material. A smaller user-created context remains possible. Prefer an existing matching child. Avoid splitting by arbitrary dates or token counts.
- Keep general entries on the parent. For a shared entry, replace only the affected parent membership. Preserve other memberships, original IDs, evidence spans, dates, revisions and user-pinned placements. Keep unsplittable legacy text intact.
- Reject cycles, duplicate sibling scopes, empty children, unapproved destinations, missing records and any operation that loses the last membership. Keep automatic growth within three levels including the root. At the limit, improve grouping or page history.
- Preview before/after sizes, moved and retained entries, shared memberships, affected links and unchanged goals. For a merge, keep one stable survivor, redirect memberships and preserve an undoable mapping. Block the merge if goal references, permissions or user-authored text cannot be preserved. Never broaden sharing.

Before accepting a partition, replay a few recent, permitted topic cues locally against the proposed directory. Check that previous exact matches still reach the same evidence and that the proposed children distinguish at least two different searches. If most entries would have to be duplicated across siblings, keep one branch and use graph links. If the only gain comes from moving the entire parent under a new name, reject the split.

**Worked split.** Projects & Aspirations contains 4,800 tokens. The agent proposes moving 2,200 to Reflection and 1,400 to Other prototypes. The parent keeps 800 tokens of ideas and 400 of general ambitions. The direct totals still sum to 4,800. One demo observation also belongs to Education. That membership remains, and recall still returns the observation once. If all 4,800 tokens describe the same project with no useful distinction, keep the branch and retrieve pages.

## 6. Building the connection graph

The tree answers “Where does this belong?” A graph edge answers “When might this other context be useful?” Keep a sparse graph of specific associations that users can inspect. A shared session is weak evidence. A causal interpretation needs more than a link.

### Keep factual relationships separate from topic suggestions

Store directed facts such as “Tom lent me the projector” using the participants and roles on an event. For a lasting relationship such as “Tom teaches me”, link the participants, supporting observations and period. A relationship can recur after a gap. Keep separate periods. A search can follow the roles of a matching event without opening other events involving the same person.

The **context links** below only suggest where else to look. Turning off those suggestions must leave factual recall working. Sharing an employer or appearing in the same session never establishes a personal relationship. Neither kind of link authorizes the app to search a person's contacts or infer a chain of relationships.

### How a link earns a place

1. **Generate candidates locally.** For each changed observation, consider pairs of its approved contexts, a direct connection the user stated, or an existing link affected by a correction. Use confirmed item relationships only to suggest pairs. Skip self-links, ordinary ancestor relationships and excluded nodes. Limit reconciliation to six pairs, prioritizing corrections first.
2. **Ask the reconciliation agent.** For each pair, return `propose`, `support`, `narrow`, `challenge` or `skip`. Require a short, concrete description of when the topics overlap, supporting event labels, contrary examples and any time boundary. “Both came up today” is insufficient. A missing connection is an acceptable result.
3. **Verify and review.** Resolve labels to distinct user-reported events with valid memberships. Count a shared observation, repeated summaries and multiple quotes of one event only once. An indirect association needs two independent occasions across different sessions before it can be offered for automatic retrieval. A direct statement by the user can be offered after one. Require explicit acceptance to activate either. Keep tentative suggestions out of chat retrieval.
4. **Maintain on change.** Recheck the affected edge when a source is corrected, withdrawn, disputed, deleted or moved. Suspend it immediately if its scope or evidence becomes invalid. Reassess meaning in a later approved AI job. Never move an edge to every child after a split. Propose a replacement only for the child supported by the surviving evidence.
5. **Use sparingly.** Among allowed edges matching the current cue, prefer a specific user-confirmed connection, independent recent support and few applicable exceptions. Suppress a match when the present situation fits a recorded exception. Use stable IDs to break ties. Offer “Why this context?”, “Only in this situation” and “Don't connect these again”.

For the first version, store one undirected association per canonical pair and scope. Keep supporting and contrary evidence separately. Traversal can work in either direction, while the description preserves what the user actually said.

| Fictional input | Graph result |
| --- | --- |
| “I put off showing the prototype because I was afraid of being judged.” | Offer Reflection ↔ Fear of judgment for showing unfinished work. |
| The same demo appears in two summaries | No additional support. |
| “The demo was delayed by a server outage.” | Recheck whether it corrects that event or describes another one. Suspend the link if its only source is withdrawn. |
| A later question about a server error | No judgment-related background, even if the edge is still active for other demos. |

## 7. Storage, review and recovery

Extend [SQLite](../../app/db.py) and [the Personal Model repository](../../app/personal_repo.py) behind the controller. Keep the existing context IDs and observation memberships. Start with adjacency queries indexed by parent and both edge endpoints.

### What to reuse and what to add

Keep observations as the source of user statements, personal items as themes and `personal_relations` as links between those items. A theme can group many events. Its latest update cannot decide which person a note concerns or which earlier fact changed. Use indexed SQLite references for the following additions. No separate graph database or background synchronization job is needed.

| Proposed record | Minimum information |
| --- | --- |
| Context metadata | Context ID, parent, seed key, description, origin, automatic-use preference, version and last reviewed size |
| Entity and names | Stable ID, type, display name, version and status. Each alias has its own scope, evidence and optional period. Allow duplicate names. |
| Mention and participant | Observation ID and version, evidence span, role, optional resolved entity ID, review status |
| Event membership | Stable event ID, observation ID, version and evidence for joining the event. Keep participants attached to their specific observations. |
| Relationship period | ID, subject, relationship type, object, start and end with precision, original time wording, status, source observation versions and revision reference |
| Fact change | Affected fact and version, successor or revision reference, action, supporting evidence, effective time if known, recording time and commit ID |
| Context link | ID, ordered endpoint IDs, scope, status, version and review date |
| Link evidence | Link ID, observation ID and version, event reference, supporting or contrary role |
| Structural change | Commit ID, operation ID, affected IDs, before/after membership and parent references, expected versions and revision references |

**Preserve event identity across sessions.** [Event grouping](../../app/events.py) currently uses the commit ID and a label in the observation's source key. Two sessions can both contain `e1`. Keep those keys intact for retries. Initially read existing groups by their full key. Assign a durable event ID when a reviewed cross-session link needs one. A retelling adds evidence, a new detail can join the same occasion, and a later return is a separate event linked to the loan. Never combine two occasions just because the names or dates match.

**Keep one revision history.** Extend `personal_revisions` and the existing evidence mechanism to cover new records and changes to links. Record the action, actor, prior and resulting versions, source references and commit. Reuse Group A's observation revisions. A fact change points to that revision rather than storing another copy of the original text. Account for existing schema constraints during migration. Keep unresolved legacy paragraphs readable without fabricating identities, dates or prior versions.

**Invalidate dependencies at the source.** Track which source versions support each generated overview, alias, participant, period and link. In the write transaction, mark affected results stale or suspend them. Exclude them immediately from search, follow-ups, summaries and prepared requests. Refresh affected index entries from saved records. Regenerate AI text only in a later approved review. A split or merge of contexts changes filing, never the identity of a person or event.

### What the user sees on desktop

- **Summary & recent** shows current, dated and unresolved information separately. **Full history** can filter by person or period, with undated events in their own group. An event opens its supporting excerpts, roles and linked changes. Hide unavailable sources and respect the separate Mental State boundary.
- **Review people** shows the exact mentions behind a proposed match. Offer “Same person”, “Different people” and “Decide later”. Preview affected events and relationships before a merge or split. Keep a reversible mapping, reassign only reviewed mentions and leave ambiguous ones unresolved. Apply the same controls to mistaken event groupings.
- **What changed?** shows before and after, when the event happened, when the record changed and why. Let users distinguish “This was wrong” from “This changed later”, challenge a link and undo an eligible change locally. The user can save a note while declining all proposed links.

### Save and recovery rules

- **Review and save.** Show changes grouped by affected branch. Revalidate dependencies after edits. For saved chats, apply approved changes and close the session in one SQLite transaction with stable operation IDs. Reject stale proposals and preserve the valid draft for review. No model writes directly.
- **Undo and deletion.** Restore prior memberships and link revisions by commit ID. Preserve later user edits and report conflicts. Remove newly created nodes only if no later records depend on them. Invalidate affected overviews, candidate lists and active paths immediately on edit, deletion or Undo. Never restore deleted source text through an old link or undo record.
- **Session boundaries.** Keep session-only proposals and temporary labels in RAM until explicit Save to this device. As in [session commit](../../app/session_commit.py), the saved store and RAM session have separate transactions. Write a unique operation receipt with the approved disk changes. If closing the RAM session fails, a retry with that ID completes the close without writing the changes twice. Keep unsaved chat IDs, text and deferred work off disk. Discard stale worker results on resume, restore or cancellation. Keep private text, titles and model inputs out of diagnostics.
- **Compatibility.** Back up before migration. Keep manual selection and existing flat phone requests and responses working. A legacy context ID selects that node alone. No implied descendant access. Android UI changes and parity updates belong to a separately approved implementation milestone.

## 8. Build order and rollout checks

Build one stage at a time. Keep manual selection usable throughout. Start with synthetic histories, temporary SQLite stores and fake agents in the existing [evaluation harness](../../evaluations/personal_model/). Check the retrieved evidence and saved state directly before grading any answer.

| Stage | Smallest useful demonstration | Failure to catch |
| --- | --- | --- |
| 1. Roots and selection | An existing Study section survives migration. A new profile starts with ten roots. A vague opener selects none. | Duplicated sections, leaking an excluded description, calling the helper without consent |
| 2. People and events | Save the loan, switch sessions, retell it and distinguish the two Toms. Split a mistaken match and Undo. | Merging namesakes, counting an event twice, losing a separate fact on that event |
| 3. Time and revision history | Correct September to August, repeat the correction, change a role later and inspect earlier wording locally. Retry an interrupted session-only save. | Wrong effective date, stale overview, overwritten history, duplicate writes |
| 4. Descent and follow-ups | Find the loan without a section name, resolve “what happened next?”, then switch topics. Repeat with the loan excluded. | Unbounded loops, stale branches, blocked aliases influencing selection |
| 5. Splitting and merging | Run the 4,800-token example, decline it, accept on another run, interrupt, retry and Undo. | Lost memberships, broken goal or identity references, duplicate children, permission expansion |
| 6. Graph and Deep | Follow the demo link on a matching cue, ignore it for an outage, withdraw its only source and repeat. | False associations, hidden multi-hop expansion, deleted evidence resurfacing |

### Group B benchmark

Keep the original V2.1 cases and reports intact. Add a separately versioned set with new names, objects and dates. For each case specify allowed sources, required and forbidden evidence, expected saved changes and whether clarification is correct. Include unresolved cases in the results. Report counts alongside rates.

- **R02 variants** cover two people with the same name, one person with two aliases, two similar loans, a returned loan and a blocked source. Measure wrong-person answers, unnecessary clarification and correct abstention separately. Repeat with an extra excluded namesake. The permitted ranking and outgoing content must stay the same.
- **R10 variants** cover a correction, two genuinely different meetings, a backdated change, a disputed date and Undo. Check the answer now, for an earlier period and after reopening. Verify that the wrong version cannot reappear through continuity, an overview or a link.
- **R14 variants** change who felt calm, omit the date and later supply it. Verify that the user can confirm the day once, no mood is attributed to the wrong person and no private timeline record enters the context graph.

Compare identical questions with the Group A baseline, tree only, tree with identities and event history, then the same system with context links enabled. Keep the model settings, fixtures, permissions and budgets fixed within each comparison. Test Normal and Deep separately. Attribute the first miss to saving, identity resolution, time selection, retrieval, delivery or the answer. Separate evaluator uncertainty from application failures.

**Measure the trade-off.** Report median and 95th-percentile time to first reply, selector timeouts, calls and tokens per turn, End session time to a saveable draft, optional maintenance time and review burden. Separate provider time, queue time and human review. Check evidence recall, irrelevant excerpts, missed exceptions, inappropriate graph expansions, split reversals and whether a correction changes the next answer.

Keep graph expansion off by default until it improves relevant evidence over tree-only selection on held-out histories without increasing unrelated disclosures. Compare staged selection with one compact directory request. Prefer the cheaper path when quality is equivalent. Require zero unauthorized sends, lost observations, duplicate commits and scope violations in the fixtures. Use fake providers first. Real timing and quality require a separately approved [benchmark](../deep_testing/README.md).
