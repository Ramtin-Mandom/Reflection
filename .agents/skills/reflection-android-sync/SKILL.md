---
name: reflection-android-sync
description: Plan, implement or verify a Reflection Android milestone against the desktop baseline and phone API. Use for explicit parity, compatibility or sync work. Ordinary desktop edits only need the affected parity row.
---

# Synchronize a milestone

1. Determine whether this is an audit, port or release check. Use [parity](../../../docs/feature_parity.md) and [the sync guide](../../../docs/mobile_app_synchornization.md). Keep experimental and PC-only work out. If scope is unclear, inventory differences first and report open decisions.
2. Find the recorded last verified pair and target. Compare the relevant Git changes plus working edits. With no verified pair, compare the actual desktop actions, HTTP handlers and phone screens directly. Never treat HEAD, the latest tag or matching version strings as proof.
3. For each approved difference, trace the old Android request through the PC and the new response back through the client. Check omitted fields, defaults, unknown values, destructive effects and error handling. Document a blocker before introducing incompatible behavior.
4. For requested implementation, follow [Android instructions](../../../android-app/AGENTS.md). Reuse controller intents and adapt the interaction to touch. Keep file operations and credentials on PC. Test only changed boundaries and affected client code per [development](../../../docs/development.md).
5. Report each feature ID with implemented, verified, deferred or blocked status. Record actual version pairs and untested directions. A server-only test cannot establish device behavior. Leave release tags, external builds and publishing to explicit requests.
