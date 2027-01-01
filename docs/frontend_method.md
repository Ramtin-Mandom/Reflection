# Frontend method

A useful screen makes the next action obvious and lets the user keep their place when something changes. Use this guide for **how** to work. [UI design](UI%20design.md) owns Reflection's appearance and interaction targets. [Feature parity](feature_parity.md) tracks what needs to reach Android.

## Start with one interaction

Write the user goal, starting state, event, visible result and what must stay unchanged. Example for a chat card viewed halfway up a long conversation.

> Dismiss one suggestion. The card disappears. The same nearby message remains under the reader's eye. Focus moves to a sensible surviving control. The draft, selection, session list and unrelated messages stay intact. If the request fails, the card remains actionable.

For a For You action, check the targeted row and its neighbors after **Later** or **Dismiss**. For a visit to a workflow page, also check the return to the originating conversation with a draft and selection already present. A startup card and a card displayed after a reply change layout at different points, so use the interaction that changed. [Desktop design](UI_design_2_plan.md#for-you-and-proactive-assistance)

Use that description to evaluate the finished interaction. A working database write alone cannot tell you whether the screen jumped.

## Design with AI

Use the pass that fits the task. A tiny fix seldom needs exploration, a new prototype or a redesign.

| Pass | Request from the agent | Useful evidence |
| --- | --- | --- |
| Shape | Identify the primary action, what the user needs to decide and what belongs in a secondary view. Compare alternatives only for an unsettled choice. | A short flow, wireframe or clickable experiment with realistic synthetic data |
| Design | Use an approved screen or reference and say which qualities matter. List existing components, spacing, type and states before proposing new ones. | A narrow and wide example for a new layout |
| Implement | Reuse components and controller intents. Scope writes and visual changes to the affected records. | The action works through its real entry point |
| Review | Inspect the rendered screen against the intended hierarchy, alignment, readability, interaction and state preservation. Rank findings by impact. | A specific defect, trigger and evidence. Call out code-only review |
| Copy | Make the action, consequence, failure and recovery clear. Use the product's existing language. | One recognizable label per action, especially for consent, destructive operations and Undo |
| Harden | Exercise the most important failure or stress case. Fix the cause and repeat the relevant comparison. | One focused regression or measurement, including limitations |

Choose references deliberately. Linear can inform dense lists, Notion navigation, Stripe comparisons, Raycast keyboard behavior or GitHub progress feedback. Use only the attribute that helps the current task. Real project components and approved visual examples take priority. Never feed private screens, prompts or database records into a design tool. Use synthetic fixtures.

### Give the agent a small brief

```text
Improve [one screen and action] for [user and purpose].
Use [existing component or visual reference] for [specific quality].
Keep [draft, selection, reading position, focus] stable during [event].
Cover [normal state] and [one high-risk condition].
Use existing tokens and native interaction patterns. Avoid unrelated changes.
Inspect [affected viewport or device] with synthetic data where permitted.
Report observable results, measurements if relevant and anything unverified.
```

When a defect repeats, keep one representative example. Run the same example with the same contents and dimensions after changing the design rule. Automate mechanical failures such as a broken breakpoint. Use human judgment for hierarchy, density, wording and character. Keep the rule only if it helps without harming another common flow.

## Shared design vocabulary

- **Structure.** One clear purpose per screen. Keep navigation steady, group related controls and progressively expose rare actions. Avoid a separate card for every line. Give a primary action enough contrast without competing accents.
- **Tokens and components.** Use semantic surface, text, muted, focus and accent roles. Maintain a consistent type hierarchy, spacing rhythm, icon sizes and control heights. Start with [desktop palette](../app/ui/palette.py), [theme](../app/ui/theme.py), [widgets](../app/ui/widgets.py), [artwork](../logos/README.md), [phone theme](../android-app/src/constants/theme.ts) and [phone components](../android-app/src/components/).
- **Accessibility.** Clear labels, visible keyboard focus, predictable tab order, touch targets, text scaling, contrast and non-color status cues. Keep essential actions reachable with a keyboard or assistive technology. Respect reduced motion preferences where available.
- **Motion.** Explain movement or state change. Use consistent durations and easing for similar actions. Interrupt or reverse gracefully. Avoid animating every refresh, moving the target under a pointer or delaying input for cosmetic effects.
- **Real content.** Consider an empty screen, long labels, wrapped messages, large lists, a slow response, a repeated click, an interrupted write and a reconnect. Test the relevant hazard, not the entire list on every edit.

| State | Expected behavior |
| --- | --- |
| Idle, hover, focus, pressed | Primary action and focus are visible. Press feedback is immediate. No layout shift. |
| Pending or slow | Keep existing content and reserve space for one status. Prevent duplicate submission. Offer cancellation for long work. |
| Success | Update the affected item. Follow the newest item only when already following it or after an explicit user action. |
| Failure, offline or cancelled | Preserve recoverable input. Explain the next safe action. Unknown delivery must not be retried automatically. |
| Empty or unavailable | Explain the state and offer the useful next step. Distinguish an empty result from a failed load. |

## Diagnose motion

At 60 Hz the interval between frames is about 16.7 ms, at 90 Hz 11.1 ms, at 120 Hz 8.3 ms and at 144 Hz 6.9 ms. Input handling, layout, painting and compositing share time. These intervals help interpret a trace. They are not a guarantee that an individual callback will produce a visible frame.

| Symptom | Inspect first | Preferred direction |
| --- | --- | --- |
| Whole page flashes | Widget destruction, tree replacement, clearing cached data while fetching | Update changed IDs in place. Keep the previous usable view while loading. |
| Reading position jumps | Scroll forced to the active row or bottom, unstable keys, restoring a percentage after content height changes | Preserve an item ID and pixel offset when possible. Use an explicit jump action for new content. |
| Jerky resize | Repeated geometry events, relayout loops, breakpoint changes, frozen content | Ignore unchanged sizes, coalesce pending events and apply current dimensions. Keep expensive secondary work separate. |
| Glitch while moving | Separate title-bar movement from edge resize, uncovering the window and changing display scale | Reproduce each relevant action. Measure repaint and event delay before blaming the cache. |
| Long scroll stalls | Every row created at once, expensive wrapping, nested painting or transparent image tiling | Reduce widget count and redraw. Consider windowed or virtualized lists for large measured workloads. |
| Freeze after background work | Queue backlog, main-thread I/O or rebuilding too much on completion | Time worker execution separately from result handling and paint. Deliver small changes to the UI thread. |
| Stale data or growing memory | Unbounded retained objects or out-of-order results | Check generation or session identity. Specify ownership, bounds, freshness, invalidation after edit/delete and cleanup on close. |

**Concurrency.** Keep Tk mutations on the UI thread. For blocking I/O use the existing bounded worker and cancellation path. Consider processes only for measured CPU-heavy work after accounting for startup and transfer costs. Additional workers cannot fix expensive widget painting. Keep private data inside the intended storage boundary.

### Reflection observations

These are investigation leads from source review, not a requirement to refactor them together.

- [ConversationPage](../app/ui/conversation.py) patches message, delivery and card ranges in one Tk Text surface. [SessionsPanel](../app/ui/panels.py) updates rows by session ID and preserves its scroll anchor. [Goals](../app/ui/planning_pages.py) still rebuilds the page body when refreshed.
- [AppWindow](../app/ui/app_window.py) ignores position-only Configure events. On Windows it reads native width-resize messages for Compact changes and commits the layout on release.
- [Android Talk](../android-app/src/screens/talk.tsx) renders turns in a ScrollView and requests an animated scroll to the end on content size changes. Check whether the reader is following the conversation. For long chats, compare a virtualized list with stable keys and test keyboard, card heights and history position.
- [Earlier Job Tracker measurements](research/EM_improvement.md) implicated image tiling and nested full-size frames. Reported job selection fell from 1.5–2.7 s to about 25 ms. Those figures belong to another app. Reflection already uses some of the mitigations.

### Earlier isolated comparison

On Windows with Tk 8.6.15, a transparent mapped 768 × 540 text widget displayed synthetic local turns. A full transcript rebuild and a prototype single-reply append both followed the end. Values are median milliseconds across 13 measured iterations per case after four warmups, including idle layout processing.

| Existing turns | Full rebuild | Append one reply |
| ---: | ---: | ---: |
| 20 | 5.01 | 4.76 |
| 100 | 5.83 | 4.78 |
| 300 | 8.55 | 4.82 |
| 600 | 13.52 | 4.73 |

The gap grows with history length. This comparison excludes real cards, storage, surrounding panels and actual on-screen frame delivery. It is an earlier experiment, not a shipped improvement or a portable performance threshold.

## Verify proportionately

1. Use the affected state and realistic synthetic content. For desktop docking changes inspect widths around 800 or 1120 logical pixels. For a chat update compare a reader at the bottom with one reading history. For a phone port check keyboard visibility and touch recovery.
2. Choose evidence that can answer the question. Screenshots show spacing and clipping. Recordings show jumps. Timings and traces locate work. Compare like with like, including scaling and data size. Inspect slow outliers as well as typical timings. Never infer smoothness from a unit test.
3. Repeat only the affected check after the fix. Record what was actually seen. Observe the [test limits](development.md#choose-a-check). Desktop-first work updates the [ledger](feature_parity.md) only when a shared outcome changes. Android validation belongs to the [sync](mobile_app_synchornization.md).

Keep the current toolkit unless interaction requirements justify a measured alternative. For a future comparison, prototype the same long chat, resize, scrolling and keyboard behavior in Tk, Qt Quick with PySide6 or a web shell such as Tauri. Consider accessibility, startup, packaging and maintenance alongside frame times. React Native remains the phone client.

## Research and examples

- [Stripe Protodash](https://owenwillia.ms/work/protodash/) shows prototyping with production components and direct feedback. [Thinkmill](https://www.thinkmill.com.au/blog/what-ai-use-looks-like-in-five-enterprise-design-teams) compares Stripe, Shopify, Ramp, Atlassian and Intercom.
- [Vercel on product-design skills](https://vercel.com/blog/teaching-agents-product-design-at-vercel) and [evaluating design instructions](https://vercel.com/blog/how-our-agents-build-on-brand-pages-with-design-md) explain how to preserve decisions and evaluate changes.
- [OpenAI frontend guidance](https://developers.openai.com/blog/designing-delightful-frontends-with-gpt-5-4), [Anthropic's frontend examples](https://platform.claude.com/cookbook/coding-prompting-for-frontend-aesthetics) and [Storybook AI](https://storybook.js.org/docs/ai/) illustrate references, prompts and component states.
- [OpenAI's agent workflow](https://openai.com/index/harness-engineering/) and [Ramp's background agent](https://builders.ramp.com/post/why-we-built-our-background-agent) show how to give agents observable results.
- [Tk event loop](https://tkdocs.com/tutorial/eventloop.html), [Python threading model](https://docs.python.org/3.12/library/tkinter.html#threading-model) and [Windows move and resize events](https://learn.microsoft.com/en-us/windows/win32/winmsg/wm-entersizemove) describe desktop constraints.
- [Rendering costs](https://web.dev/articles/rendering-performance), [React render and commit](https://react.dev/learn/render-and-commit), [React Native performance](https://reactnative.dev/docs/performance), [ScrollView](https://reactnative.dev/docs/scrollview) and [Android slow rendering](https://developer.android.com/topic/performance/issues/render) cover frame timing and update scope.
