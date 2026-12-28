---
name: reflection-ui-review
description: Review or refine Reflection screens for hierarchy, interaction quality, scroll jumps, flicker or slow resizing in Tk or React Native. Use for UI work, not model or storage changes.
---

# Review one interaction

- Identify the surface and action. Review requests produce findings. For implementation requests, change the smallest affected component. Desktop work stays on desktop unless a phone change was requested or approved for synchronization.
- Read the relevant section of [the method](../../../docs/frontend_method.md) and the matching state in [UI design](../../../docs/UI%20design.md). Reuse existing styles, labels and controls.
- Trace one event from input to visible result. On PC inspect the callback, worker completion, widget lifetime and geometry changes. On Android inspect store updates, list identity and auto-scroll triggers. Distinguish navigation from a same-screen refresh.
- Reproduce with a synthetic state if practical. Compare before and after at the affected width or scroll position. Use screenshots for static issues, timing or a recording for motion. Never capture real chats. Avoid live sends and unrequested E2E.
- Report the trigger, user-visible effect, evidence and remaining uncertainty. Label code-only observations. If shared behavior changed, update the matching [parity row](../../../docs/feature_parity.md).
