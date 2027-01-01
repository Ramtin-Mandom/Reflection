# Debug a reported failure

Use one synthetic reproduction in an isolated profile. Identify the last correct step before changing code. Start with the row that matches the symptom, then use the [focused checks](development.md#choose-a-check). Paths below are relative to the repo root.

## Trace by symptom

| Symptom | Start here | Distinguish first |
| --- | --- | --- |
| App opens empty or restore fails | `app/paths.py` → `app/db.py` → `app/backup.py` | Profile override, saved vs in-memory, newer schema vs broken references. Never downgrade a live database to test a theory. |
| Draft, feeling or mode lost | `app/ui/conversation.py` → `app/controller.py` → `app/sessions_repo.py` | Empty composer vs session row already created, preference vs per-turn snapshot. Check delayed draft save and session switch order. |
| Send appears stuck or Stop arrives late | `app/controller.py` → `app/jobs.py` → `app/ui/app_window.py` | Is the job still queued, waiting for inference, waiting for consent, or finished but awaiting UI dispatch? Compare worker completion with `_drain` and `on_event`. |
| Slow typing, flash or scroll jump | `app/ui/conversation.py`, `panels.py`, `planning_pages.py` | Time the callback and subsequent layout separately. Look for whole-list replacement, a focus reset or an unconditional scroll. See [frontend diagnosis](frontend_method.md#diagnose-motion). |
| Unwanted or missing request card | `app/router.py` → `app/routing_flow.py` → `app/proposals.py` → `app/planning.py` | Formal vs yapping, gate vs model vs fallback, label validation vs proposal application. Inspect synthetic route kinds only. |
| For You reminder is missing, stale or repeated | `app/proactive_flow.py` → `app/proactive_repo.py` → `app/ui/for_you.py` | Check saved or temporary scope, local due date, linked owner state and revision. For a check-in, check goal permission, accountability, quiet hours and the shared display limit. Reproduce with a fixed clock and synthetic records. |
| Practice or a Mirror Mode takeaway reaches the wrong place | `app/second_take_flow.py` → `app/second_take.py` → `app/ui/second_take_view.py` | Check the practice visit, branch revision, request lifetime and origin conversation. Exercise the path with a fake provider. |
| Remote prompt skipped, blocked or repeated | `app/remote_request.py` → `app/remote_chat.py` → `app/providers.py` | Compare source keys, destination, origin and conversation state. Prior consent may still apply. Unknown delivery is not proof of failure. Do not silently start a new conversation. |
| Summary or Undo differs from expectation | `app/controller.py` → `app/session_commit.py` | Check revision, committed sequence, session-only pending save, a later context edit, or a yapping close. A newer edit should survive undo. |
| Dot shows sent but no action | `app/dot_flow.py` → `app/slack_dot.py` | Slack acknowledgement and Dot processing are separate. See [known limitation](../README.md#send-to-dot). Never resend to diagnose an unknown delivery. |
| Voice result appears in wrong chat | `app/dictation_flow.py` → `app/dictation.py` | Session identity, cancellation and late transcription. Use fake audio. |
| Phone cannot connect | `app/phone_server.py`, `app/phone_auth.py`, `android-app/src/pc/client.ts` | PC listener stopped, incorrect address, expired login, throttle or network. Loopback on a phone refers to the phone. Never expose the port publicly for debugging. |
| Phone changes missing or duplicated | `app/phone_api.py` → `app/phone_server.py` → `android-app/src/state/reflection-store.tsx` | Check whether the write succeeded on the PC, whether the bridge signalled a change, then which session the phone requested. A stale context edit needs a fresh read and reconciliation. |
| Phone render or action fails after a PC update | [Contract map](mobile_app_synchornization.md#contract-map) | Compare the exact old request and new response with synthetic values. Check missing fields, nulls, enums, status codes and defaults before assuming a build issue. |

## Four small regression probes

Run one applicable command from the root. Replace the node when diagnosing a different branch.

```powershell
.venv\Scripts\python -m pytest -q tests/test_controller_integration.py::test_stop_marks_turn_and_late_result_is_ignored
.venv\Scripts\python -m pytest -q tests/test_remote_integration.py::test_turns_share_one_conversation_and_review_only_new_sources
.venv\Scripts\python -m pytest -q tests/test_session_commit.py::test_undo_keeps_a_context_edited_since
.venv\Scripts\python -m pytest -q tests/test_phone_server_integration.py::test_long_poll_returns_on_change
```

## Handoff

Record the build or commit, affected platform, synthetic setup, trigger, expected and observed state, timing or error class, smallest failing check and result after the fix. For phone issues include **both** builds. Prefer counts, operation names, state transitions and elapsed time. Keep actual content, tokens, personal paths, network addresses, screenshots of real sessions, databases and raw provider logs out of reports.
