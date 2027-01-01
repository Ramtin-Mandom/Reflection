# Animation in Reflection

**Desktop design proposal.** Start with the current [Tk/ttk workspace](UI%20design.md). The timings, companion and new controls below are proposed for prototyping. The [frontend method](frontend_method.md) covers visual review and measurement.

Imagine reading an earlier message while a reply arrives. A tiny moving mark beside **Preparing reply…** settles into a still dot. **Jump to latest** appears. Your paragraph stays exactly where it was. If you were already at the bottom, the new reply would appear in full with a brief accent beside the speaker's name.

That is the main job of motion here. Show **where something changed, what finished and what you can do next**. A companion can give those moments personality. Every interaction must also work with the character hidden and motion turned off.

## A shared visual language

Borrow the notebook margin from the conversation screen. Use a small ink dot for work in progress, an open circle for a choice and a check for a confirmed change. Pair each with ordinary text. Reuse the same shapes in the companion's notebook, the composer and Session summary.

| Moment | Starting value | Treatment |
| --- | --- | --- |
| Press or keyboard activation | Immediate | Show the native pressed state. Preserve the focus ring. |
| Selection or changed field | 120 ms | Ease the accent into its new color. Leave text at full contrast. |
| Navigation | 180 ms in, 120 ms out | Ease out on arrival and ease in on departure. Keep the destination usable throughout. |
| Confirmed result | 220 ms | Draw a check once in the space occupied by the activity mark. Leave the result visible. |
| Work with an unknown duration | After 250 ms, one cycle every 1.4 s | Move a dot slowly along a short line and back. Stop on a decision or outcome. |
| Companion gesture | 350–600 ms | One glance, nod or wave, then settle. Skip the gesture when another action begins. |

Use one moving focal point per action. If the companion is visibly working, keep the adjacent status icon still. Reserve icon space at the current text scale. Never make someone chase a moving button or wait for an entrance to finish.

## Moving through the app

| Interaction | What the user sees | How to build it on desktop |
| --- | --- | --- |
| Open Sessions or Progress as a drawer | A short accent line extends inward from the corresponding edge. Escape closes the drawer immediately. | Place the panel at its final width once. Animate a line on a narrow Canvas at the inner edge. Keep the existing opener and focus restoration. |
| Dock a panel or cross a width breakpoint | The layout settles directly into its new arrangement. | Cancel the edge cue and use the existing resize handling. Avoid stepping the transcript through intermediate widths and rewrapping every line. |
| Open Settings, Goals or Session summary | The destination heading gets a short underline. Back returns to the previous reading position. | Change the page immediately. Animate only a decoration under its title. Skip on refresh, theme change or repeated selection. |
| Switch chats | Selection moves to the chosen row. Its saved draft and scroll position return. | Change the selected row's styling once. Never animate old chat content over the new session. |
| Receive a reply | Show the complete text at once. Accent the speaker label if following the conversation, otherwise cue **Jump to latest**. | Use the existing follow decision before inserting content. Animate a text tag or adjacent marker. Do not retype the reply or render the transcript on each frame. |
| Accept, edit or dismiss a card | The changed card settles into its resulting state. Nearby text stays under the reader's eye. | Capture a nearby surviving turn and its pixel offset. Apply the result once, restore the anchor and move focus if its control disappeared. On failure keep the card actionable. |
| Confirm a goal milestone | The count changes immediately and a check appears on that milestone. | Draw the check only after confirmation succeeds. A suggestion, opening the page or restoring history never triggers a celebration. |
| Undo a saved change | Affected rows return to their previous state with a brief margin accent. | Wait for successful Undo, cancel any pending check animation and display the actual restored values. Keep errors visible if Undo fails. |

### Optional cues for feature workspaces

For [Pattern Detective](blueprint/pattern_detective_plan.md), draw a short connector from a selected finding to its evidence and exceptions. Show all labels immediately and provide the same information as a list. Animate only deliberate exploration so the drawing order never implies causality or confidence.

For [Life Experiments](blueprint/life_experiment_plan.md), highlight a newly reported observation on a stationary timeline and leave gaps for missing attempts. In **Second Take**, a small branch marker can show where the user rewound. Keep the rehearsal label visible throughout. In **For You**, update only the affected question when it is postponed or resolved, and preserve the conversation's reading position when a check-in appears or closes. These are interaction targets. [Frontend verification](frontend_method.md#verify-proportionately)

## How a process ends

Show the action and its available controls immediately. Delay only the looping decoration. When a result arrives, cancel both the delay and any running loop, render the result and enable the next action in the same UI turn. A fast operation can skip the loop entirely. Never hold a result to finish a cycle.

| Outcome | Visible response | What stays available |
| --- | --- | --- |
| Waiting for permission | Still open circle beside the exact choice. Stop all working gestures. | Review, edit, decline or go back as the flow allows |
| Working | Short status such as **Preparing reply…** and a quiet activity mark | Stop where supported, reading and other safe actions |
| Measurable progress | Update the count immediately. Let the fill catch up over 120 ms. | Real completed and total units, or an indeterminate mark if the total is unknown |
| Ready to inspect | Underline the result heading once. Use **Ready to review** or a specific next action. | The result and any required choice |
| Saved or delivered | Replace the activity mark with a check once confirmation arrives. | A description of the change and Undo where supported |
| Empty result | A still message such as **No speech was recognised. Your draft is unchanged.** | Original input and a way to try again |
| Partial result | Stop the loop. List what worked, what failed and whether anything was saved. | Review retained work and choose the next step |
| Stop requested | End decorative movement immediately. Show **Stopping…** while cancellation is pending. | A stable view until the controller confirms the outcome |
| Stopped or failed | Show **Stopped** or a specific failure beside the affected item. Skip shaking, flashing and sad expressions. | Draft, useful results and supported recovery actions |
| Delivery unknown | Keep a persistent uncertainty message. For Dot, direct the user to check Slack. | Existing manual recovery, with no automatic resend or success check |

A background job finishing in another session updates its own status. Leave the current page, focus, scroll and companion alone. Opening that session later shows the final state without replaying its arrival.

### Worked example — End session

1. **Open review.** Settle the current reply and any unsent draft first. In a formal session, **End session** opens review. Show a still choice marker. Nothing has been sent. Yapping skips this summary flow.
2. **Approve work.** Only after approval and actual work starting, show the current operation beside **Stop**. Keep **Return to chat** accessible. Pause motion for any further review. Never estimate completion from elapsed time.
3. **Handle incomplete work.** If only some jobs succeed, show retained results and the missing pieces. Offer the existing recovery choices. The last worker finishing alone cannot earn a check.
4. **Distinguish ready from saved.** On `review_ready` with `committed=False`, show the session-only preview with **Save to this device** and **Don't save**. Explain which records will persist. Draw the check only on `committed=True` or a confirmed explicit save. Keep skipped items visible in the result.
5. **Leave a way back.** Show **Undo what was added** wherever available. Selecting it during the check should work immediately. A stopped, declined or failed save gets no completion flourish.

## The companion

Prototype an original floating cloud with two ink eyes, a soft asymmetrical outline and a tiny fold of paper for a notebook. In profile it leans toward the conversation. At rest the notebook tucks away. Keep the silhouette readable at 32 logical pixels before adding details for the larger view.

**Suggested first design.** Offer a small, optional companion in the conversation header. Use a fixed slot so it never covers messages, Help or the composer. When space gets tight, hide the art before shrinking controls. Keep the character quiet during long reading and writing sessions.

| Trigger | Performance | Exit |
| --- | --- | --- |
| User opens the companion | Lift slightly, unfold the notebook and give a small wave | Rest after one greeting |
| Idle or typing | Occasional blink, then a single glance toward the composer when typing starts | Rest without following every keystroke |
| Microphone actively recording | Lean forward. Keep the recording label, timer and Stop visible. | Return upright as soon as capture stops, even while transcription continues |
| Preparing a reply | Look up briefly. Open the notebook only for an explicitly known lookup. | Settle at review, reply, failure or cancellation |
| User opens a pattern investigation | Raise a small magnifier over the selected evidence | Put it away on leaving the investigation |
| Speech playing in a future voice mode | Move the mouth with audible playback and close it in pauses | Close immediately on mute, interruption, error or playback end |
| User confirms a milestone | Give one modest nod if celebrations are enabled | Return to rest, with no replay on refresh |
| Help, consent, failure or uncertainty | Hold a neutral, still pose and give the text priority | Resume from the current state when the interruption clears |

Do not infer feelings from private text to choose expressions. Avoid guilt, streak pressure, disappointment after absence or celebrating sensitive disclosures. Let users hide the character, mute speech and disable gestures independently. No extra model call is needed for any animation.

### Companion Mode and speech

An optional future view could enlarge the character above the same conversation, with captions, a visible microphone state, **Stop speaking**, **Mute** and **Back to chat**. Keep the draft and reading position when switching. Start with text and existing dictation. Opening the view never starts recording, sends text or reads a reply aloud.

For an opt-in speech prototype, drive three mouth poses from playback timestamps or a smoothed local output level. Use a still face when timing is unavailable. Stop playback and clear queued mouth poses together on interruption or session change. Never open the microphone to measure speaker output. Keep speech local by default and obtain explicit consent before any remote processing.

A later floating desktop version could show just the character and an **Open Reflection** action. Keep it opt-in, easy to dismiss and free of session details, unsolicited speech and background listening.

## Implementation in Tk/ttk

Keep the first prototype inside the existing UI. Use a small proposed `app/ui/motion.py` for timing and a separate `app/ui/companion.py` for drawing poses. Neither needs database access. The existing controller remains responsible for work, consent, cancellation and persistence.

| Existing entry point | Proposed integration |
| --- | --- |
| [AppWindow](../app/ui/app_window.py) — `show_drawer`, `close_drawer`, `show_page`, `close` | Start a cue on deliberate navigation. Dispose of it on reversal, layout change or close. |
| [ConversationPage](../app/ui/conversation.py) — `refresh_status`, `on_dictation_done` | Derive the visible state from the current operation. Keep the existing dictation ID check and insertion point. Repeated refreshes of the same state do nothing to the animation. |
| [Jobs](../app/jobs.py) and [AppWindow](../app/ui/app_window.py) — `_drain`, `on_event`, `_on_side_event` | Keep worker delivery and existing handlers intact. After accepting the result on the UI thread, pass only the relevant state and identifiers to the visible component. |
| [ReviewPage](../app/ui/review.py) and [session flow](../app/session_flow.py) | Use the actual review stage, revision and commit outcome. Handle partial results, second review and user decisions separately. |

### One animation from start to finish

For a reply, let the status component own one delayed start and one active cue. Identify the request by session, turn and a local attempt number so a retry of the same turn is distinct. During preparation before a turn exists, use a local generation and invalidate it at handoff. Keep these identifiers in memory.

```text
Reply starts       Show the status and Stop immediately. Schedule the dot for +250 ms.
Delay expires      Start only if this attempt is still pending and visible.
Reply arrives      Accept the current result. Cancel the delay and dot. Render the reply.
                   Cue the speaker label or Jump to latest once, then settle.
Stop or failure    Cancel all cues for this attempt. Render the controller's actual outcome.
Switch session     Detach the old view. Rebuild the new view from current state.
Late callback      Ignore it when the owner, attempt or generation no longer matches.
```

- **Clock.** Schedule short frames with Tk `after` on the UI thread. For a one-shot effect, clamp elapsed monotonic time divided by duration to 0–1. Use `1 - (1 - t)³` for arrival and `t³` for departure. Start around 16 ms between callbacks for short transitions. Skip missed frames. When idle, schedule only the next blink and leave the UI thread free.
- **Ownership.** Keep each timer ID with its widget and invalidate its generation on replacement. Use `after_cancel` for pending callbacks, including delayed starts. Stop scheduling when hidden or destroyed. On resume, draw current state once. Cancel view timers before root destruction. Cancelling a visual timer never cancels a worker.
- **Drawing.** Reuse Canvas items for the dot, check, eyes and mouth. Update coordinates or colors in place using the current [theme](../app/ui/theme.py). Keep controls as native widgets. Avoid whole-window opacity changes, nested event loops and per-frame transcript rebuilds.
- **Competing events.** Help and review take priority over gestures. Recording or playback controls take priority over a background task. Drop an interrupted flourish instead of queuing it. The renderer receives pose names and timing only, with no prompts, chat text or recordings.
- **Alternative renderer.** If hand-drawn poses prove too limited, compare the same gesture in a Rive prototype. A future React/Tauri experiment could use Motion for page transitions and Rive for the character. Compare responsiveness, keyboard access, packaging and idle cost before considering a frontend change.

## Reduced motion and verification

Offer **System**, **Reduced** and **Full** motion settings. Follow the system preference when available and default to Reduced if it cannot be read. Reduced uses immediate final positions, static icons and text. Disable loops, blinking, gestures and mouth movement. Keep captions, status, focus indicators and every action. Changing the setting mid-animation should settle the view immediately.

Build in small steps. Start with **one reply and its completion**, then a drawer transition and the End session states. Prototype the small companion next. Consider speech and the floating view separately after the core interactions work well.

| Synthetic check | Passing observation |
| --- | --- |
| Reply at 80 ms, then another at 3 s | Fast result never flashes a spinner. Slow result shows one loop and stops on arrival. |
| Stop, retry the same turn, then deliver the old callback | Only the current attempt can change the cue. Stop remains responsive. |
| Read halfway up a long chat while a reply arrives | Same paragraph, selection, draft and focus remain. Jump to latest works immediately. |
| Open and close a drawer rapidly, resize across 800 and 1120 px, then close the window | Correct panel and focus survive. No orphan callback touches a destroyed widget. |
| Compare a partial review, a session-only preview and a committed summary | Only the committed result shows a saved check. Undo works during the cue. |
| Turn on Reduced while work runs, then hide the companion | All movement stops. The task, status and recovery controls still work. |

For implementation review, compare a short synthetic recording with motion enabled and reduced at the same window size and scale. Check for scroll jumps, late input and flicker. Measure callback delays and idle activity if motion appears costly. Keep private conversations and recordings out of diagnostics.
