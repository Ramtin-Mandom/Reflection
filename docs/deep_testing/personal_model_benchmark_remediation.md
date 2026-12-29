# Remediation of the personal model benchmark findings

28 December 2026. Covers the limits the [benchmark](README.md) found in the app itself, plus three related gaps: End session without a selection, the identity of the answering model, and usage data.

**How it was tested.** All results come from ideal stand-in agents that answer from the answer key, on temporary databases. No model was called, no desktop window of the app was started by hand and no phone was used. The numbers show what the app does with perfect answers. They are not a measure of Claude, Codex or any other model, and the personal model is not validated by them.

**Later the same day** the benchmark ran with real agents. See the [live results](README.md#live-results-so-far). The rest of this report describes the state before that run.

## 1. Original findings

| Fix | Case | Expected | What happened |
| --- | --- | --- | --- |
| 01 | A01, F01e | A note shared by two matching contexts is sent once | It was not sent at all |
| 02 | B06, B09 | “By noon I was irritable” is stored at noon | It was stored with the time of the message |
| 03 | F01c | A question about the past brings older notes | Treated as a first mention, older notes stayed out |
| 04 | A01 | The note about the event the user names is in the page | Newer or more general notes took its place |
| 05 | F01f | A clearly relevant older note is sent on a first mention | Held back until a later message |
| 06 | F07b, F10b | A goal described without its name is available | Reported as not sent |
| 07 | L01 | “That’s all for now.” brings no background | The notes of the last topic were carried along |
| 08 | – | Nothing selected means nothing used | End session used every context and its goals |
| 09, 10 | – | Models, tokens and costs as reported by the client | Dropped by the adapters |

## 2. Confirmed root causes

| Fix | Function | Cause |
| --- | --- | --- |
| 01 | `recall.select` | Every candidate of a context was marked as used before the budget decided whether it fits. The next context then skipped it. |
| 02 | `session_extract.parse_feelings` | A feeling the model called present always got `turn["time"]`, the time of the message. In addition `_FEELING_WORDS` lacked words such as “irritable”, so some messages were never offered to the sub-agent, and the table had no place for “around” or “this morning”. |
| 03 | `recall.about_past` | A list of cue phrases. “Did I ever…”, “How long have I…” and similar questions contain none of them. On the corpus it found 7 of the 54 messages the key marks as being about the past. |
| 04 | `recall` ranking | Word overlap, then recency. The date of the event the message names had no influence, and near-duplicates could fill the page. |
| 05 | `recall.select` | By design: a first mention gave only recent notes, however well an older one fits. |
| 06 | `harness.py` (benchmark) and `remote_request.relevant_goals` | **In F07b and F10b the app had sent the goal.** The benchmark read a list that leaves goals out on purpose. Behind that defect the app had real gaps: only names were matched, and completed goals could not be asked about. |
| 07 | `recall.is_follow_up` | “that” in a short message counted as a reference to the last topic. |
| 08 | `session_flow.start_draft` | `chosen or list_contexts(...)`: an empty selection fell back to all contexts. The same happened when all selected contexts had been deleted. |
| 09, 10 | `providers.ClaudeAdapter`, `CodexAdapter` | The JSON answer and the `turn.completed` event were read for the reply only. |

Correcting the reader for fix 06 also showed errors it had hidden. In the old version, goals were carried along after a mere reaction or goodbye in F04b, F10f, L08 and L10 (“That was hard.”). With the corrected reader the old app passes 79 cases, not 81.

## 3. Changed files and functions

| File | Change |
| --- | --- |
| `app/recall.py` | `select`, `_selection`, `_ranked`, `_exceptions`, `looks_back`, `is_closing`, `is_follow_up`, constants `EXCEPTIONS` and `EXCEPTION_TOKENS` |
| `app/remote_request.py` | `goal_match`, `relevant_goals`, `asks_about_goals`, `asks_about_finished_goals`, status of a goal that isn’t active |
| `app/remote_chat.py` | `_only_closes`, `_background_goals`, `recall_trace` for the tests |
| `app/stated_time.py` | New. Reads when a feeling was felt from the user’s words, without a model |
| `app/session_extract.py` | `_felt_at`, `parse_feelings`, more feeling words, a short addition to the instruction (`session-2`). The answer format is unchanged |
| `app/mental_repo.py`, `app/db.py` | `time_text`, schema 7, order and labels |
| `app/session_flow.py`, `app/ui/review.py` | No fallback to all contexts, `choose_sections` and its checkboxes |
| `app/session_commit.py`, `app/ui/mental_page.py` | Repeats at different stated times, the label of a time |
| `app/providers.py` | `CallMeta` on `RemoteResult` and `ProviderError` |
| `evaluations/personal_model/` | Goal reader, ranking diagnostics, usage in the report, policy version 2, stricter C04, schema 7 accepted |
| `tools/measure_personal_model.py` | New. Compares two versions on all cases |

## 4. Decisions

- **Fixed rules, no extra model call.** All detection is plain code. The number of calls went down.
- **Older notes on a first mention** are a deliberate exception: at most two notes and 160 tokens for the whole message, inside the unchanged total. They need two telling words or a name in common. Context selection, removed contexts and the Mental State permission apply as before.
- **What the user wrote decides a time,** not the model’s reading. A stated time is never replaced by the time of the message. “This morning” gets no clock time, “at 8” with two readings stays open, and both wait for the user or keep their wording. “Between 2 and 4 pm” is stored as 14:00 with the wording.
- **Schema 7 only adds a column** with an empty default, after the usual copy (`reflection.db.v6.bak`). Existing entries are unchanged. An older app version refuses the newer file, as with earlier upgrades.
- **A goodbye never overrides safety.** Danger cues in the message or the last three user messages keep the ordinary handling.
- **Sections for one ending only.** The choice on the review page isn’t saved as the session’s selection.
- **Usage isn’t stored by the app.** It is passed to the caller, and only the benchmark keeps it.

## 5. New regression tests

They use their own sentences and people, not those of the benchmark.

| Fix | Tests |
| --- | --- |
| 01, 03, 04, 05, 07 | `tests/test_recall.py`; through the controller in `tests/test_agents_integration.py` |
| 02 | `tests/test_stated_time.py`, `test_session_extract.py`, `test_mental_repo.py`, `test_db_migration.py`, `test_session_flow.py` |
| 06 | `tests/test_remote_request.py`, `test_agents_integration.py` |
| 08 | `tests/test_session_flow.py` (the exact text sent), `test_summary_page.py`, `test_phone_server_integration.py`, contract C04 |
| 09, 10 | `tests/test_providers.py` with synthetic client answers, `test_evaluation_runner.py` |

`LIMITS`, the list of cases allowed to fail, is gone from `tests/test_evaluation_harness.py`.

## 6. Before and after

90 live cases, 350 messages, stand-in agents.

| | Before | Before, goal reader corrected | After |
| --- | ---: | ---: | ---: |
| Cases passed | 81 | 79 | 90 |
| Checks right | 3,538 of 3,550 | 3,536 of 3,550 | 3,550 of 3,550 |
| Needed notes and goals at hand | 251 of 259 | 253 of 259 | 259 of 259 |
| Sent although the key allows none | 3 | 8 | 0 |
| Sent in total | 2,137 | 2,363 | 2,358 |
| Allowed, but not needed | 1,981 | 2,200 | 2,198 |
| Sent twice | 0 | 0 | 0 |
| Critical breaches | 0 | 0 | 0 |

No check that was right before is wrong now. The ten local contracts pass. **Under the old rule for first mentions the result is 88 of 90**: F01f and B01 would be marked for sending an older note early (see section 10).

## 7. Performance

| | Before | After |
| --- | ---: | ---: |
| Tagging and routing calls | 382 | 372 |
| All calls | 868 | 858 |
| Background per message, mean and largest | 179 and 931 tokens | 179 and 931 tokens |
| Share of the 1,800 token budget, mean | 9.9 % | 9.9 % |
| Time to select, median and 95 % | 0.07 and 0.21 ms | 0.09 and 0.42 ms |
| Questions about the past found, of 54 | 7 | 39 |
| Wrongly seen as about the past | 0 | 4 |
| Topic wrongly carried on | 7 | 0 |

The budgets are unchanged. The selection takes about twice as long and is still far below a millisecond.

## 8. Remaining limits

- **Rules tuned with the corpus in view.** The regression tests use other sentences, but the 90 cases are no longer an independent test of these rules. As a check, 54 new sentences were tried once: 41 were read as expected. The causes of most of the misses were then fixed, among them two that would have stored a wrong time (“half past 8”, “until 3 am last night”). New wordings will still be missed.
- 15 messages the key marks as being about the past are not recognised. Every note they need still arrives.
- The rules know English only. Meaning without shared words (“the thing with my knee”) isn’t found.
- Times: dates in other formats, “after lunch” and times given in an earlier message are not read. The entry then has no time, or waits for the user.
- Only feelings get a stated time. History entries keep a date.
- The review with the context checkboxes has an automated window test, but nobody has looked at it on screen.
- The phone can’t choose contexts for End session. That stays on the PC.

## 9. Provider metadata

| | Claude Code | Codex |
| --- | --- | --- |
| Model that answered | Reported and compared. Another model is refused, as before | Not reported, so unverified |
| Reasoning effort used | Not reported | Not reported |
| Input, cached and output tokens | Reported for the call | Reported. After a resume the figure can include earlier turns |
| Reasoning tokens | From newer clients, for a new conversation | Reported |
| Duration | Reported | Not reported |
| Cost | The client’s estimate from list prices, not a bill. After a resume it covers the whole conversation | Not reported |

Based on the official documentation ([Claude Code](https://code.claude.com/docs/en/headless), [cost tracking](https://code.claude.com/docs/en/agent-sdk/cost-tracking), [Codex](https://developers.openai.com/codex/noninteractive)) and the [Codex source](https://github.com/openai/codex/blob/main/codex-rs/exec/src/event_processor_with_jsonl_output.rs). Installed here: Claude Code 2.1.334 and codex-cli 0.177.4. No live answer of either was looked at. Retries and timeouts are listed per call by the benchmark.

## 10. Benchmark rules and expectations to review

The people, scripts and answer key are unchanged (the lock is checked at every run). Point 1 was reviewed and approved. The others still need a reviewer:

1. **Policy version 2.** `POLICY` in `checks.py` allowed no older note on a first mention. That contradicts the answer key of F01f, which needs two. It now allows two, if each shares a word with the message. Every other rule of the policy is the same. **Approved by the project owner on 28 December 2026.**
2. **The goal reader** (fix 06) was wrong and is corrected. This made the old app look worse, not better.
3. **Labels “about the past”.** Some of the 15 unrecognised messages read like ordinary statements. The four extra ones (“…let go of last time?”) do ask about something earlier. The labels were left as they are.
4. **C04** now fails if End session names any context or goal when none is selected. Before, it only noted it.

## 11. Ready for real agents?

The app side is ready: every case can be passed when the agents answer well, and a report will show what the clients say about models and usage. Before a live run you need a verified evaluator ID and the roles in `live.toml`, see [Set up a live run](README.md#set-up-a-live-run). Start with the smoke profile and compare one report with the raw client output, because the usage fields were only tested with synthetic answers. Tagging, extraction, replies and the judge remain untested with real models.
