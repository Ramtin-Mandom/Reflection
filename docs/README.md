# Reflection handbook

Start with the task at hand. Read the relevant section and follow its links only when needed. Paths in code examples assume the repository root unless stated otherwise.

| I want to… | Start here |
| --- | --- |
| Use Reflection or understand where data goes | [Desktop user guide](../README.md) · [Phone client](../android-app/README.md) |
| Set up, build or choose one test | [Development and checks](development.md) |
| Measure the personal model with real agents (opt-in) | [Deep testing](deep_testing/README.md) |
| Compare ways of finding contexts, offline | [Group B](deep_testing/group_b.md) |
| Measure the Context remake with real agents (opt-in) | [Deep testing of the Context remake](deep_testing/context_remake.md) |
| Measure Pattern Detective with real agents (opt-in) | [Deep testing of Pattern Detective](deep_testing/pattern_detective.md) |
| Measure Life Experiments with real agents (opt-in) | [Deep testing of Life Experiments](deep_testing/life_experiment.md) |
| Trace a bug from a symptom | [Debugging](debugging.md) |
| Locate the owner of an operation | [Architecture](architecture.md) |
| Check scope or rationale | [Roadmap](roadmap.md) · [Decision record](decision.md) |
| Plan changes to memory and retrieval | [Personal Model](blueprint/personal_model_implementation_plan.md) · [Context remake](blueprint/context_remake_plan.md) · [Pattern Detective](blueprint/pattern_detective_plan.md) · [Life Experiments](blueprint/life_experiment_plan.md) |
| Build temporary conversation practice and Mirror Mode | [Second Take](blueprint/second%20take%20plan.md) |
| Design a screen or examine a stutter | [UI specification](UI%20design.md) · [Frontend method](frontend_method.md) · [Artwork](../logos/README.md) |
| Plan transitions, completion feedback or companion gestures | [Animation](animation.md) |
| Record a change that affects Android | [Feature ledger](feature_parity.md) |
| Align Android with a desktop milestone | [Synchronization and contract map](mobile_app_synchornization.md) |
| Explore long-term proposals | [Product vision](future.md) · [Shared workflows](future_2.md) |

## Project-local skills

[Root rules](../AGENTS.md) apply to all work. [Android rules](../android-app/AGENTS.md) apply when editing that client. [Claude](../CLAUDE.md) imports the root rules. These are lightweight procedures stored with this project. Use only the relevant one.

| Skill | Example request |
| --- | --- |
| [$wrap](../.agents/skills/wrap/SKILL.md) | Codex — `$wrap`. Claude Code — `/wrap`. Creates logical local commits from eligible changes, drafts a PR and prints the branch push command. Add `dry run` to preview without staging or committing. |
| [$implement](../.agents/skills/implement/SKILL.md) | Codex — `$implement "docs/implementation plan.md" phase 2 only`. Claude Code — `/implement "docs/implementation plan.md" phase 2 only`. Substitute your plan path and omit the phase to execute the full approved scope. |
| [$reflection-debug](../.agents/skills/reflection-debug/SKILL.md) | “Find why a stopped reply reappears. Use a fake runner and a focused regression case.” |
| [$reflection-ui-review](../.agents/skills/reflection-ui-review/SKILL.md) | “Review the scroll jump when dismissing a card while reading history. Separate observations from hypotheses.” |
| [$reflection-android-sync](../.agents/skills/reflection-android-sync/SKILL.md) | “Compare the approved milestone with Android. Report missing IDs and compatibility risks before porting.” |

## Historical evidence

[Personal model measurements](research/personal_model_measurements.md), [provider and scheduler feasibility](research/feasibility.md), [Job Tracker performance notes](research/EM_improvement.md) and [local worker experiments](research/worker_performance.md) describe specific configurations. Consult them when a related decision needs evidence. Use the current guides for operating instructions.
