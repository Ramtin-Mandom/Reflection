---
name: reflection-debug
description: Locate a Reflection regression across the controller, model worker, storage, phone bridge or integration adapters and select a small reproducer. Use for diagnosis and targeted fixes, not general code review or routine documentation.
---

# Trace a failing action

- Start with one symptom in [debugging](../../../docs/debugging.md). Identify the last correct state, first incorrect state and relevant boundary. Distinguish saved from session-only, formal from yapping, PC from phone and local from remote only where those differences matter.
- Use synthetic inputs. Prefer an existing pytest node in [the check map](../../../docs/development.md) or a fake with the same failure. Avoid opening the real profile, contacting a live provider, posting to Slack or dumping prompts. Never replay a send with an unknown outcome for diagnosis.
- If a fix is requested, change the owner of the failing behavior. Add a regression case only when the observed fault is uncovered. Run the smallest relevant check once after the change. Widen only when evidence points across another boundary.
- Report the cause or remaining hypothesis, reproduction conditions, exact check and result. For phone-visible changes, preserve old clients and record a [parity](../../../docs/feature_parity.md) delta when behavior changes.
