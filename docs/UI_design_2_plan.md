# Reflection · UI design plan 2

**Final desktop design target** · Windows · Python 3.12 · Tk/ttk

Reflection opens in **Standard**, ready for a conversation. The reader can pull the window inward to keep a narrow chat beside their work, open it back out to investigate a pattern, then fill the screen to compare evidence. The same draft, selected text and place in the conversation travel with them.

This document defines the next interface. It sets the layout, navigation, interaction and performance requirements for implementation. The [desktop guide](../README.md) and [roadmap](roadmap.md) describe current capabilities. **Planned** pages below have design specifications only. Build their first views with synthetic states and local events. Connect each workflow at its own implementation milestone.

| Design decision | Direction |
| --- | --- |
| Home | One readable conversation, one anchored editor and one primary action per task. |
| Window | Standard and Full-screen share a workspace. Compact has its own conversation layout and task sheets. |
| Navigation | Frequent actions stay near the work. A single **Explore** menu holds the larger workspaces. |
| Identity | Folded-paper mark, pale cyan margins, precise typography and Elder's ice-blue light. |
| Feedback | Update the item that changed. Keep the surrounding screen available. Show a result as soon as it is known. |
| Privacy | Keep local work usable offline. Show consequential choices where they occur. Speech, unsolicited invitations and additional sharing start off. |

[Visual system](#visual-system) · [Window modes](#window-modes) · [Resize contract](#resize-contract) · [Conversation](#conversation) · [Workspaces](#workspaces) · [Settings](#settings) · [Planned interfaces](#planned-interfaces) · [Motion and loading](#motion-and-loading) · [Elder](#elder) · [Performance](#performance) · [Delivery and acceptance](#delivery-and-acceptance)

## Visual system

Use a quiet notebook as the base. Straight edges, a precise ink line beside a new result and small changes in light give the interface its futuristic character. Reserve detailed metal and illumination for Elder. Keep the space around words flat, opaque and still. Omit decorative dashboards, glowing borders, glass effects, wallpaper, scores and streaks.

### Shared tokens

Use logical pixels throughout. Apply display scaling once and the user's text scale separately. Use the [palette](../app/ui/palette.py), [theme](../app/ui/theme.py), [widgets](../app/ui/widgets.py) and [artwork kit](../logos/README.md) across all modes.

| Role | Light · default | Dark | Application |
| --- | --- | --- | --- |
| Canvas | `#FCFEFE` | `#102426` | Transcript, editor and central page |
| Panel | `#EAF6F6` | `#193335` | Side regions, selected row and user's inset |
| Text | `#173638` | `#E5F5F4` | Content and controls |
| Muted | `#466467` | `#ABC5C4` | Secondary labels, dates and sources |
| Border | `#718D8F` | `#799597` | Field edges and separators |
| Accent | `#00676B` | `#84DFDB` | Primary fill, selected ink and confirmed changes |
| Focus | `#0058A3` | `#B3D6FF` | 2 px ring outside a 2 px canvas gap |

- Use Source Sans 3, then Segoe UI, then the native default. Body and editor 17 px with about 26 px line spacing, controls 15 px, metadata and speaker labels 14 px, titles 20 px semibold. Keep this scale in Compact. Let text wrap and content scroll at 200%.
- Align to 4 px. Space controls by 8 px, groups by 16 px and turns by 24 px. Use 1 px field borders and 6 px corners where native controls support them. Use canvas-colored text on accent fills. A checked row also has a text or accessible selected state. Honor system high contrast.
- Use the folded page for the app icon, paired light/dark glyphs at 24 px and targets at least 32 × 32 px, preferably 40 px in Compact. Keep one optional spot illustration for an empty or confirmed state. Remove artwork first when space is tight. See the [light](../logos/previews/contact-sheet-light.png) and [dark](../logos/previews/contact-sheet-dark.png) sheets.
- Use **verb + object** when the target could be unclear. Show secondary actions in a labeled menu or the row's **More** menu. Keep current values, recovery, privacy consequences and Undo visible when relevant. Put longer explanations and examples in Settings. A tooltip can name an icon, but every control also has an accessible name.
- Separate turns with space. Use a card only when something needs a decision or tracking. Show one filled action in the active region, quiet alternatives, and an expandable preview for details. Keep destructive actions away from the primary button.

## Window modes

### Standard

Open each launch in a restored, centered **1200 × 760** client area, clamped to the current monitor's usable work area with room for native chrome. This is the proposed moderate default. Respect display scaling and very small work areas. Never reopen into Compact or Full-screen because the previous run ended there.

```text
 Sessions · 224         Conversation · flexible                 Progress · 232
┌───────────────────┬─────────────────────────────────────────┬─────────────────────┐
│ + New session     │ [Elder] Monday evening       Options ▾  │ Progress       Hide │
│ Explore ▾         │ Saved on device            End session  │                     │
│                   ├─────────────────────────────────────────┤ In this session     │
│ ✓ Monday evening  │ You                                     │ Study               │
│   Sunday morning  │ I opened the practice sheet.            │                     │
│   Friday · Draft  │                                         │ Practice twice      │
│                   │ Reflection                              │ 2 of 4 milestones   │
│                   │ What made it easier to begin?           │                     │
│                   │                                         │ Tuesday             │
│                   │                                         │ Tried one question  │
│                   ├─────────────────────────────────────────┤                     │
│                   │ Context (1)             AI replies ▾    │ Goals               │
│                   │ Write a message…                        │ Record progress     │
│ Settings          │ Feeling · Tired ▾    Mic   Help   Send  │ Session summary     │
└───────────────────┴─────────────────────────────────────────┴─────────────────────┘
```

The drawings show representative states. The operating system owns the frame. Expose window commands through the header menu and keyboard. Left and right lists scroll independently. Anchor New session, Explore and Settings. Keep the conversation header and composer steady while the transcript absorbs height. Center the transcript and editor on one axis, up to 720 px wide with 24 px gutters, reducing to 16 px when narrow. The editor starts at two lines, grows to six or one-third of center height, then scrolls internally.

**Explore** opens one grouped list with native keyboard navigation. Current destinations appear immediately. Planned entries join their group only when available. The right panel keeps the current contexts, a goal and the latest dated progress or setback, followed by up to three relevant shortcuts. Opening a goal or entry goes straight to its detail. Omit empty slots. A first-use panel can offer **Choose a goal**. A failed read retains available rows, their last-read time and **Retry**.

| Explore group | Available desktop work | Planned destinations |
| --- | --- | --- |
| Reflect | Mental State, Contexts, Patterns | My Mind, People as a direct view, Prediction Journal |
| Plan | Goals, Progress, Achievements | For You, Life Experiments |
| Practice | Appears with its first available page | Second Take, including Mirror Mode |
| Review | Session summary | Growth and version history, Agent Inspector |

### Full-screen

F11 or **Full-screen** in Window fills the current display. Keep the same regions, order, labels, panel preferences, actions and keyboard map. Offer **Exit full-screen** in the same menu and a visible restore affordance when native chrome disappears. F11 again or Escape with no intervening overlay restores the prior Standard rectangle. Native maximize and Windows Snap remain ordinary OS operations.

Give extra height to reading and extra width to margins. Keep the text measure and sidebar roles stable. Let evidence tables and comparisons use the wider center. Scale icons, spacing and hit areas with DPI and accessibility settings. A larger monitor never reveals a new exclusive tool or adds a column.

| Available client width | Standard and Full-screen panel behavior |
| --- | --- |
| 1120 px and above | Dock Sessions and Progress unless individually hidden. |
| 800–1119 px | Dock Sessions when enabled. Open Progress from the header. |
| Below 800 px while still in this workspace | Open either panel from its edge. Move End session into Options. All pages remain reachable. |

Preserve the [existing docking rules](../app/ui/layout.py) inside this workspace. Show a reopen control for each hidden panel. Open at most one drawer, limited to viewport width minus 32 px. Escape closes it and restores focus. Choosing a destination closes it and focuses the page heading. Automatic docking preserves both user preferences.

### Compact

Design for a **408 × 720** vertical client area, with a 360 × 520 minimum where the display allows. Use a single reading surface, a fixed top strip and a writing shelf. No sidebars, second column, persistent overview or dashboard. This is the desktop conversation backed by the same session and controller. It needs its own layout and focus order.

```text
┌─────────────────────────────────────┐
│ Chats ▾     Monday evening     More │
│ Session only          AI replies ▾  │
├─────────────────────────────────────┤
│ You                                 │
│ I opened the practice sheet.        │
│                                     │
│ Reflection                          │
│ What made it easier to begin?       │
│                                     │
│                  Jump to latest ↓   │
├─────────────────────────────────────┤
│ Feeling · Tired ▾       Context (1) │
│ Write a message…                    │
│ Help           +      Mic     Send  │
└─────────────────────────────────────┘
```

- **Chats** opens a full-width sheet of recent discreet titles, the selected session and **New session**. Choose or resume in place. A new session shows mode and storage before typing. **More** contains session options, End or Close, quick preferences and **Open Standard**. Give the plus button the name **More writing actions**. It holds **Write without a reply**, **Check in** and **Record progress**.
- Keep the transcript dominant. Use 16 px gutters and the shared type scale. The editor grows from two to four lines within one-third of the viewport. Overflow scrolls. Collapse selected context tags into their count. Omit Feeling in Yapping. When height is scarce, move secondary choices into the sheet, keep Help, editor and Send or Stop accessible, and scroll the sheet body between its heading and action.
- Present one sheet at a time with a clear title, Back and a stable primary action. Keep the chat mounted behind it. A quick note needs one target and one text field. A quick check-in needs feelings, optional words and Save. An advanced field opens the matching full editor with entered values. Use the same validation, storage and consent rules in either layout.
- The status slot replaces secondary chrome while waiting. Always retain the active recording timer and Cancel, **Stop speaking** on playback, or **Stop** during a request. Keep the sender and storage scope available. Omit Elder's artwork by default here. Quick preferences always include mute, motion and text size.

| Stay in Compact | Offer a named route to Standard |
| --- | --- |
| Write, dictate, journal, change depth/style/approach, pick existing contexts, review both request sheets, send, stop, retry and inspect sent text | **Manage contexts**, configure agents, set up devices or integrations, manage files, export, restore or delete |
| Switch chats, inspect simple cards, confirm a single milestone, record a note, check in, see Help and support plan | Multi-record edits, full timelines, goal planning, People, Patterns, investigations and source comparison |
| Read a summary, continue a session, close Yapping, use a simple manual ending or Undo with its impact visible | Multi-job End review, context restructuring, Life Experiments, Second Take, Mirror Mode, For You review, enlarged Elder and advanced Settings |

For an advanced action show **Open [destination] in Standard** and **Stay here**. Open at the exact item or pending step. A direct action already labeled **Open in Standard** takes one click. Include **Back to Compact** when the visit came from there. Restore the draft and original conversation on return. Never accept a proposal, send a request or discard a form as a side effect of changing size.

## Resize contract

Use two thresholds on the **proposed client width in logical pixels**. These initial dimensions are design choices to validate on Windows. The 120 px band absorbs hand movement in either direction. Docking thresholds operate independently.

| Starting mode and user gesture | Decision at the end of the resize |
| --- | --- |
| Standard, pulling inward to **640 px or less** | Enter Compact and settle at 408 × 720, clamped to the work area. |
| Compact, pulling outward to **760 px or more** | Restore the last comfortable Standard bounds, or the launch size if none were saved. Honor a larger requested width when it fits. |
| Either mode at **641–759 px** | Keep the starting mode. Standard takes the requested width. Compact applies its portrait limits on release. |
| Height-only drag, window move or shake, minimize, restore, DPI change, Snap or programmatic resize | Keep the mode. Refit only what changed. |
| Full-screen | Ignore resize triggers. Exit to Standard before manual resizing. |

1. At the start of an actual width-changing edge or corner resize, record the starting mode, rectangle, monitor scale and fixed opposite edge. Remember the last Standard size at least 760 px wide before the inward drag. Permit the drag to travel through both thresholds. Replace the current fixed 560 px minimum with mode-aware limits. Apply portrait width limits only after evaluating the user's requested width.
2. During the gesture, use the latest proposed bounds. Once the threshold is crossed, show a quiet **Compact on release** or **Standard on release** cue at the fixed edge. Withdraw the cue immediately on reversal. Do no page swaps during the drag. Release beyond the boundary switches automatically, without another click. Cancel restores the original bounds.
3. Commit once, keep the opposite edge and top position where possible and clamp to the target monitor. Suppress geometry events generated by that commit until settled. A new user gesture is required for another automatic switch. Use native size/move intent where available. A held mouse button or raw Configure event alone cannot identify the gesture.
4. Swap the header and writing controls in one layout pass. Reuse the conversation surface and restore its semantic anchor after wrapping. Preserve selection, caret, draft, ongoing operations, consent state and focus by control role. Move focus to the equivalent menu entry if a control becomes hidden. A resize never restarts recording, speech or a worker.
5. If a specialized page is open, retain the visit and its draft in memory. Compact shows the originating conversation and **Resume [page] in Standard**. Pause active practice and stop its audio. Keep blocking decisions, active capture controls and Help in front. A pending advanced review gets **Resume review in Standard** and a safe way back. Preserve the decision until resolved. Widening restores the suspended visit unless the user chose another conversation.

For a resize that stays in Compact, settle the width within 360–480 px and retain the chosen height where possible. Provide **Compact** and **Standard** commands in Window for keyboard access, constrained monitors and users who prefer explicit switching. Offer **Automatic Compact on resize** in Settings, on by default. At launch or on an exceptionally small display, fit Standard using drawers and scrolling. If the display cannot reach 760 px, the explicit Standard command still works.

**Example.** From 1200, release at 700 and both panels become drawers. Release at 640 and Compact opens. Pull out to 710 and stay in Compact. Pull to 760 and return to 1200. Pull past a threshold and back into the band before release to cancel the proposed switch. Moving the window rapidly across the desktop produces zero mode changes.

## Conversation

### Start, resume and write

- Start with a blank Formal conversation. Show **Saved on device** by default, **Session only** as the alternative, reply mode, depth and approach. Offer **Formal** or **Yapping** before the first message. Keep earlier sessions' mode and settings. An untouched composer creates no row. A first nonblank draft creates one **Draft** row. Clearing it before submission removes the row. Submission converts the same row even if the reply fails.
- Use a local-time title such as “Monday evening”, adding a date or ordinal for collisions. Show an explicit rename in the row menu. Keep titles and previews free of inferred content. Sort by content edits. Opening a row preserves its position. Restore the selected session, draft, caret and reading position. Saved drafts survive restart. Session-only drafts live in RAM until closed. Explain loss and offer **Keep open** before discarding one.
- Use **You** on a pale fitted inset and **Reflection** directly on the canvas, both left aligned. Put time, sources, read-aloud and request inspection on the relevant turn. Keep text selectable. Preserve literal plain text. Offer sources separately where supported. Keep **Help** on the composer, in consent sheets and at review. A local danger cue opens bundled Help with the user's support plan before further processing. No automatic contact.
- Formal starts with no feeling selected. Focus **Feeling** and allow drafting first. Require an explicit Depressed, Tired, Lost, Sad or Ready selection before the first model request. Show icon, text and check. Return focus to the composer. Options contains **Light / Standard / Deep** and the current guided approach. Keep the ten [guided approaches](../README.md#current-scope), default **Talk it through**. Tired with Deep still gives a short reply. Apply edits to the next message.
- Yapping replaces approach with Debate, Learn or Explore (default), keeps depth and omits Feeling. Contexts are reference-only. Show web availability and sources. Only the main agent replies. Skip goals, sub-agent work, routing, proposals, follow-ups and summary commits. **Close session** ends the conversation under its storage choice. **Continue session** reopens it.

### Compose and review a request

1. Above the field, **Context (n)** shows selected contexts, linked goals, inclusion controls, automatic background and management links. Offer matching among selected, all selected, none or eligible automatic tree search. Expose **Look further back and in more contexts** for the topic. Respect exclusions across shared notes. Reveal the wider goal catalog in a relevant request preview.
2. **Writing only** is usable without a configured main agent. Keep **Write without a reply** directly available in the writing actions. Send while writing only offers a deliberate switch to AI replies. Switching alone sends nothing. **AI replies · [model]** opens mode, availability, inspection and the Settings link. Model and intensity live in Settings.
3. If selection needs the sub-agent, show **Finding what this message needs…** and Stop. Before sending new material show its destination, retention, purpose and exact input. Offer session or single-message permission, selected contexts, no background and Cancel. Disclose a completed helper send on the main review.
4. Review new main destinations and sources separately. Show exact sections, instructions, retention, editable text, Remove and **Send to [model]**. Only this named confirmation sends a preview. Preserve valid scoped approvals where allowed. A removed context stays out for the session. Show what a provider has already received. Keep **What was sent**, **What was sent last** and **What the sub-agent received** available. Declining retains the draft.
5. While pending, replace Send with Stop. Keep reading and next-draft entry live. Insert the complete reply once. Follow only when already at the end or after explicit navigation. Otherwise offer **Jump to latest**. Attach errors to the turn. Offer **Retry** with the applicable review or **Edit message** without overwriting the next draft. Unknown remote delivery gets deliberate Retry only. Legacy local unanswered turns get Edit only. Preserve provider continuity after a send. If continuation fails, offer writing only or a new session.

**Dictation.** The microphone starts only on explicit activation. Show **Recording m:ss**, Cancel and Stop dictation. Keep the recording local. On stop, mark the insertion point and show **Transcribing on this computer…** while editing continues. Insert text at the saved mark only for the same live draft and capture. Empty, cancelled, failed and stale results preserve edits. Dictation never submits text. Keep speech output and microphone capture mutually exclusive.

### Cards and results

Put each decision directly below its turn. Label explicit changes **Your request**, inferred ones **Suggestion**. Show the current value alongside significant changes. New goals offer Accept, Adjust and Dismiss. Milestones use Confirm or Not yet. Notes use Save note, Edit and Dismiss. Keep specific verbs for Pause, Complete and Delete. Require the existing extra desktop confirmation for deletion. A stale change shows why it cannot apply and a way to inspect the current record. Notices use OK. A session-only change to persistent contexts or goals always requires an explicit save showing its scope.

**Message for Dot** appears only for a specific request. Present the exact editable text, verified recipient and relevant local date and zone. Recheck stale relative dates. Keep **Send to Dot** on the desktop card. An ordinary “yes” cannot send it. Exclude unrelated background. Setup opens Settings with a return path. One in-flight post disables duplicates.

| Card state | Visible response |
| --- | --- |
| Draft or setup needed | **Not sent yet**, Edit, Dismiss and Send or Set up |
| Sending | **Sending to Dot…** with no further send action |
| Acknowledged by Slack | **Sent to Dot** and Open in Slack. Booking and task completion each need separate evidence. |
| Handoff | **Copy and open Slack** with unverified delivery |
| Known failure | **Not sent**, reason, Edit and deliberate Try again |
| Uncertain or interrupted | **Delivery unknown**, Check Slack and **Send again…** with explicit confirmation. Never retry automatically. |

### Formal End session

1. Settle a pending reply with Wait or Stop. Offer **Return to draft** or **Save as final journal entry** for unsent text. End pauses the conversation and opens Session summary in review. Opening the page by itself leaves the session open.
2. Show a switch and exact input for each eligible job, including Summary, New entries and optional Feelings. With no selected contexts, default to summary only and allow selection. Nothing leaves the device from this flow until **Send and save the results**. Keep **Write summary myself**, **End without a summary**, Help and **Return to chat** reachable.
3. Show actual stages and Stop. Further reading of previous entries requires its own review or a skip. A proposed reorganization shows affected notes with exclusions and **Keep current structure and save**. Show retained results, omissions and failed jobs, with retry where safe, manual editing or saving without the failed part.
4. A saved chat commits the reviewed results together. A session-only preview shows **Save to this device** and **Don't save** with affected records. Only a confirmed commit earns the saved check. List summary, context entries and their confirmation status, feelings, goal notes, met milestones and skipped items.
5. Leave **Undo what was added**, **Open contexts** and **Continue session** available where applicable. Undo preserves later independent edits. Continue reopens the same provider conversation where available and the next review covers only new turns. Offer optional Patterns review separately after save.

## Workspaces

Every center page has a stable heading, Back to its origin, one primary action and a scrolling body. Large workspaces may open a detail pane within the center or replace the list at narrower widths. Opening a detail remembers the selected row and offset. Preserve unsaved forms on navigation. Show an empty state with the first useful action, a distinct error with recovery and a stale indication when displaying older data.

| Page | First view | Detail and decisions |
| --- | --- | --- |
| Goals | Active goals with confirmed milestone counts, pin and status filter | Title, outcome, contexts, observable criteria, editable milestones and dated notes. Pause, resume or close from More. Complete only when eligible. Rewording preserves status. |
| Progress and Achievements | Dated progress and setbacks for the selected goal or all recent entries. Completed goals have their own list. | Record progress inline. A setback leaves completed checks intact. Achievements show completion date, contexts, notes and milestones. Linked contexts share one goal. |
| Contexts | Tree with placement, description, use policy and setup for existing unplaced records | Summary & recent, Full history, background, dated changes, undated material, linked goals and source. Distinguish user overview and generated overview. Show impacted goals before deletion and protect an active goal's last link. |
| History and People | **Who is who, and open questions** from a context | Resolve namesakes, occasions, periods and unfiled entries. Confirm, disagree, group, archive, correct an error or record a later change. Show revisions and Undo. Review cross-context connections and limits individually. |
| Mental State | Quick check-in with multiple feelings, optional intensity, words and time. Expand for detail. | Day, week, month or custom timeline, absent days left blank, undated entries separate. Backdate, edit, review uncertain entries and safety concerns, access **My plan for hard moments**, Help and separate export. |
| Patterns | **Start an investigation**, Worth exploring, My discoveries, In progress, Retired | Plain-language finding, applicable scope, occasions, denominator, benefits, costs, exceptions and missing evidence. Open sources locally. Review, revise, limit, retire or permit exact text for chat. |
| Session summary | Current open, review, partial, saved or undone state | Resume the precise stage. A pending decision takes priority over decorative completion art. |

**Context permissions.** Offer Automatically, Only when I select it and Never automatically with notes excluded. Explain the effect on shared entries in Settings and at the exclusion decision. Show user-approved connections only within scope. Corrected, removed or excluded evidence immediately withdraws dependent excerpts and claims until eligible again.

**Mental State privacy.** Keep importing selected session feelings, extracting stated feelings at End and sharing recent check-ins as distinct opt-ins. If sharing is on, offer at most three eligible entries from the last seven days, reviewed every time. Exclude safety concerns. Explain the separate export, backup inclusion and private PC scope at the relevant controls.

**Pattern Detective.** Keep the existing Patterns destination. Start with a question and permitted scope. Show comparable occasions, alternatives and counterexamples as an accessible list. A selected finding may reveal one short connector to evidence. Let users make a manual finding or step through reviewed requests, clarify, stop and resume. Report actual coverage, skipped items and insufficient evidence. Separate review after End, investigations and one approved pattern in automatic chat. A score may order results privately. Never present it as a diagnosis.

## Settings

Open Settings within the workspace. Keep a short category list and one detail pane, collapsing to category → detail when necessary. Retain the selected category on return. Place a short explanation next to unfamiliar options and expandable **How it works** examples below the group. A settings deep link returns to its caller. A preference applies immediately where possible. Distinguish defaults for new sessions from changes to this session.

| Category | Controls and explanations |
| --- | --- |
| Appearance & window | Light, Dark, Follow system, text size, panel visibility, automatic Compact switching, preview of both layouts and keyboard commands. Motion follows System, Reduced or Full. |
| Sessions | Default guided approach with plain label, psychology term and one-line example. Explain Formal, Yapping, depth, session overrides and writing only. |
| Privacy & storage | Default storage, provider retention versus local storage, exclusions, scoped export, backup, restore, legacy memory review and impact previews. Link to Mental State's separate controls. |
| AI agents | Exactly two rows, Main agent and optional Sub-agent. Model, supported intensity, availability, **Use this model** and a synthetic **Test connection**. Explain restrictions, consent scopes, automatic context use, optional connections, three Patterns switches and reflection web search off by default. |
| Dictation | Default or named microphone, missing device, local model status and download, CPU/GPU and language. Explain insertion and cancellation. |
| Elder & voice · planned | Show Elder, gestures, pointer response, milestone nod, speech enablement, mute, output volume, captions and explicit sample playback. Explain local voice availability. |
| Suggestions & follow-up · planned | Separate invitation and accountability controls, style, topics, exclusions, quiet times, reminder limits and private startup text. Link from For You. |
| Connections | Send to Dot with PC credentials, Check and save, verified IDs, Open DM and Remove. Phone access account and server start/stop on PC. Schedule Maxing shows Disconnected. Future Notion mapping and Dot read access stay independent. |
| Help & shortcuts | Offline help, support plan, keyboard commands and compact examples of unfamiliar workflows. Keep immediate Help directly available outside Settings. |

**Keyboard and access.** F6 / Shift+F6 cycle visible regions. Tab follows visual order, arrows navigate rows and choices, Enter selects and Escape dismisses the topmost sheet first. Trap focus only in a modal decision. Restore focus to its opener or the nearest surviving action. Ctrl+N starts a session, Ctrl+L focuses writing, Enter or Ctrl+Enter invokes the displayed composer action, Shift+Enter or Ctrl+Shift+Enter inserts a line. Pending Enter does nothing. A composer shortcut can never confirm a remote preview, delete or send to Slack. Announce statuses once without stealing focus. Provide text alternatives to every sound, drawing and animated cue.

## Planned interfaces

Use the [workflow proposal](future_2.md) for feature behavior. Each design below includes an entry, a first view, a decision and a way out. Prepare empty, populated, pending, denied, stale, offline and partial examples as applicable. In a design preview, use fictional records and simulated outcomes, label the preview clearly and keep real actions disconnected. Hide unavailable destinations in the everyday app.

### One route from chat and back

```text
Chat, Explore or For You
  → direct request or one precisely worded invitation
  → selected record or scoped workspace
  → review result · return without result · cancel
  → original view and optional removable result
```

Use seven registered workflows. Personal Model opens a correction, Pattern Detective opens an investigation, Life Experiments opens a notebook, Second Take opens practice, Goals and plans opens a proposed change, Follow-up opens For You and Dot opens its editable card. Contexts and People open under their record owner. Ordinary chat is the default. Listen, Understand, Challenge, Practice, Experiment, Decide, Remember, Review and Quick check-in can be conversational intentions. Avoid a permanent toolbar of modes.

- Resolve a direct command locally where clear. One ordinary reply can offer one foreground step. Keep distinct explicit requests in their own cards with separate approvals. Validate the target, action, source permissions, owner and revision. An invalid suggestion leaves the valid answer readable.
- A button and the question above it must promise the same action. A short “yes” can consume one current, unique invitation once. A quote, deferral or expired invitation does nothing. Clarify ambiguity narrowly. Opening a page grants no authority to transmit, save or change a record.
- Capture the origin session and turn, chosen agent and effort, parent visit, draft and selection, focus, reading anchor, mode and authorized references. Keep nested visits in memory. Chat → Patterns → Second Take returns to Patterns first. Closing the child preserves the parent's draft.
- Pass only approved material. Show a short, editable handoff where appropriate. **Return without result** and Cancel leave no handoff. Deliver a confirmed result once to the originating live chat as a removable item with its scope. Include it in the next applicable request review. Returning needs no relay call. Do not switch focus to an inactive origin, deliver to another chat or guess an origin for a standalone visit. Discard delivery if the origin was deleted.

### Life Experiments

**Rollout.** Follow the [Life Experiments blueprint](blueprint/live_experiment_plan.md). The first offline notebook needs only Active, Completed, New experiment and local finish with an optional reason. Add reflection and summary in LE-2, Suggested and chat entry in LE-3, chain tools in LE-4 and Discoveries in LE-5. The layout below shows the complete destination.

Enter through Explore → Plan, a reviewed pattern, a goal, a direct request or an eligible offer. A small offer shows the question, why now, activity, observation and effort. Expand for evidence and an optional prediction. Offer **Accept**, Edit, Discuss and Reject. Accept changes the card to **Added to Experiments · Open** and leaves the reader in place. Only Open enters the workspace. A session-only user sees the persistence choice before creating a durable record.

```text
← Back                 Life Experiments                  New experiment
Active     Suggested     Completed     Discoveries       Group by chain

What helps me get started?                                  View chain
  Five-minute starts                              3 of 5 attempts recorded
  Friday · Opened the editor. Forgot to rate afterward.
  Record attempt      Add note      Finish experiment      More
```

| View | Content and action |
| --- | --- |
| Active | Running, paused and resumable reflections. Start a manual experiment at any time. |
| Suggested | One eligible invitation and deliberately saved ideas. Inspect examples, adjust effort, reject or suppress a topic. |
| Completed | Results by question, summary state and dates. Include archived or abandoned records by filter. |
| Discoveries | Only interpretations deliberately kept. Show supporting and contrary experiences, limits, date and source. Edit, disagree, limit scope, retire or withdraw from chat. |

**Plan.** Ask what the person wants to learn and the smallest voluntary, reversible action. Select a single experience, an opportunity, repeated practice, A/B comparison or structured measurement. Show only relevant fields. For structured comparisons show units, anchored scales, order and comparison rule. Preserve the original prediction and plan revision alongside edits.

**Record.** Keep the question and activity above a stationary timeline. Separate a dated note from an attempt. Let the user type, dictate or confirm an exact chat attachment. Record Planned, Tried, Partly tried, Skipped, No opportunity or Unclear, then optional effort, reaction and outcome. Use free text, time or a count. Show a bar only with a real total. Three notes about one attempt still count once. Pair only comparable ratings and show missing counts. Three attempts out of five with two complete pairs gives **3 of 5 recorded · 2 comparable pairs**. The other planned attempts stay open.

**Count.** Count Tried once per confirmed occasion. Show Partly tried separately and follow the agreed completion rule. The remaining states add no completed attempt. Ask whether ambiguous reports belong together. For a total that includes documented attempts, show **4 reported · 3 documented**. Pausing suspends reminders. Abandon closes without reflection.

**Finish.** Offer Finish even at zero attempts. Reaching a date or count never closes the work. Finish opens a resumable reflection beside the notes. Ask one opening question and at most one follow-up. Allow skip, manual summary or return. **Finish and summarize** closes the activity separately from summarization. Preview the exact chosen notes, coverage, destination and retention before one optional sub-agent job. Review its short draft with reaction, prediction, exceptions, user interpretation and open question. On failure keep the finished record and offer **Write my own**, **Summarize later** or **Leave without summary**. Show Correct summary, Undo save and Reopen. Reopening withdraws the old result from current use.

**Chains.** Group by question across views. Show the latest approved takeaway, active count and unresolved branches. Open the selected path in a keyboard outline with breadcrumb, collapsed siblings, chronological view and comparison. Each test has one home. Repeat, change a factor, test another explanation, try elsewhere or check an exception only by choice. Show why each branch exists. Preview descendants before moving, merging, detaching or archiving. Prevent cycles, offer Undo and preserve surviving children.

**Knowledge.** Saving a summary, keeping a discovery, sharing it in chat, updating a goal and revising a pattern are separate decisions. Count one occasion once across its notes and summaries. When a source is withdrawn, remove dependent evidence from use. Keep independent observations. An unanswered question is a note until the user chooses to act.

### Second Take and Mirror Mode

Enter through Explore → Practice, a direct request or **Practice this**. Start with a skill, situation, objective, generic role and adjustable assumptions. Offer Supportive, Realistic (default) and Challenging. A selected People record requires permission and a preview of the traits or examples used, with redaction. Begin at the difficult moment.

```text
← Return to chat         Second Take · Simulation          Finish practice
Objective · Agree on a smaller first delivery                 Realistic ▾

Supervisor · Simulated                                  Attempts
Which part could wait until Friday?                      A  Explain scope
                                                         B  Offer choices ✓
Your response…                                     Dictate          Send
Pause        Rewind        Try another response        More
```

- Keep **Simulation**, Pause, Finish and immediate exit accessible. Narrow Standard uses a drawer for branch details. Acting and coaching have distinct speaker labels. Pause freezes the scene and reveals Hint, Coach me here, alternatives, difficulty and perspective controls. Help leaves the role immediately. The selected main agent handles setup, acting and coaching in an isolated conversation.
- Rewind to a decision with only the facts known then. Mark the branch point once. A new response creates a sibling. Compare observable choices side by side and label any changed conditions. Keep missing ratings unknown. Start with three comparison branches and a bounded eight-turn request window. Ask before releasing a branch. Local rewind needs no generation.
- **Talk to a version of me** opens Mirror Mode. **What this mirror will use** lists up to five permitted excerpts with origin, dates, exceptions and Remove. If none qualify, invite two user-written sentences. Keep **Simulated self** visible for two to four exchanges, then offer Continue. **Why did the mirror say that?** shows a source or a hypothetical line. **That doesn't sound like me** edits the portrayal, with Resume or Restart. Later perspectives may use a dated self, selected values, doubts or a reviewed pattern.
- **Finish practice** ends acting. Show What worked, What was missed and One thing to carry forward. Offer an editable short takeaway, retry after a known evaluation failure, a user-written result or **Return without result**. **Leave now** exits immediately. Stop the actor's audio before any optional Elder coaching. Keep the actor and coach distinct in captions and voice.
- Keep the scene, branches, hints, audio and fictional dialogue in visit memory only. Clear them on finish, discard, origin closure or shutdown. The removable practice result expires with the originating live conversation. Keep practice out of normal history, exports, automatic summaries, evidence, reminders and real actions. A later **Save short takeaway** would require its own eligible saved-chat action. Reserve a future template picker under New practice. Personal history and saved branches require a separate retention design.

### For You and proactive assistance

Enter from Explore → Plan, a direct question or a single optional **What's on today** strip on Standard startup. Place it in available space above the editor without covering the draft or shifting a restored paragraph. Omit it when no question qualifies. A privacy preference substitutes **One follow-up is available**. Startup uses local data, with no modal greeting, audio, model request or new session.

```text
What's on today                                            Open For You
You planned to test the narrow layout yesterday. How did it go?
Talk about it       Done       Later       Dismiss       Start my own chat
```

**Talk about it** starts a focused exchange only on request. **Done** previews the exact checkmark or asks which item. **Later** chooses a date or opportunity. **Dismiss** retires the question. **Never ask about this** suppresses the topic. Ignoring the strip leaves the user's next conversation free of it.

| For You view | Information and decisions |
| --- | --- |
| Today | One featured question and an expandable list of requested reminders and due items. |
| Upcoming | Expected outcomes, planned dates, commitments and user-requested follow-ups. |
| Goals and plans | Current progress, blockers and next steps linked to the original record. |
| Weekly review | Calculate Planned, Done, Partly done, Blocked, Changed and Unknown once per linked item. Separate explicit skips. Choose topics for optional discussion. |
| Recently resolved | Reversible outcomes and dismissals with links to their owners. Start with 30 days of minimal references. |
| Settings | Jump directly to accountability, timing, style, topic exclusions and connections. |

Reconcile confirmed evidence locally before choosing a question. Match the exact source, revision and occurrence. A confirmed milestone clears its question. A partial answer retains the missing step. Conflicts show both sources and dates. Absence of a report stays unknown. Keep task, follow-up and message delivery states independent. Undo recomputes only affected questions. Avoid a second editable copy of goals.

**Attention rules** follow the [shared limits](future_2.md#shared-attention-limits). Apply the strictest applicable limit at display time.

- Accountability starts Off. Low allows one unsolicited check-in per rolling seven days. High allows three and at most one useful revisit of an unanswered item. Style is independently Gentle, Balanced, Direct or Analytical. Allow quieter topic overrides, quiet times and exclusions. Ask before adapting settings from explicit feedback.
- Across features, at most one unsolicited prompt per conversation and one per local day. Count a displayed startup card once. Deliberately opened lists and requested reminders remain available. Stay quiet during Help, sensitive listening, review, unrelated focused work, Yapping, active practice and experiment closure. No catch-up burst.
- Experiment and practice invitations start off. **Occasionally** shares one invitation per rolling 14 days with at least three intervening completed Formal sessions. Hold while an offer or experiment is active. Expire unanswered offers after 14 days or earlier on source change. Rejection requires at least 60 days and materially new evidence. Finish or abandonment starts a fresh 14-day quiet period. Honor permanent topic suppression. A direct request remains available.

### Later destinations and connections

| Placement | Intended first interaction and boundary |
| --- | --- |
| My Mind → Personal Model and People | Filter an outline of experiences, values, preferences, relationships, strategies and outcomes. **Why do you remember this?** reveals dated evidence, speaker, interpretation, scope, exceptions and revisions. Offer Accurate, Partly, Disagree, Explore together, correct, record change and retire. Keep a list alternative to any map. |
| Patterns → Catch Me Earlier | Choose **Ask me here next time** on a sequence. Preview the cue, examples, exceptions, scope, wording, limit and review date. In eligible shared chat offer Yes, Let's explore, Different situation or Stop watching. No background capture. |
| Reflect → Prediction Journal | Record original expectation, confidence, time frame and observable outcome. Compare revisions with the actual, partial or unresolved result. Show sample sizes only for comparable reports. |
| Review → Growth and version history | Select two periods. Compare what changed, persisted, reversed or lacks evidence. Link to dated records and correction. Highlight one new observation and leave gaps visible. |
| Review → Agent Inspector | Expand a turn to inspect route, model, tools, permissions, source links, counts, duration, retries and verified changes. Omit hidden reasoning and raw payloads from diagnostics. Keep exact authorized request previews in their existing private views. |
| For You → Dot | Reuse the desktop card. Later, separately authorized reads may show only a matched verified exchange, **Dot reports scheduled** and its source. A question from Dot needs a user choice and fresh send. |
| Settings → Connections → Notion | Later read-only mapping for **Daily stuff**, **Weekly stuff** and **Long Term stuff**. Preview approved fields, item identity and view filters, then Refresh now. Show freshness and conflicts. Deduplicate shared items. On disconnect clear derived data. A future single-field write would show old/new values, require explicit approval, recheck revision and verify the outcome. |
| Progress → Schedule Maxing | Deferred. Hide the schedule line while disconnected. Future supported HTTP reads may show one workload line, source, zone and freshness. Keep local work available on failure. Any later task or placement write requires its own exact in-app approval and verification. Never access its database. |

## Motion and loading

Follow the [animation proposal](animation.md) for timing and the Elder specification below for the character. Motion directs attention to a changed item. Every interaction remains usable throughout. Reserve the status slot at the current text scale. Allow only one moving focal point per operation.

| Event | Visual treatment | Timing target |
| --- | --- | --- |
| Press or keyboard action | Native pressed state with focus visible | Immediate |
| Selection, changed field, measured progress | Ease the accent or fill to the new value. Update numbers at once. | 120 ms |
| Drawer, page or deliberate mode switch | Place content at final geometry. Draw a short inner edge or heading line. Skip on ordinary refresh. | 180 ms in, 120 ms out |
| Reply | Show all text. Accent the speaker label or Jump to latest once. | One brief arrival cue |
| Confirmed save, milestone or delivery | Replace the activity mark with a check in the same slot. Undo interrupts it immediately. | 220 ms |
| Unknown duration | One ink dot moving on a short line. Keep it still if Elder supplies the motion. | Begin after 250 ms, 1.4 s per cycle |
| Companion | One restrained glance or nod, then settle | About 350–600 ms |

### Waiting and recovery

- **Startup.** Paint the Standard shell and local controls first. If opening local data blocks use, show the page-fold mark and **Opening conversations…** in the empty center. Keep Help available. Replace that area as soon as usable. A failed open shows Retry and recovery guidance. Start optional capabilities independently. No artificial splash delay.
- **Page first load.** Keep the heading and Back active. Show a quiet loading line in the empty content area. On a refresh, keep the last valid content with a small updating status. A real empty result offers one useful action. A failure states what could not load and how to retry.
- **Action pending.** Update the label and available controls immediately. Delay only the looping mark. Show a count or progress bar for known totals, such as checked evidence pages or downloaded bytes. Unknown waits get stage text. A result cancels the delay and loop in the same UI turn. Never wait out a cycle.
- **Permission or review.** Stop activity cues. Use an open circle and the exact choice. Distinguish **Ready to review** from **Saved**. Partial results list completed, skipped and failed parts with recovery. A save check reflects the controller's committed result. A delivery check requires acknowledgement.
- **Interruption.** Stop motion immediately on cancellation. Show **Stopping…** until confirmed, then Stopped or the actual outcome. Preserve drafts, retained results and retry options. Delivery unknown remains visible. Late work updates only its valid owner. Do not replay completion when revisiting.
- **Reduced motion.** Follow the system preference and fall back to Reduced when unavailable. Settle active animations immediately when selected. Use static text, icons, focus and captions. Disable loops, blinking, pointer tracking, gestures and mouth movement. Preserve controls and audio choices.

## Elder

Use the approved [Elder kit](../logos/Mascot_1/README.md) throughout. It supersedes the early cloud sketch. The [original artwork](../logos/Mascot_1/model.png) defines the weathered iron face, level ice-blue eyes, horizon emblem, straight grille and hydraulic neck. Keep the expression neutral. The [offline preview](../logos/Mascot_1/preview.html) is a reference for performance, timing and interruption. Its demonstration controls and canned replies belong in the preview.

### Placement and behavior

- Offer a fixed 40 px portrait slot in the conversation header. Use a crisp static crop at small sizes. Hide art before compromising the title, Help or controls. Show no ambient animation elsewhere on the desktop.
- Selecting Elder opens **Companion view** inside Standard or Full-screen. Place a bounded portrait above the same conversation with captions, microphone state, **Mute**, **Stop speaking** and **Back to chat**. Preserve the reading anchor. Opening the view starts neither recording nor speech. A later opt-in floating shortcut may show Elder and **Open Reflection** only, with easy dismissal and no private text, listening or unsolicited sound.
- Keep visibility, gestures and speech independent. In Compact, offer voice controls beside active playback and access to Companion view via Standard. Never infer an expression from a feeling, disclosure or time away. A milestone nod is optional and occurs once after confirmation.

| State | Trigger and pose | Exit |
| --- | --- | --- |
| Idle | Still, with infrequent blinks when allowed. Optional shallow pointer tracking only over the portrait. | Sleep between events. Return gaze to center. |
| Thinking | A real pending reply starts a single small nod and status light. | Settle on review, completion, cancellation or failure. Repeated status refreshes cannot restart it. |
| Mic | While capture is actually active, respond to local input level. Keep timer, Stop and Cancel explicit. | Return to neutral as capture ends, including during transcription. |
| Talk | Animate the grille from audible output. Close through pauses. Follow captions with the playback cursor. | Stop, mute, playback end, navigation away from the speaking context, error or shutdown clears audio and pose. |
| Help, consent, uncertainty or failure | Still neutral portrait with text and choices taking priority. Interrupt speech. | Resume current state after resolution without replaying queued gestures or speech. |

### Local voice and rendering

1. Default to silent text. Enable speech explicitly in Settings and offer **Read aloud** on a finished reply. Use the approved English preset from [voice.py](../logos/Mascot_1/voice.py) with Microsoft David Desktop, 50% robotic processing, quiet static on and 90% playback speed. A sample uses synthetic text. Speak only the chosen reply. Keep consent, private drafts and diagnostics out of speech.
2. Show **Preparing voice…** and Stop during cold start. Send the final text once to the local worker through the existing in-memory renderer. It produces up to 160 characters per phrase, mono signed 16-bit little-endian PCM at 19,845 Hz with pauses included. Keep at most one phrase ahead. Resample only where needed. Preserve the radio opening and closing once per reply. Do not create conversation WAV files.
3. Use the playback cursor for caption text and actual output level for motion. Normalize about 44 ms of samples using `clamp((RMS − 0.006) × 6, 0, 1)`. Use a still face without timing data. Never open the microphone for lip sync. Provide Stop speaking, portrait activation during speech and Escape when no higher-priority dialog owns it.
4. On interruption silence the output immediately, clear buffered phrases, invalidate the request and reset the face. A late Windows synthesis completion cannot restart speech. If the voice, dependency or device is unavailable, keep the text readable and offer local setup or text only. No remote fallback.
5. Tk cannot execute the [JavaScript rig](../logos/Mascot_1/animation.js) directly. Start with native static and bounded pose rendering against its idle, thinking, mic, talk, look and dispose contract. Compare a lazy local browser surface only if the native result loses essential detail from the [model](../logos/Mascot_1/model.js). Measure total process memory and input delay before adopting it. Limit the enlarged active surface to the reference 480 × 480 and about 24 fps. Suspend when hidden, release on close and fall back to a still portrait. Pass pose and levels to the renderer only.

## Performance

### Starting evidence and priorities

Source review shows two expensive paths to measure first. In [ConversationPage](../app/ui/conversation.py), a Dot send calls `render_transcript`, which destroys embedded controls and clears the Text widget. A matching result in [AppWindow](../app/ui/app_window.py) calls it again. A reader can lose their position or selection when those widgets are replaced. [SessionsPanel](../app/ui/panels.py) also recreates rows during refresh. Target a single card update and a keyed session-row update first.

The [earlier isolated comparison](frontend_method.md#earlier-isolated-comparison) measured 600 synthetic turns at 13.52 ms median for a full rebuild and 4.73 ms for a single append. It excluded actual screen delivery, real cards and storage. The [Job Tracker investigation](research/EM_improvement.md) found tile blending and nested repaint costs in another program. Reflection's theme already uses classic layout frames, flat borders and one transcript. The cause of lag during window movement still needs measurement in Reflection.

### Rendering and resource rules

| Trigger | Update | Preserve |
| --- | --- | --- |
| Typing, caret, feeling or option change | Current field, count, validation and only necessary editor height | Existing transcript, panels and pending request snapshot |
| Reply or status change | Append one turn or replace its marked status range. Reconcile only returned cards. | Reader's anchor, selection, next draft and unrelated controls |
| Card action, milestone or Undo | Patch the identified card or row and affected progress figures once. Keep recovery on the same item. | Other cards, forms, list position and focus |
| Session list update | Insert, move, rename or remove rows by ID. Reveal the selected row only for deliberate navigation. | Independent scroll and keyboard selection |
| Pure window movement | Ignore position-only Configure events in application layout work. Let the OS move the window. | Widget tree, timers, content and caches |
| Resize, exposure or DPI change | Repaint exposed regions. Coalesce size changes and recompute metrics only on real scale changes. | User panel preferences and current visit |
| Theme, text size or actual page change | Apply shared tokens in place. Reflow visible content once when necessary. Load heavy details on demand. | Session, unsaved controls, focus and meaningful reading position |

**Anchor algorithm.** Before a mutation, capture follow-at-bottom, the first surviving visible turn ID, character offset and vertical pixel offset, plus current focus and selection. Use existing turn marks and add bounded card ranges. Patch once. After layout, restore the marked text at its offset, or the nearest surviving neighbor if removed. Preserve the editor independently. Move focus only if its owner disappeared. Fractional scroll alone drifts when a long thread changes height.

**Window movement.** Separate title-bar dragging and shaking, uncovering a window, edge resizing and crossing monitors in traces. Skip application work for unchanged client dimensions and scale. During resizing keep the native frame responsive, coalesce the latest dimensions at idle and limit heavy transcript wrapping to settled bounds. Compare against the current held-page behavior and 50 ms release check. Use a temporary edge guide if a live reflow misses budget. Avoid a full-window screenshot cache, animated intermediate widths or an unpainted gap. Native maximize and keyboard changes apply directly.

**CPU and RAM.** Keep the single Text surface, shallow painted frames and native interactive widgets. Reuse small Canvas items for decoration. Avoid tiny tiled images, stacked full-size translucent frames and per-turn windows for static text. Instantiate expensive pages and audio only when used. Release dormant renderer resources and obsolete view bindings. Preserve drafts as state without keeping a second live workspace. Page long histories only after measuring the crossover. Bound any proven cache by size, owner and revision. Invalidate on edit, exclusion, Undo, scale or theme change as applicable. Never cache private prompts, audio or whole-window frames for convenience.

**Work scheduling.** Keep local choices, filtering, counts, arithmetic, rewind and navigation deterministic. Use already loaded state for immediate feedback. Database operations stay behind the controller. Blocking I/O, synthesis and long jobs use the [existing worker path](../app/jobs.py). Validate session, target revision, attempt and cancellation before applying results on the UI thread. Coalesce related updates, prioritize interactive work and let the event loop process input between batches. Start future follow-up checks with 20 due items and 50 disposable derived records per cleanup batch. No continuous scans, extra model calls for presentation or idle animation loop.

**Timers.** Give each active cue one owner and generation. Use Tk `after`, monotonic elapsed time, eased arrival and departure, and skip missed frames. Cancel delayed starts and active timers on completion, replacement, hide or destruction. Stop view callbacks before destroying the root. Cancelling a visual cue cannot cancel a worker. On shutdown signal jobs, stop capture and playback, release listeners and reject late results.

### Proposed performance budgets

Calibrate on a named Windows reference machine before enforcing these targets. Record build, display scale, window dimensions, synthetic history size, cold versus warm runs and sample count. Report median and p95 separately. These are implementation targets, with no claim of a measured pass.

| Measurement | Starting target |
| --- | --- |
| Warm local press to visible feedback | p95 ≤ 50 ms. Simple deterministic action to settled result p95 ≤ 100 ms. |
| UI callback during typing, append or drag | Aim for ≤ 8 ms p95 of application work within a 16.7 ms frame at 60 Hz. Record visible frame gaps separately. |
| Resize release to stable layout | p95 ≤ 100 ms with one final mode commit and no oscillation. |
| Idle CPU | Below 1% average process CPU over 60 seconds with optional services idle. Include child processes and document measurement convention. Hidden or reduced art schedules zero visual frames. |
| Memory stability | Record private bytes and working set at warm idle, peak and settled idle. After warm-up and 20 identical mode/page cycles, target ≤ 5 MiB retained growth and no steadily rising widget, image, timer or worker count. Measure Elder and voice separately. |
| Short and slow waits | An 80 ms result skips the loop. A 3 s wait exposes status immediately and one delayed indicator. Stop and result handling have no animation delay. |

If a target is missed, separate controller time, queue delay, Tk mutation, layout and paint. Compare the same fixture with the smallest suspected cost removed. Prefer less work per event before adding caches, threads or a new toolkit. Retain only aggregate counts and timings in diagnostics.

## Delivery and acceptance

Start with one desktop interaction. **Dismiss a suggestion halfway through a long conversation while a draft is selected.** The card disappears, the same nearby sentence stays under the reader's eye, focus moves to a surviving control and the draft selection remains. A failed dismissal leaves the card actionable. Use that interaction to establish the baseline before adding motion.

| Implementation step | Focused acceptance evidence |
| --- | --- |
| 1. Incremental conversation and panel updates | At 20, 100, 300 and 600 synthetic turns, compare one append and one card change, both at the end and in history. Check callback timing, selection, draft and focus. Simulate a late result after Stop and retry. |
| 2. Standard and Full-screen | Open at the proposed default. Check 799/800 and 1119/1120, hidden panel choices, F11, native maximize and restore. At 200% text scale confirm reachable controls in both themes and high contrast. |
| 3. Compact and automatic switching | Exercise 639/640/641 and 759/760/761 from both directions. Reverse before release, drag by a corner, shake by title bar, uncover, Snap and change DPI. Verify exactly one intended transition and compare a recording for jumps or lag. |
| 4. Compact task continuity | Dictate into a marked draft, review a send, stop a reply and record progress. Open a complex End review in Standard, decline and return. Resize during a pending decision and a rehearsal. Verify retained state, no implicit send and no lost work. |
| 5. Loading, motion and Elder | Compare fast, slow, partial, failed and unknown outcomes. Switch to Reduced mid-cue. Hide the portrait. Interrupt a synthetic short clip and the [long passage](../logos/Mascot_1/samples/passage.wav), mute, change session and simulate a missing device. Verify captions, immediate silence and idle resource use. |
| 6. Workflow previews | Use fictional invitations and visits. Try double acceptance, stale revision, cancel, nested return, deleted origin and an unrelated active chat. Review experiment early finish, Mirror correction and a resolved follow-up. Confirm one scoped result or none. |
| 7. Later integration gates | Review the seven workflow definitions and versioned prompts before enabling routing. Prove the visit with Patterns, then notebooks, practice and local reconciliation. Add proactive prompts only after suppression checks. Test Dot with a fake transport. Keep external connections on their own milestones. |

**Cross-cutting checks.** Choose the applicable row per change. With disposable storage or fakes, compare a saved Formal review, a session-only preview, Undo after a subsequent edit and Yapping closure. Verify local Help and writing when agents are unavailable. Compare motion and reduced motion at matched dimensions. Use recordings for movement, screenshots for layout and timing traces for latency. Keep private content out of fixtures. Follow [development checks](development.md#choose-a-check) for implementation work.

**Platform boundary.** Compact is a Windows layout. Android keeps its existing Talk, Sessions, Goals, Summary and Settings surfaces and its installed request and response shapes. Keep desktop credentials, files, direct deletion and session-only records on PC. Preserve the [documented card exception](feature_parity.md#destructive-cards) as an open issue. At an approved shared milestone use the [feature ledger](feature_parity.md) and [synchronization guide](mobile_app_synchornization.md).

## Design references

- [Current workspace](UI%20design.md), [frontend method](frontend_method.md), [rendering investigation](research/EM_improvement.md) and [animation](animation.md) define the starting visual language and measurement approach. This plan replaces the old narrow example as the primary small-window experience. Drawers still support constrained Standard windows.
- [Architecture](architecture.md), [decisions](decision.md), [Personal Model](blueprint/personal_model_implementation_plan.md), [Context remake](blueprint/context_remake_plan.md) and [Pattern Detective](blueprint/pattern_detective_plan.md) define record ownership, permissions and review boundaries.
- [Product vision](future.md) and [workflows, practice and follow-up](future_2.md) define the future surfaces. The latter supplies the shared rules for navigation, retention and attention.
- [Artwork inventory](../logos/README.md), [Elder source kit](../logos/Mascot_1/README.md), [preview behavior](../logos/Mascot_1/preview.js) and [sample timing](../logos/Mascot_1/samples/cues.js) provide the approved visual and audio references.
