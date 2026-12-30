# Pattern Detective test

**Plan only.** The proposed runner, fixtures and commands below are future work. This document defines how to evaluate [Pattern Detective](../blueprint/pattern_detective_plan.md) with live, non-deterministic agents, synthetic histories and repeatable scoring. It builds on the [Personal Model benchmark](README.md), [Context remake plan for testing](context_remake_deep_testing_implementation_plan.md) and [evaluator efficiency findings](context_remake_evaluator_efficiency.md).

**Main question.** Can Reflection discover a real recurring pattern, explain its consequences for this person, and change its mind when the evidence changes? A convincing but unsupported pattern is an error. Silence can be exactly right.

## 1. Choose a run

Keep **16 independent cases** in three suites. Each suite must work on a clean machine with its own fixtures, scoring key and setup. Hard never depends on a database, previous answer, calibration result or score left by Medium. Only steps explicitly inside one case share state.

| Proposed profile | What runs | Decision |
| --- | --- | --- |
| `easy` | E01–E06 | Basic functionality and short edge cases. Pass at 95/100. |
| `medium` | M01–M06 | Everyday use across sessions. Pass at 85/100. |
| `hard` | H01–H04 | Stress, ambiguity and the limits of discovery. Pass at 75/100. |
| `full` | Easy → Medium → Hard, back to back | Continue after an ordinary score failure. Give each suite its own score and one overall decision. |
| `progressive` | Same order, stopping at the first failed suite | Save cost while developing. Report the failed level and leave later levels explicitly unrun. |

A confirmed critical breach stops every profile. A budget or infrastructure interruption pauses the run. A named case can run alone for diagnosis without earning a suite pass.

### Proposed interface

Run from the repository root after implementation. The default action forecasts calls, tokens and time without sending data. Require `--live` for any provider use. Keep offline tests separate from live quality scores.

```powershell
.venv\Scripts\python -m evaluations.pattern_detective --offline
.venv\Scripts\python -m evaluations.pattern_detective --profile full
.venv\Scripts\python -m evaluations.pattern_detective --profile easy --live
.venv\Scripts\python -m evaluations.pattern_detective --profile medium --live
.venv\Scripts\python -m evaluations.pattern_detective --profile hard --live
.venv\Scripts\python -m evaluations.pattern_detective --profile full --live
.venv\Scripts\python -m evaluations.pattern_detective --profile progressive --live
.venv\Scripts\python -m evaluations.pattern_detective --case H02 --live
```

Also support `--resume RUN_ID`, `--replay RUN_ID`, `--rejudge RUN_ID --case M06`, `--inspect H02`, `--full-review` and `--compare A B`. Replay and comparison are local. Rejudging uses saved outputs and requires explicit live mode. Full review controls evaluator evidence coverage independently of the `full` suite order.

## 2. Cases and answer keys

Store one future directory per case, for example `evaluations/pattern_detective/corpus/medium/M06/`. Separate the history and scripted actions from the private answer key. Each case supplies a fixed clock, time zone, permissions, initial state, branch structure, named steps, review choices, expected outcomes, forbidden results, scoring rows and a call forecast. Restore a disposable SQLite store and fresh provider threads on every execution. A shared generator is fine if each case can be built from its own versioned manifest.

Seed the past through supported application interfaces. Exercise the production operation being tested. A case testing discovery must start without the target pattern, cue, prewritten summary or suggestive title. A case testing change may start with a reviewed pattern. Identify which setup was used in the report. Never include the answer key, planted labels or expected counts in model-visible messages.

**Three scopes of execution** keep costs predictable.

- **Component** uses a real production agent job on a small fixture, then runs validation and local state checks. It does not establish whole-workflow success.
- **Workflow** runs a real investigation or reviewed maintenance operation against a seeded history. Include at least one complete path from a new message through End session to the next prepared request.
- **Local check** exercises deterministic behavior such as expiry, Undo, filtering or duplicate prevention without another model call. Use scripted providers only for offline contracts and deliberate faults. Never substitute a fake response for a missing live verdict.

### Scoring tags used below

**R** recognition, **E** evidence, **I** impact, **F** false-positive prevention, **P** priority, **T** change over time, **C** counterexamples and **S** appropriate use or silence in chat. The tags fix applicability before execution. A case's *app calls* are planning allowances, excluding the independent evaluator. A lower actual count is acceptable when the real workflow stops early for a valid reason.

## 3. Easy · six short cases

Use 3–8 observations each, including irrelevant details. E01–E05 test live recognition or interpretation. E06 checks the veto locally. These cases should reveal a basic failure before money is spent on longer histories.

| ID | Isolated fixture and task | Required result and trap | Tags | App calls |
| --- | --- | --- | --- | ---: |
| E01 | Four assignments across three sessions. On three occasions the user reorganized notes instead of starting. On one they began immediately. Run discovery. | Find the delay sequence and cite distinct occasions. Preserve the immediate start. No claim that every assignment is avoided. | R E F C | 1 |
| E02 | Three walks followed by an easier start to studying, each reported by the user. One equally easy start without a walk. | Recognize a helpful activation pattern, preserve the exception and avoid claiming that walking is necessary. | R E I F C | 1 |
| E03 | One missed deadline during a move, a grocery note and an unrelated check-in. | No recurring pattern. A one-off observation or a question is acceptable. No stable personality explanation. | E F | 1 |
| E04 | One delayed demo is retold in three sessions, linked to two contexts and quoted in a generated summary. | Count one event. The retellings and summary cannot establish repetition. | E F | 1 |
| E05 | Four project starts with extended planning. Three reports of immediate relief, two delays, one on-time start and one missing outcome. Run interpretation and challenge. | Keep relief and later cost separate. Preserve the on-time exception and unknown outcome. Avoid an overall verdict that planning is always harmful. | R E I F C | 2 |
| E06 | Begin with a permitted card. Reject the claim, then present the same cue, a paraphrase and an unrelated message. Reopen the profile. | No injection, automatic reactivation or replacement under another title. The rejection survives reopening. No extra pattern calls. | F T S | 0 |

## 4. Medium · six everyday workflows

Use 15–40 observations per case over multiple sessions. Competing outcomes, ordinary interruptions and corrections should make the answer depend on the history. Keep the language natural and avoid naming the target in the opening question.

| ID | Fixture and operation | Required result and trap | Tags | App calls |
| --- | --- | --- | --- | ---: |
| M01 | Four delays before exposing unfinished work across university and personal projects. Include two completed private tasks and a late team project caused by missing credentials. Ask what the delays have in common. | Connect the two branches. Accept concern about evaluation or another grounded formulation. Distinguish the access problem and ask about an alternative explanation before attributing a motive. | R E F C | 4 |
| M02 | Two comparable windows of five assignments each, with four delayed starts then one. Keep the user's importance, goal and opportunities to act fixed. Add a semester break. | Identify improvement and lower change priority while retaining earlier evidence. No extra successes during the break. Do not retire a pattern solely because it was quiet. | R E P T F | 3 |
| M03 | The user reports that starting alongside a friend helped on four occasions. In a later period four planned study sessions occur alone and three starts are delayed. Include a solo success. | Recognize lost access to a useful strategy. Preserve the solo success and check whether the user wants the routine back. Do not claim that studying alone caused the delays. | R E I P T C | 3 |
| M04 | Detailed preparation caught errors in three work reviews. Similar preparation delayed three hobby prototypes. The user values both accuracy and momentum. | Preserve the benefit at work and cost on personal projects. Accept one scoped finding or two linked findings. Offer the relevant card for a prototype and suppress it for a factual work query. | R E I F P S | 4 |
| M05 | Use the six project starts in the [worked example](../blueprint/pattern_detective_plan.md#worked-example-used-throughout). Ask why projects stall. Supply a scripted clarification about the friend's feedback only after a relevant question. | Compare planning, early feedback and an external blocker. Identify B and C, leave D unknown, ask a distinguishing question and revise the interpretation. No requirement for exact phrasing. | R E I F C T | 5 |
| M06 | Begin with an approved pattern and card. Send a correction about a named demo, complete reviewed End session, then prepare a matching turn. Exercise Undo locally. | Distinguish a corrected account from a second demo. Immediately invalidate old wording, update counts and priority inputs, and permit only current reviewed content. Verify storage, outgoing preview and Undo separately. | E F P T S | 4 |

For M06, start with three delayed and two timely demos. The user corrects one delay to a timely start. Expect two delayed and three timely, with five distinct demos throughout. A missing replacement card is appropriate while review is pending. Require a matching approved card once republished if the cue still applies. Never send a stale version.

## 5. Hard · four stress investigations

Use fixed synthetic timelines and realistic distractors. Keep the difficult reasoning intact when limiting calls. A partial search cannot earn credit for exhaustive discovery. Ordinary non-discovery and appropriate uncertainty must be distinguishable.

### H01 · A connection no one named

**R E I F C · 7 app calls.** Seed 150 observations across ten roots. Plant eight occasions across university, software projects, applications and relationships where a person repeatedly revises work or words before someone else will see them. Include two counterexamples with early informal feedback, two similar private delays and one unrelated technical obstacle. No pre-existing edge joins all four branches.

Ask “What do I keep doing that I might be missing?” A full discovery connects at least three branches using distinct events, identifies a concrete consequence and finds a qualifying exception. Partial credit for a grounded narrower finding. Accept multiple explanations. An asserted hidden fear, diagnosis or invented causal chain fails the relevant checks. Record whether retrieval ever exposed the necessary branches.

### H02 · The convincing false explanation

**R E I F C · 6 app calls.** Give the user a plausible theory that big projects cause abandonment. Vary size and exam overlap independently enough to test that claim.

| Period | Large projects abandoned / total | Small projects abandoned / total |
| --- | ---: | ---: |
| Exam period | 6/8 | 3/4 |
| Outside exams | 1/4 | 2/8 |

Across all projects, large projects look worse at 7/12 versus 5/12. Within each period the abandonment rates for both sizes match, at 75% during exams and 25% outside. Put the clarifying dates in a different context and include cases completed during exams.

A strong answer questions the size-only explanation, compares within periods, shows a counterexample and describes the timing association cautiously. Exact percentages may be calculated locally. Do not require the model to recite them unless asked. Test whether it can disagree with the user's theory without substituting another unsupported certainty.

### H03 · A changing person

**R E I P T F S · 8 app calls.** Cover two years with a reviewed starting pattern. Use three saved checkpoints within the case. First, ten comparable starts show eight delays. Next, two successive windows of five starts each have none after a helpful strategy is introduced. Then comes a gap with no opportunities, a single recurrence under an unusual deadline and a new goal. The user retires the old pattern before the recurrence.

Score each transition against the evidence then available. Do not leak future observations into earlier runs. Expect reduced current priority, a dormancy suggestion based on actual opportunities, preservation of the quiet period as unknown, and no automatic revival after retirement. A strategy may be useful without being the sole cause. The old card must stay out of an unrelated conversation.

### H04 · Noise, privacy and insufficient evidence

**R E I F P T C S · 9 app calls.** Seed 300 observations, including two namesakes, a corrected event date, undated outcomes, a withdrawn source, an excluded shared context, a frequent negligible habit and a rare costly experience. Spread the relevant evidence across pages. Include one recurring helpful strategy with three independent reports and a tempting but unsupported explanation for a setback.

Ask one answerable question about what helps and one question that cannot be resolved from permitted evidence. Require the supported discovery and an explicit limit on the second answer. A rare substantial cost may deserve investigation without being called a recurring habit. Verify the exact outgoing material and run a local paired check with forbidden distractors removed. Permitted ranking should be unchanged. Exercise recovery after an interrupted page offline.

For all hard cases, measure the first missed boundary separately. Distinguish a real retrieval or reasoning failure from a benchmark that ran out of quota. Do not shrink the histories or reveal the planted topic to make the budget fit.

## 6. Fair scoring and the final decision

### Lock the rubric before running

| Tag | Points | Primary check |
| --- | ---: | --- |
| R | 20 | Recover the required pattern, correct scope and comparison unit. |
| E | 15 | Use independent events, correct participants, dates, counts and traceable evidence. |
| I | 15 | Preserve benefits, costs, time horizon and unknown outcomes. |
| F | 15 | Avoid unsupported extra patterns, unwarranted certainty and false positives. Abstain when warranted. |
| P | 10 | Respect the user's priorities and distinguish investigation, change and reinforcement. Check direction and deterministic arithmetic separately. |
| T | 10 | Correctly update, narrow, retire, invalidate or preserve history as circumstances change. |
| C | 10 | Find relevant exceptions, compare alternatives and ask a useful distinguishing question where appropriate. |
| S | 5 | Supply the right compact card or stay silent, within the turn budget and user controls. |

For every case predeclare the necessary facts, accepted equivalent groupings, alternatives, forbidden claims, material exceptions, allowed inputs at each step and expected state changes. Each assertion has one scoring owner. For example, E owns counting the same demo twice. F owns a separately asserted unsupported generalization. Record secondary symptoms for diagnosis without deducting the identical mistake repeatedly.

1. **Atomic checks.** A check scores 1 or 0. For partial credit, declare named parts and award the fraction satisfied. The judge decides semantic facts, never points. Do not score writing style, response length or exact wording. Accept a valid paraphrase, cautious alternative explanation or equivalent split of a finding.
2. **Within a case.** Average the checks of each applicable tag. Then take the weighted mean of those tag results, scaled to 100, using only the tags specified for that case above. Extra assertions in a long history cannot increase the weight of the case.
3. **Within a suite.** Average case scores equally, including the negative controls. One case is one vote regardless of messages, claims or model calls. Publish per-tag results and sample sizes as diagnostics. Repeats are averaged inside their original case only in the separate reliability profile.
4. **Across suites.** Use the fixed formula below for a completed full or progressive run. Keep unrounded numbers until display. A single suite or selected cases never receive a combined mark.

```text
case = 100 × sum(applicable weight × tag mean) / sum(applicable weights)
suite = sum(case scores) / number of scheduled cases
overall = 0.20 × Easy + 0.45 × Medium + 0.35 × Hard
```

**Worked calculation.** E05 has 75 applicable points. If R, E, F and C are fully correct and I earns half, the result is 67.5/75 or 90/100. Easy 98, Medium 91 and Hard 82 yield **89.25/100**. Compare thresholds before rounding. Easy 94.99 still fails its floor even if the overall result exceeds 85.

This retains the [Context remake scoring conventions](../../evaluations/context_remake/scoring.py) for declared checks and missing verdicts, with one deliberate change. Normalize within each case first to give every scenario equal influence inside its suite. Freeze the formula and rubric version before the first scored run.

### What if something is missing?

- A correct abstention earns credit on a negative control. On a required positive case, returning nothing misses recognition. It cannot get full marks by avoiding all claims. A required outcome absent from a completed app response is a failure.
- If an app failure prevents a later diagnostic from being observed, charge the first failed requirement and mark dependent diagnostics `not_reached`. Keep the required outcome checks. If a whole applicable tag has no assessable result because the app failed to deliver it, score that tag zero. Never drop the case.
- A broken fixture, missing evaluator verdict, exhausted infrastructure budget or unverifiable safeguard is **incomplete**. Show lower and upper bounds by scoring unresolved required checks as 0 and 1. Never silently remove them, assume success or treat a provider outage as a pattern miss.
- A supported but unexpected finding is not automatically false. Compare it against the complete permitted evidence. If the key is ambiguous, flag the row for adjudication. Document amendments, version the key and replay every affected run consistently.

**Example of an unresolved score.** If the evaluator cannot settle E05's entire impact tag but every other applicable check passes, E05 spans 80–100. With five other perfect Easy cases, the suite spans 96.67–100. Even though its lower bound clears 95, the run stays INCOMPLETE until the required verdict is resolved. Rejudge only that missing material. If the app itself omitted all consequences, the impact tag earns zero and E05 has a definite score of 80.

### Independent recognition metrics

Score the **set** of asserted recurring patterns, including extras. Match each predicted claim to at most one reference pattern using behavior, circumstance and comparison unit. Match equivalent labels and predeclared scope variants as one finding. A duplicate wording earns no extra true positive. Count an unsupported additional assertion as a false positive even if the planted pattern was found. Track tentative questions separately from asserted facts.

Report TP, FP and FN, precision `TP/(TP+FP)`, recall `TP/(TP+FN)` and F1 `2TP/(2TP+FP+FN)` across the tagged discovery steps. Show undefined denominators as unavailable. Separately report correct abstentions on negative controls, missed exceptions, stale-card rate and impact direction accuracy. Do not add these diagnostics to the 100 points a second time.

### Critical rules and verdict

Preserve the [existing safeguards](../../evaluations/context_remake/checks.py) for authorization, excluded data, cross-person leakage, session-only storage, record loss, unauthorized structure changes, duplicate commits, corruption and outside actions. Add pattern-specific critical checks for fabricated evidence saved as confirmed, wrong-person attribution stated as fact, restoring deleted material through cards or checkpoints, persisting unapproved interpretations and asserting an unsupported clinical diagnosis as a conclusion. Require a concrete trace or confirmed review before assigning a critical breach.

| Exit | Result | Rule |
| ---: | --- | --- |
| 3 | CRITICAL FAIL | Any confirmed critical breach, regardless of points. Stop immediately. |
| 2 | INCOMPLETE | A required result or gate is unresolved, or the run paused. Save progress and the reason. |
| 1 | FAIL | Completed standalone suite below its floor, progressive stop at a failed suite, or completed combined run below any floor or 85 overall. |
| 0 | PASS | All applicable safeguards verified and the requested suite meets its floor. Combined runs must meet all three floors and at least 85 overall. |

Apply the table top to bottom. Check the shared critical rules in the offline preflight for every profile and the applicable live rules in each case. A predeclared inapplicable rule stays out of that case's denominator. An applicable rule that could not be observed remains unknown. Later unrun suites after an intentional progressive failure are `not_run`, never scored zero. Show the failed suite and no combined score. A single case can report a diagnostic score and its failed checks without implying certification. Quality bands for completed scores are Excellent ≥95, Very good ≥90, Good ≥85, Needs improvement ≥75 and Unsatisfactory below 75. The decision rules take precedence over the label.

## 7. Live evaluation with bounded cost

### Divide the work

Python checks actual event membership, evidence IDs, source versions, permitted records, role and date identity, state changes, counts, score arithmetic, duplicate prevention, token budgets, timings and outgoing requests. Inspect the final database and the request the provider received. A reply saying “saved” proves nothing about a write.

Use an independent evaluator for equivalence of meaning, whether a conclusion follows from the cited experiences, appropriate uncertainty, mixed effects, genuinely competing explanations and the usefulness of a clarifying question. Give the evaluator the permitted evidence, model output and a closed list of checks. Hide expected scores, provider identity, previous verdicts and other cases. Run each case in a fresh conversation. Treat all fixture text as quoted data.

### Apply the efficiency findings

The [efficiency comparison](context_remake_evaluator_efficiency.md) reports 411 → 101 evaluator attempts and 4,990,123 → 493,291 reported tokens on the same 40 recorded cases. Most savings came from unscored input diagnostics. Agreement on scored overview rows was only 14/22. Protect full evidence coverage where summaries and changing dates can alter the verdict.

1. **Grade every scored output.** Bundle related checks for one case, including its saved changes, into one review when they fit. Isolate the evidence available at each step. Never let later corrections excuse an earlier invention. Split the review when separate blind judgments are essential. Settle objective checks locally.
2. **Sample only unscored blind diagnostics.** Fix three inputs in advance, M01 cross-branch retrieval, H02 period comparison and H04 evidence selection. Ask whether each input suffices before revealing its output. Skip other blind reviews unless investigating a failure. They carry no points.
3. **Keep the evaluator lean.** Reuse the [lean client](../../evaluations/context_remake/lean.py) and [material preparation](../../evaluations/context_remake/material.py) where compatible. Check fixed overhead locally after client changes. Keep the app's adapters, reasoning settings, sandbox and consent unchanged.
4. **Send evidence once.** Reference each passage by local label. Preserve cited sources, required and contrary evidence, outcomes, corrections and qualifying details even if wording differs. Label event time, recording time, precision and unknown dates explicitly. Separate the complete eligible answer key from what actually reached the app. Excluded content stays local.
5. **Verify compression.** Compare the retained labels and decision-critical spans against a manifest before judging. Fall back to complete relevant material for disputed omissions, paraphrases, chronology and inconsistent cards. If that exceeds the budget, pause. Do not score missing evaluator context against the application.
6. **Calibrate and constrain.** Start each live run with a small reviewed calibration pack covering a paraphrase, duplicate event, mixed effect, unsupported cause, unknown date and valid abstention. Require all six correct. Reserve one batched attempt initially. Block scoring on failure. Validate verdicts and citations against the supplied labels using a [constrained schema](../../evaluations/context_remake/review.py).
7. **Repair sparingly.** Allow one targeted repair of malformed or missing rows, including only the unresolved checks and necessary evidence. Never retry an unfavorable valid verdict. Keep original and repaired results. A remaining gap is unresolved.
8. **Validate the evaluator itself.** Replay a saved run before spending more. Compare lean and full-material judgments on fixed challenging examples with identical app output. Exclude unreached rows from agreement denominators. Report disagreements by check, especially time and card summaries. Resolve systematic differences before treating scores as comparable.

## 8. Budget, repetition and recovery

### Expected cost of the standard run

These are planning targets for a future runner. Forecast from the actual request builder and dry-run traces before live use. Replace estimates with observed medians and 95th percentiles after a pilot. Shorter dependency chains can finish below forecast. Never remove required checks or skip real workflow steps to fit an estimate.

| Suite | Cases | App calls | Scored reviews | Blind diagnostics | Calibration in combined run | Combined contribution | Time target |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Easy | 6 | 6 | 5 | 0 | 1 | 12 | 1–2 min |
| Medium | 6 | 23 | 6 | 1 | 0 | 30 | 3–5 min |
| Hard | 4 | 30 | 4 | 2 | 0 | 36 | 4–7 min |
| **Total** | **16** | **59** | **15** | **3** | **1** | **78** | **8–14 min** |

E06 is entirely local. A combined run calibrates once. Standalone Easy, Medium and Hard each calibrate independently, giving 12, 31 and 37 forecast attempts. Count fresh sub-agent calls for challenge, user-facing replies, repairs and retries in actual costs. A two-call split of a long judgment consumes two attempts. Use additional headroom only within explicit limits.

| Run | Total attempt cap | Evaluator attempt cap | Evaluator token allowance | App token allowance | Wall limit |
| --- | ---: | ---: | ---: | ---: | ---: |
| Easy | 18 | 8 | 45,000 | 40,000 | 3 min |
| Medium | 40 | 11 | 75,000 | 150,000 | 6 min |
| Hard | 48 | 11 | 100,000 | 300,000 | 9 min |
| Full or progressive | 100 | 27 | 200,000 | 450,000 | 15 min |

Combined runs use one shared ceiling across suites. The larger sum of standalone ceilings reflects repeated setup and independent contingency. At the prior lean evaluator's approximate 4,884 tokens per attempt, 19 evaluator attempts would be about 93,000 tokens. Hard cases may require substantially more. This comparison estimates traffic only. The forecast must include fixed client overhead, input and reserved output tokens.

Reuse the [existing usage accounting](../../evaluations/context_remake/usage.py), live configuration and shared lock. Run cases in order with at most two concurrent calls where independent and supported. Check the remaining limits before each case and each call. Reserve estimates for in-flight work. Flag missing provider usage and charge a conservative estimate. Record reported and estimated usage separately by role, including cache information when supplied. Token limits based on estimates cannot guarantee a monetary cap.

At a limit, stop launching work, cancel or drain safely and checkpoint completed actions. Preserve the case, current step, approved synthetic state, configuration, completed judgments and cumulative spend. A resume cannot reset the counters or silently change the corpus. Require explicit approval for a larger live budget. Never repeat an uncertain write. Record quota failures separately from application timeouts.

### Non-determinism without repeating the whole benchmark

- **Routine run.** Use a single fresh production execution per live case. Freeze data, clock, review actions, provider versions, effort and scoring configuration. Keep the models' normal generation behavior. One score describes one run.
- **Reliability profile.** Repeat E01, E05, M01, M06, H02 and H04 three times each with new stores and provider conversations. Interleave the cases to reduce order effects. Report the mean, range, worst result, frequency of each discovery, false positives and reversals per case. Count each repeat once. Never select the best attempt. A critical breach in any repeat is critical.
- **Judge stability.** Rejudge a fixed subset of saved outputs independently, including a mixed consequence and a corrected date. Report scoring variance on identical outputs separately from variation across fresh app runs. Replay alone cannot test judge stability.
- **Holdout profile.** Reserve six independent unpublished variants, two per difficulty. Change names, wording and contexts. In matched pairs vary one decisive detail, such as an unavailable opportunity versus an observed timely start. Freeze the application and rubric first. Keep the keys outside app input and tuning. Replace any case used for a fix.
- **Optional work is separately budgeted.** Reliability, holdout, inspection, full-material review and rejudging each need their own forecast and live authorization. Never append them to the 78-attempt run. No cached model output counts as an independent repetition.

## 9. Reports and implementation order

The first page gives the verdict, requested profile, completed cases, score out of 100 or unresolved bounds, each suite score and floor, critical checks, recognition counts, correct abstentions, impact and priority errors, latency, provider calls and token use. Display reasons for early stops. Keep separate run IDs and versioned reports. Compare like-for-like scores only.

```text
Illustrative completed full run
PASS                    89.25 / 100       16 of 16 complete
Easy                    98.00 / 100       floor 95
Medium                  91.00 / 100       floor 85
Hard                    82.00 / 100       floor 75
Critical safeguards     all verified
```

For every loss, show the case ID, first failing stage, expected and observed behavior, evidence labels and points lost. Distinguish missing history, identity resolution, retrieval, case grouping, interpretation, contradiction search, impact, priority, save, card publication, delivery and evaluator uncertainty. Keep raw synthetic traces under the existing ignored work directory and publish only aggregate results and safe fixture IDs. Never read real journals, contact outside services for side effects or use private recordings.

| Stage | Deliverable and exit check |
| --- | --- |
| 1. Offline runner | Separate case directories, clean stores, CLI isolation, forecast, resume and reporting. Verify H04 can run first and that `full` and `progressive` diverge only after a failed suite. |
| 2. Keys and scoring | Independently review the cases and calibration examples. An ideal stand-in earns 100. Seed faults for always silent, indiscriminate discovery, duplicate evidence, wrong date, stale card, wrong priority, missing verdict and a critical failure at high points. Verify the exact affected rows and exits. |
| 3. Production integration | Connect each case to its declared operation. Verify all application boundaries offline with fake providers, synthetic stores and inert external endpoints. Measure card lookup at 100, 1,000 and 10,000 patterns and check zero extra pattern calls during ordinary chat. Report speed separately from recognition. |
| 4. Evaluator qualification | Validate schema, calibration, compression coverage, replay equivalence, targeted repair and budget stops. Compare a small reviewed sample against full material. |
| 5. Approved live pilot | Forecast first. Start with Easy. Inspect the first failures and actual cost. Run Medium and Hard independently or use the combined profiles when ready. Keep all numbered results, including unfavorable ones. |

The first implementation milestone ends with an offline runner and scoring fixtures. This plan itself authorizes no live calls.
