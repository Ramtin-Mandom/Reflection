---
name: implement
description: Implement a feature, fix or refactor from an existing Markdown implementation plan in Reflection, including plans by Astra. Use when asked to execute or resume a plan or a named phase. Exclude plan drafting, review-only requests and unrelated edits.
---

# Implement a plan

Carry the requested scope through working code, focused verification and a concise handoff. Review the plan as part of the task and proceed without a routine approval pause.

## Find the scope

- Use the supplied file, attached plan or unambiguous plan already identified in the conversation. Accept paths with spaces and an optional phase or milestone. If no path is given, look for a unique implementation plan in the project root or docs (including `implementation plan.md`, `implementation_plan.md` and `implementation-plan.md`). If missing or ambiguous, ask for the file or a choice. Never substitute the roadmap or a vision document.
- Read the plan and [root instructions](../../../AGENTS.md). Identify the outcomes, acceptance conditions, dependencies, exclusions and deferred items. Honor an explicit phase limit. Otherwise implement all in-scope steps, including integration through the real entry points. Respect the user's latest corrections.
- Check the working tree and inspect the relevant code and tests. Preserve unrelated edits. On resume, verify what already works and pick up the gaps. Keep a short internal checklist for multi-step work. Leave the source plan intact unless asked to edit it.

## Review and execute

- Treat the plan as design input. Check its assumptions against the current interfaces, storage, privacy rules and platform boundaries. Adapt stale paths and minor details locally. If a decision would materially change user-visible behavior, lose data or expand permissions, explain the conflict and ask only for the missing decision. Continue independent work.
- Implement in small, usable steps using established patterns. Reuse existing components and controller intents. Avoid unrelated cleanup or new dependencies without a concrete need. For schema changes consider existing installations as well as fresh databases. Keep real profiles, credentials and live integrations out of testing.
- Default to desktop first. Preserve supported phone requests, responses and side effects. For shared behavior update the affected [parity row](../../../docs/feature_parity.md). Defer Android presentation until explicitly requested or approved for synchronization. For an approved port use [Android sync](../reflection-android-sync/SKILL.md).
- For UI work use [UI review](../reflection-ui-review/SKILL.md) on the changed interaction. If a failure needs investigation use [targeted debugging](../reflection-debug/SKILL.md). Load only relevant guidance. Do not start workers, commit, push, publish or deploy solely because the plan mentions it.

## Verify and finish

- Map acceptance conditions to observable behavior. Choose the smallest relevant [checks](../../../docs/development.md#choose-a-check) after coherent changes. Exercise changed boundaries once using synthetic data or fakes. Add regression coverage for gaps. Reuse passing results until related inputs change. No routine full suites, builds or live calls. E2E requires an explicit user request.
- Review the final diff, including new files, against the requested scope. Resolve omissions and failures within scope. Update only affected documentation. Distinguish code inspection from actual runtime or visual checks.
- Summarize delivered outcomes, meaningful deviations, exact checks and results, Android impact and remaining blockers or unverified behavior. Never mark a deferred phase or untested release pair as verified.
