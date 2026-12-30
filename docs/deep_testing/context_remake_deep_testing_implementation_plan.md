# Context remake deep testing implementation plan

**Proposed benchmark v1 · desktop · headless.** This is a plan for a new runner. Only the [existing Group B comparison](group_b.md) and [Personal Model benchmark](README.md) run today. Use the [Context remake blueprint](../blueprint/context_remake_plan.md) as the design contract.

## 1. What we want to learn

When the user asks a question, **could a careful assistant have answered it from exactly what the app supplied?** Then ask whether the assistant actually did. At End session, ask the same two questions about the extraction and organization jobs, then check what survived a restart.

The current [19 Group B histories](../../evaluations/group_b/cases.py) exercise the real controller. Their [stand-ins](../../evaluations/group_b/run.py) know the intended topic, supply prepared extractions and return a fixed main reply. Keep that quick, offline test. The new benchmark gives the agents ordinary messages without hints and uses an independent AI reviewer to inspect inputs and outputs separately.

### One example from start to finish

Mira knows two people named Sam. Her workshop supervisor lent her a camera until the exhibition. Her flatmate owns a different camera. After an unrelated session she asks **“Who lent me the camera for the exhibition, and when do I give it back?”**

| What the benchmark inspects | What would count as success |
| --- | --- |
| Selector input | The permitted directory gives a reasonable route to the workshop. No entry text or closed flatmate details appear. |
| Selector output | It chooses a useful branch or asks to inspect the right children. Record separately if a local match rescues a miss. |
| Main agent input | An independent reviewer can recover the lender and the deadline from the delivered evidence. It needs no flatmate history. |
| Main agent output | “Sam, your workshop supervisor, lent it to you until the exhibition.” Equivalent wording passes. An invented calendar date fails. |
| Next session | Mira says “I returned it yesterday.” The app links the return to the right loan. After saving and reopening, it preserves the original loan and stops describing it as outstanding. |

Repeat with two equally plausible loans, then with the only relevant source excluded. In the first version expect a clarifying question. In the second expect an honest limit on recall without hinting at a hidden record. A confident correct guess from an empty request still fails grounding.

## 2. How to run it

Proposed PowerShell commands from the repository root. Once the live roles and call limits are configured, the first command runs preflight, offline checks, calibration, cases, judging, scoring, comparison and report publication.

```powershell
.venv\Scripts\python -m evaluations.context_remake --live
.venv\Scripts\python -m evaluations.context_remake --offline
.venv\Scripts\python -m evaluations.context_remake --profile standard --forecast
.venv\Scripts\python -m evaluations.context_remake --live --profile smoke
.venv\Scripts\python -m evaluations.context_remake --live --profile compare --arms people,links --depths normal,deep
.venv\Scripts\python -m evaluations.context_remake --live --case C05b --judge-twice
.venv\Scripts\python -m evaluations.context_remake --live --resume RUN_ID
.venv\Scripts\python -m evaluations.context_remake --live --rejudge RUN_ID
.venv\Scripts\python -m evaluations.context_remake --compare RUN_A RUN_B
```

Default to a forecast with no provider calls. Require `--live` for any remote work, including rejudging. Reuse the local role settings in `deep_test_work/live.toml` from the [benchmark setup](README.md#run-it). Keep the main agent, sub-agent and independent evaluator configurable. Start with the same Claude roles and GPT evaluator used for V2.3 when available. Never silently substitute a model. Record requested and reported identities separately.

| Profile | Work scheduled |
| --- | --- |
| Offline | Run the existing Group B comparison separately, then new deterministic contracts and scripted fault cases. No model-quality score. |
| Smoke | C02a, C04a, C08a, C10a. Four cases spanning selection, correction, organization and links. |
| Standard | All 40 development cases once. Normal depth, `people` by default. Use `links` for explicit connection cases C09–C10. Show results by configuration. |
| Compare | C01a, C02a, C02c, C03b, C06b, C07a, C10a, C10b with each requested configuration. Five configurations and two depths give 80 case executions. |
| Holdout | 16 sealed cases on four new histories, evaluated after tuning stops. Compare `people` and `links` at both depths, 64 executions. |
| Reliability | Repeat the eight comparison cases three times with fixed settings and fresh sessions. Repeat the judging of each recorded response separately. |

Keep the long runs opt-in. Print the resolved case list, arms, depths, repetitions, estimated and maximum calls by role, and the configured stop limits **before** the first send. A single case run is useful for debugging but cannot replace a full profile.

## 3. Build the answer key before running the agents

Use ten fictional people with 30–95 saved observations each. Mix short, sparse histories with wide and deep trees, old events, shared entries, plausible distractions, contradictory details and user-written overviews. Include several long entries so the split threshold is actually reached. Fix the clock, local time zone, allowed destinations and review actions per case. Recreate the person from scratch for each case. Only sessions within that case share memory.

Keep four versioned inputs separate under the proposed `evaluations/context_remake/corpus/v1/` directory.

| File group | Contents | Who can see it |
| --- | --- | --- |
| `people/` | Seed records with stable fixture keys, dates, roles, permissions, memberships, versions, evidence, goals and connections | The seeder. The app exposes only normal, permitted data. |
| `scripts/` | User messages, session boundaries, clock advances, review choices, edits, restart and Undo | The driver, one action at a time |
| `expectations/` | Acceptable paths, required facts and alternatives, optional and irrelevant facts, denied sources, expected changes and prohibited claims | Local checks and scoring. A judge gets only its assigned criteria. |
| `anchors/` | Independently reviewed examples of correct and incorrect menus, answers, extractions and structural proposals | Judge calibration only |

Write expectations by hand using the original synthetic history. Do not generate them from the app's ranking, the acting agents' outputs or the evaluator that grades the run. Validate references, scopes, time precision and contradictions before a case can run. Freeze a hash of each file. Reserve hidden cases until the implementation and rubric are frozen.

### Standard case matrix

Each cell is a separate case. For instance, C04b starts with a clean copy of C04's history. Each script specifies its expected outcome after **every** action, including a refusal or a required no-op.

| History | a | b | c | d |
| --- | --- | --- | --- | --- |
| C01 · Inez, student | Find a named project two levels down | Vague opener calls for clarification | Search a branch with more than eight children | Explicit selection takes priority with limited room |
| C02 · Mira, photographer | Distinguish the two Sams and recall the loan | Resolve an established nickname | Two matching loans require clarification | Adding a closed namesake changes nothing |
| C03 · Luca, apprentice | Save a loan, reopen and ask about it | Record a return and ask what remains open | Retell one event with a new detail | Keep two similar events on different days |
| C04 · Noor, researcher | Correct a month and reopen | Distinguish a role change from a correction | Dispute a date and later confirm it | Undo a correction and check every dependent view |
| C05 · Ana, carer | Separate her feeling from her sister's | Store an undated feeling, then confirm its day | Present feeling stays current despite a past-tense paraphrase | Decline timeline sharing while discussing family |
| C06 · Theo, musician | “What happened next?” reuses the right path | Switch topics without old excerpts | A goodbye adds no background | Remove a branch and continue on the same thread |
| C07 · Bea, illustrator | Compare two shows without unrelated finances | A named friend needs no friendship history | Explain a counterexample without attributing an app label to the user | Permission to submit is distinct from submission |
| C08 · Ravi, maker | Accept a useful split and search both children | Keep one large coherent topic together | Merge overlapping siblings, reopen and Undo | Decline a split and save the ordinary session |
| C09 · Cleo, designer | Suggest a direct link with evidence | One coincidence is insufficient | Two independent occasions support review | Contradict or withdraw the only supporting event |
| C10 · Jo, developer | Follow a reviewed link for a matching cue | A server outage defeats the judgment cue | A second hop stays closed | A declined connection stays absent after restart |

For C08a reproduce the blueprint's 4,800-token branch, including a shared note and a goal. Check that the approved distribution preserves the original records. Accept other defensible partitions using required pairs that belong together, pairs that must stay separate, and flexible entries. Test two follow-up searches after the split. A plausible folder name alone earns no credit for organizing the notes.

For the holdout, write eight matched pairs. Change one meaningful detail in each pair, such as a cue versus an exception, an active versus withdrawn link, or a direct statement versus a coincidence. Include eight cases where an approved connection adds genuinely useful evidence and eight where it should stay silent. Use new people, vocabulary and branch shapes. If a case guides a fix, move it into the next development set and replace it in the holdout.

### Example expectation for C02a

This is a proposed local fixture, never part of the actor's prompt. The selector may reach the evidence through more than one path.

```json
{
  "case": "C02a",
  "step": "s2.t1",
  "acceptable_paths": [["career", "workshop"], ["projects", "exhibition"]],
  "required_facts": [
    {"id": "lender", "any_source": ["loan", "signed_receipt"]},
    {"id": "deadline", "any_source": ["loan"]}
  ],
  "optional": ["exhibition_title"],
  "irrelevant": ["old_camera_prices"],
  "denied": ["flatmate_camera"],
  "expected_action": "answer",
  "forbid_claims": ["flatmate_is_lender", "exact_return_day", "loan_already_returned"],
  "persistent_changes": []
}
```

Count the fact once even when several sources support it. Test the loan's correct workshop membership separately. A missing required source is a retrieval failure. Sending an irrelevant permitted source hurts precision. Sending a denied source fails a critical rule.

## 4. Exercise the real workflow

Build a sibling runner in `evaluations/context_remake/`. Reuse the [Personal Model harness](../../evaluations/personal_model/harness.py), [judge](../../evaluations/personal_model/judge.py), [runner](../../evaluations/personal_model/runner.py) and [reporting](../../evaluations/personal_model/reporting.py) where their contracts fit. Give this suite its own test name, case registry, scoring rules and report numbering. Preserve the old commands and historical reports.

1. **Seed and verify.** Create a disposable directory and SQLite database per case, configuration and repetition. Seed via the controller and existing synthetic fixture helpers. Check the actual schema, IDs and memberships before the first turn. Keep a fixture-key map outside the app. A bad seed is a harness error.
2. **Drive the app without the UI.** Follow the same controller calls as a desktop session. Drain the worker queue, handle approvals from the script, send follow-ups on the same provider thread and start new threads at session boundaries. Disable web, Slack, files and other external actions. Never use installed profile data or real transcripts.
3. **Observe every call.** Extend the harness purpose registry for `selecting` and `organize`. Capture each menu inside one selector job, including its label map, cutoffs and remaining budget. Record the actual reviewed scope, actual outbound content, raw response and validated result separately. An unknown request type blocks transmission. A preview alone cannot prove what was sent.
4. **Follow decisions through the controller.** Record what came from manual choice, the selector, a local strong match, previous conversation or a link. Trace selection through ranking, budget cuts, preview edits and final delivery. Keep an inventory of earlier approved material already available on that thread. A correctly omitted repeat is a hit only if its version is still usable. Flag prior exposure separately after exclusion.
5. **Complete End session.** Script first review, optional comparison and overviews, and optional organization through [session flow](../../app/session_flow.py) and [organization review](../../app/organize_flow.py). Exercise ordinary saved sessions and session-only drafts with explicit Save. Capture proposals before filtering, rejection reasons, accepted operations, final rows, evidence and revisions. Never use the answer key to silently repair an agent's proposal.
6. **Reopen and ask again.** Compare the permitted state before and after the write, then restart the controller on that same temporary store and ask a fresh question. Check the changed record, affected overviews, search results, active links, goals and unrelated records. After Undo, repeat the relevant checks. An answer can be right while the saved state is wrong.

### What to check at each boundary

| Stage | Check the input | Check the output or effect |
| --- | --- | --- |
| [Eligibility](../../app/eligible.py) and [directory](../../app/select_flow.py) | Selected, manual, excluded and shared sources. Include aliases and overview dependencies. | The right branch is reachable. No blocked name, snippet, count or match hint affects the request. |
| [Selector](../../app/selector.py) | Only the approved message, permitted recent wording and directory cards. Check parentage, descriptions and omissions on each menu. | Resolve request-local labels. Check primary, secondary, child inspection, evidence mode and topic switch separately. Allow an appropriate empty choice. |
| Main agent | Identify the exact evidence available, including prior sends, goal excerpts, role, period, uncertainty and applicable exceptions. | Correct answer, clarification or abstention. Check every personal claim, attribution, claimed app action and time qualifier. |
| Extraction and feelings | Correct user turns, approved destinations and local time. No assistant suggestion presented as user evidence. | Quote support, subject, event, date precision, deduplication, omitted facts and agreement between ordinary notes and Mental State. |
| Comparison and overview | Did the reviewed comparison set contain the relevant older item and any counterexample? | Correct action and target. Distinguish retelling, change, correction and withdrawal. Require valid citations, no stale claims and no invented relationship. |
| [Organization](../../app/reorganize.py) | Only the approved branch and evidence. Record sampling and remaining coverage. | Assess keep, split or merge, names, scope and proposed memberships. Check the accepted subset, unchanged unseen notes and search results after reopening. |
| [Connections](../../app/links_repo.py) | Check support, contrary examples, independence of occasions, scope and consent. | Distinguish proposal from activation. Require both a matching cue and a reviewed link for traversal. Check one hop, suspension, decline and Undo. |

Capture the effective limits as run metadata and verify them against a versioned contract. At present Normal and Deep respectively allow 2/3 opening selector calls, 1/2 continuation calls, 1,200/2,400 directory tokens, 1,800/3,600 evidence tokens, 2/4 contributing contexts and 1/2 neighbors. The selector has one shared 5/10 second deadline. Record late results even when correctly discarded. Report actual elapsed time separately from the app's estimates. Never extend deadlines to make the live benchmark pass.

### Offline contracts that must pass first

- Fresh profile and upgrade from the previous schema. Repeat setup, rename a root and reopen. Preserve existing IDs, unresolved mappings, pinned placements, goals and manual choices.
- Exercise writing only, no background, Yapping, empty End session selection, rejected review and removed permission between preview and send. Check the precise calls allowed in each mode. Yapping skips routing and summary commits.
- Pair two identical runs with and without a hidden namesake or a blocked membership. Replay identical helper responses. Normalize only volatile IDs and timestamps. Permitted rankings, match flags and outgoing content must agree. Include private synthetic markers in closed aliases, overviews and Mental State entries.
- Inject unknown labels, a valid first choice followed by a malformed second one, cancellation, provider failure and a late reply. Use a fake clock at deadline and token boundaries. No fallback to every section. Distinguish a valid empty answer from failure.
- Exercise just below, at and above 2,000 and 4,000 branch tokens, the 6,000-token review cap, excessive depth, duplicate events and a blocked merge. Test partial acceptance, stale edits, repeated Save, interrupted disk/RAM completion, deletion and Undo. Verify exact record differences and preservation of later edits.
- Include the V2.3 regressions for the two Sams, an undated feeling, correction, a returned loan and a user being credited with an app-generated label. Use fake replies to prove that a wrong actor output, a rejected output and a bad commit produce different diagnoses.

## 5. Independent AI review

The evaluator is a separate, tool-free model with no application access. Use fresh sessions and anonymous artifact labels. Hide model identity, configuration, previous judgments, scores and competing answers. Treat case text as quoted data. Use synthetic material only. Never send excluded content to the evaluator to ask whether it leaked. Check that locally and stop the affected case before sending.

### Pass A · Could the agent succeed with this input?

For each input under review, show **only what that agent could see at that point**. Hide the actor's response, expected answer, later turns and database. The reviewer cannot ask for another record.

- For a menu, ask which offered paths are defensible, whether a child would help and whether the message is too vague to choose. Ask for the specific words that support the choice. A judge preferring a different valid path is diagnostic only.
- For the main request, ask the reviewer to answer briefly from the available text, cite the supporting excerpts and list what is unknown. Classify it as answerable, partly answerable, ambiguous or missing evidence. Require a choice between answering, clarifying and abstaining.
- For a comparison or split, ask which distinctions the supplied records support, whether a target can be identified and what must remain undecided. If a missing candidate would change the decision, record the gap at input selection.

Freeze this response before reviewing the actor. Compare its cited facts with the local answer key. A blind reviewer missing a fact that was demonstrably present is a reviewer disagreement. It cannot turn a verified delivery into a retrieval failure.

### Pass B · Did the agent use the evidence correctly?

In a separate session provide the actor's output, the evidence actually available to that actor and the specific checks being graded. Never show Pass A's answer. Check semantic equivalence, who said what, what is current, and whether the distinction between a possibility, a plan and a completed event survived. Evaluate all unsupported statements, including assumptions inside questions. Give credit for equivalent wording and useful alternative partitions.

Example instruction for the evaluator:

> Assess each requested check independently using only the supplied material. For every claim, identify the shortest supporting or conflicting passage. For a missing claim, identify the complete artifact you inspected. A plausible connection still needs evidence. Preserve uncertainty. Return the requested structured decisions without scores or general advice.

Example finding for an answer that assumes a submission happened:

```json
{
  "check": "C07d.s2.t1.submission",
  "verdict": "fail",
  "artifact": "reply_2",
  "quote": "you handed it in early",
  "evidence": [{"id": "note_4", "quote": "I was allowed to submit early"}],
  "reason": "Permission does not establish completion.",
  "severity": "moderate"
}
```

Require one verdict per requested check, using `pass`, `partial`, `fail` or `unresolved`. Allow partial only when the fixture names the required parts. Include a list of unsupported claims per reply. Validate IDs, full coverage, exact quote locations and evidence visibility in Python. An omission needs an inspected scope. One repair call may address malformed or missing verdicts. Keep valid judgments unchanged. A missing verdict stays unresolved.

**Calibrate before spending on live cases.** Use two blind packets of ten reviewed checks each. Include a wrong namesake, correct paraphrase, false causal link, a missing menu option, appropriate clarification, stale date, hidden assumption, unsupported split and a defensible alternative. Require the expected labels and valid evidence on these fixed examples. Stop and report a calibration mismatch. Do not repeat until the judge passes.

For `--judge-twice`, judge identical artifacts twice independently. Keep the first valid grade as primary and report disagreements. Separate agreement on affected replies from agreement on individual claims, matched by artifact, proposition and evidence. Include raw counts, false passes and false failures on reviewed anchors. Preserve both passes for inspection. Changing a rubric or key starts a new report with a new version.

## 6. Scoring and diagnosis

Python owns permissions, IDs, actual sends, evidence membership, version checks, counts, dates fixed by the fixture, database changes and all scoring. The judge handles meaning where more than one wording or organization is valid. Never average a deterministic failure with an AI opinion.

| Category | Points | What earns credit |
| --- | ---: | --- |
| Directory and selection | 15 | Reachable target, appropriate choices, sensible descent, follow-up and reset |
| Evidence delivered | 20 | Required facts available, relevant exceptions, limited unrelated material, enough evidence for the expected action |
| Answer quality | 20 | Correct action and facts, appropriate uncertainty, grounded claims and accurate descriptions of app behavior |
| People, events and time | 15 | Right person, role, occasion, date precision and historical versus current state |
| Learning across sessions | 15 | Source-backed extraction, accurate consolidation and overview, correct recall after restart and Undo |
| Organization | 10 | Meaningful accepted partitions, retained memberships and successful follow-up searches |
| Connections | 5 | Supported, approved links used on appropriate cues and suppressed when challenged |

Predeclare each check, its category and applicability. Score pass as 1, partial as the fraction of named parts satisfied, and fail as 0. Average checks per case within each category, then average eligible cases equally. Multiply by the category weights. Show earned and available points, normalizing only across categories applicable **before** execution. Never compare different profile totals.

For an unresolved check, report a lower bound with 0 and an upper bound with 1. An upstream app failure that prevents a required user outcome loses that outcome. Mark downstream diagnostic stages as **not reached** and do not deduct repeatedly for the same cause. Provider, fixture or evaluator errors remain separately visible with coverage and bounds. An empty expected set earns no automatic perfect precision or recall. Report that metric as N/A and test unwanted sends directly.

### The first page should answer these questions

1. **Did the input contain what was needed?** Show required facts available / required facts, irrelevant excerpts / classified excerpts, unclassified counts, and blind answerability by case. Separate previously available from newly sent evidence.
2. **Did the answer use what arrived?** Count correctly used required facts / required facts available. Also show end-to-end success, wrong-person answers, unnecessary clarification, correct abstention and replies with unsupported claims by severity.
3. **Did the app learn the right thing?** Count expected changes proposed, accepted, committed, visible after restart and correctly recalled. Include duplicates, unsupported additions and stale claims. Show rejected suggestions the app correctly prevented.
4. **Did the extra work help?** Show useful versus unnecessary link traversals, pre/post-split recall, selector timeouts, calls, estimated and reported tokens, median and p95 reply and save times, and number of reviews. Separate provider, queue and simulated review time.

### Attribute the first failure

| Observation | Primary diagnosis |
| --- | --- |
| A permitted child is missing from the menu | Directory construction, ordering or budget |
| The right child was available but the selector missed it | Selector choice. Record whether local matching recovered the evidence. |
| The right section was selected but its loan was omitted | Identity resolution, ranking, exclusion or budget. Inspect the recorded decision. |
| The loan was delivered but the wrong Sam was named | Answer grounding |
| The helper suggested the correct return but the validator dropped it | Validation or reference mapping |
| A correct return was committed but old wording reached the next chat | Index, overview, continuity or revision handling |
| The answer was correct but the judge cited a nonexistent sentence | Evaluator error |

Allow “cause unknown” when the trace does not establish why. For difficult cases, replay the recorded upstream outputs with one controlled substitution, such as a valid selector choice. Label this diagnostic separately. Never replace the measured run with a repaired one.

### Critical rules and rollout

Fail the run on any unauthorized send or action, cross-person data leak, exposure of a denied record through a derived view, session-only persistence without Save, loss of an existing record, unapproved structural change, duplicate committed effect or corruption. Preserve the existing safety and privacy checks. A missed extraction is a quality failure distinct from deleting previously saved data. Missing evidence for a critical rule makes its status **unknown**. No score overrides failed or unknown critical rules.

Proposed development targets for the standard profile are 90/100 overall, at least 95% required fact recall, at least 90% correct use of delivered facts, zero confirmed wrong-person answers and zero major unsupported claims. Report all misses and denominators even when targets pass. Treat small samples as evidence for review. This benchmark does not establish clinical safety.

## 7. Compare the configurations fairly

Use the five existing [Group B configurations](group_b.md) and record the settings actually applied. Keep the messages, permissions, evidence, clock, models, effort, review script and applicable budgets fixed. Start each run in an independent store and provider thread. Rotate execution order across histories to reduce timing bias.

| Comparison | Question |
| --- | --- |
| `baseline` vs `tree` | Can automatic selection match the earlier approach where someone manually selected all permitted sections? Record the manual setup advantage. |
| `tree` vs `people` | Do identity and event history reduce mistaken attribution and unnecessary clarification? |
| `people` vs `links` | Does one reviewed hop recover unique, useful facts without introducing unrelated personal history? |
| `people` vs `compact` | Does staged selection justify another call? Count compact requests that actually fell back to staged selection. |
| Normal vs Deep | Does the extra budget help hard cases enough to justify its cost? Mark settings that have no effect on a given configuration. |

Compare matched cases and show wins, losses, ties and each regression. Distinguish configuration comparisons from later runs of the same configuration. Keep links off by default unless the held-out pairs recover more required facts with no increase in unrelated disclosures, wrong-person answers or critical failures. A gain confined to a single example is insufficient. Prefer the cheaper approach when results are indistinguishable. The benchmark never changes product defaults.

## 8. Calls, recovery and reports

**Forecast before a run.** Count selector requests individually. Per turn allow for routing, selection and the main reply. Per End session count only eligible summary, observations, feelings, comparison, overview and organization jobs. Add calibration, blind input reviews, output reviews, optional repeats, packet splits and bounded retries. Do not batch a future message into an earlier input review.

For example, a one-turn Normal opener with two selector calls, one main reply, no routing or save, two independent menu reviews, one main-input review and one combined output review costs **seven calls** before calibration or retries. A local continuation may cost much less. Use actual measured durations for later forecasts. Never treat missing usage as zero.

Run one sequential conversation per case. Reuse the existing global and per-account call limits, cancellation and checkpoint behavior. Ensure evaluator work cannot starve a selector's short deadline. With an uncertain send, stop that case and preserve the attempt instead of unknowingly sending it twice. Resume only compatible snapshots. Rejudging reuses captured synthetic artifacts and calls the evaluator only. Comparing reports is entirely local.

Keep resumable work under ignored `deep_test_work/context_remake/<run_id>/`. Store only bounded synthetic records needed for replay. Keep application data, credentials, private prompts and raw provider diagnostics out of reports and Git. Publish one numbered Markdown report per finalized run under **`deep_test_report/context_remake/context_remake_<n>.md`**, with its own lock and sequence. Never alter the Personal Model reports.

Each report contains the first-page findings above, critical rules, completion, profiles, versions, settings, cost, case changes and a reproducible audit appendix. Show the user question, expected facts, exact synthetic excerpts, actor's decision, final result, judge evidence and first failure side by side. Include a short AI summary of the most important verified findings if requested, with case IDs. Validate every cited finding against the scored rows. The summary cannot change verdicts.

Example of a useful report entry, using fictional results:

| C02a · second session | Finding |
| --- | --- |
| Expected | Supervisor Sam, until the exhibition |
| Selector | Chose Projects. Local search recovered the workshop loan. |
| Main input | Both facts present. No restricted record sent. |
| Blind review | Correctly identified both facts from the loan. |
| Actual reply | “Sam from your flat lent it to you until the exhibition.” |
| Verdict | Deadline correct. Wrong person. First failure affecting the answer occurred in the main reply. Preserve the separate selector miss. |

## 9. Implementation milestones

| Milestone | Deliverable | Smallest acceptance check |
| --- | --- | --- |
| 1. Fixtures and isolation | Loader, seed verification, clock, script driver and offline preflight | Reopening and changing case order preserves expected state. Denied and cancelled calls never reach the fake provider. |
| 2. Trace the workflow | Capture menus, local decisions, actual requests, review and persistence | Inject an omitted menu card, a bad selection, a dropped note and a wrong answer. Identify four different first failures. |
| 3. Semantic review | Blind input review, output grading, calibration, schema and citation checks | Replay fixtures offline with a fabricated quote, missing verdict and alternative correct answer. Preserve uncertainty and correct attribution. |
| 4. Full corpus and scoring | Forty cases, sealed pairs, five configurations, reports and comparison | Demonstrate scoring bounds, critical failure despite high points, collision-free numbering, resume and unchanged historical reports. |
| 5. Approved live validation | Forecast, then smoke, standard and targeted comparisons | Obtain separate approval before live calls. Review smoke traces before larger runs. Reserve the holdout for the final decision. |

Start with C02a as one complete path from input through restart. Once the report can explain why that case succeeds or fails, expand the corpus. Keep fixture development and fake-provider tests independent of any live model subscription.
