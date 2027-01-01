# Desktop and Android feature parity

Use this ledger to plan [milestone synchronization](mobile_app_synchornization.md). **Last verified release pair — none recorded.** The starting inventory comes from source at `089f4fe`. It is not a release tag or evidence of a physical phone test. See the [roadmap](roadmap.md) for prior test and build evidence.

## How to maintain this file

Use a stable ID. Change only the row for a user-visible difference, a changed shared contract or an approved port. Split rows if only one action is approved. Keep the expected outcome and older-client constraint short. Use the status and target to choose work.

- **Shared** means the named behavior exists on both platforms in source. It may still need verification.
- **Gap** means missing or outdated behavior with no commitment to port yet. **Experiment** means the desktop interaction is unsettled.
- **Approved** identifies work assigned to a milestone. Move to **Implemented** once ported, then **Shared** after recording the applicable verification evidence. Use **Blocked** for unresolved behavior or compatibility.
- **PC only** is intentional. Leave it out of a sync unless the decision changes. A dash means no target assigned.

## Inventory

| ID | PC behavior | Android today and compatibility notes | Status | Target |
| --- | --- | --- | --- | --- |
| S01 | Saved sessions, rename and resume | Sessions and Talk use the PC session. Desktop draft edits update its history timestamp. Opening a row preserves its order. Phone IDs, options and draft requests keep their existing shape. | Shared | Compact and Full-screen are desktop layouts. |
| S02 | Formal chat, feeling, depth, approaches and contexts. AI replies come only from the main agent; Writing only otherwise. | Talk can send and stop on the Remote route. The app still offers **Local model** and starts with it: the PC refuses that with an explanation, saves nothing and never sends it on. Remove the choice at the next port. | Gap | — |
| S03 | Yapping with styles and no commit on Close. Replies only from the main agent, at its chosen intensity. | Works on the Remote route. A local one is refused as in S02. Preserve formal defaults for omitted options. | Gap | — |
| S04 | Journal without a reply | Reads journal turns. Cannot create them. | Gap | — |
| S05 | Retry or edit failed message | Directs user to PC. Unknown delivery needs a distinct retry path. | Gap | — |
| R01 | Main agent and optional sub-agent, each reviewed for new destinations and sources. Contexts matched per message, on the PC also automatically from the tree of contexts. | PC prepares and sends. Phone can approve, remove sections or decline. It can't review a sub-agent, so none is used: fixed rules and every selected context, with excerpt limits. Since 2026-12-28 the PC sends no background with a goodbye and picks older notes and goals differently for phone messages too, sends only the fitting notes of a short context instead of all, names the date and time in every request, and may add an open question from an earlier session as a block of its own; requests and responses keep their shape. The provider must be confirmed once in PC Settings → AI agents. Preserve origin and consent. | Gap | — |
| R02 | Edit preview text, inspect past outbound requests and what the sub-agent received | Phone cannot freely edit blocks or open **What was sent**. | Gap | — |
| G01 | Accept or dismiss proposals, edit a note, choose goal contexts | Talk supports these actions. See destructive exception below. | Shared | — |
| G02 | Adjust a suggested goal change | No full adjustment editor. | Gap | — |
| G03 | Create goals and milestones, tick milestones, add notes, complete and view Achievements | Goals supports direct actions. Completion still depends on PC validation. | Shared | — |
| G04 | Direct goal edits, pause, close, pin, milestone wording and full note history | Latest note shown. Some changes possible through chat cards only. | Gap | — |
| G05 | For You dated reminders, local weekly review, and opt-in goal check-ins at startup or in relevant desktop chat | Phone goal edits can change the owner state read by desktop For You. The phone has no reminder screen or follow-up action. Existing goal and chat response formats still apply. | Gap | — |
| C01 | Create and edit contexts. The PC also has their place in the tree, description and permitted use. | Goals supports creating and editing. The tree, its settings and the mapping review are only on the PC; a context made on the phone is unplaced until then. Keep stale-write rejection and conflict recovery. | Gap | — |
| E01 | End session with a review of the sub-agent's exact input, an optional second review, a look at a context's organization, retry, undo and continue | The phone can end, undo and continue. The review happens on the PC: ending again answers 409 with that explanation, and `review` stays `waiting`. A session without a selected context no longer uses all of them; contexts can then be chosen only on the PC. What the app left out of the answers is shown only on the PC. | Gap | — |
| E02 | Write the summary by hand or end without one | Phone can't, and points to the PC. | Gap | — |
| D01 | Route a Dot request, show the exact text and send it on a click | PC sends a phone request at once when configured, as before. Phone shows the status. | Gap | — |
| D02 | Edit, resend or copy a message for Dot | PC handles manual recovery. Never auto-retry uncertain delivery. | Gap | — |
| A01 | Agent settings, default approach, offline help with the user's own support notes | Settings still shows a local model, now empty and unavailable, and the approach. Help has no support notes. Review paired safety cues when changing them. | Gap | — |
| M01 | Mental State check-ins, timeline with stated times, feelings without a date, feelings from sessions, support plan and separate export | Not on the phone. Never include entries in a phone response. | Gap | — |
| H01 | Context overview, dated history with corrections (also from End session), grouped notes, people, occasions, periods and connections between contexts | None of the people or connections are shown. Phone edits the background text only, which marks the overview as out of date. | Gap | — |
| H02 | Patterns: reviewed findings with their occasions, a review after End session, investigations and one approved text in a chat | Not on the phone. Messages from the phone never carry a pattern, and no request or response changed. | Gap | — |
| H03 | Life experiments: plans, attempts, notes, a reviewed summary, chains, discoveries, cards in a chat and one approved result in a chat | Not on the phone. Its messages never carry a result or a card, and no request or response changed. | Gap | — |
| H04 | Second Take and Mirror Mode, including temporary chat follow-up | Desktop practice. The phone uses the existing chat protocol and ordinary provider conversation. | Gap | — |
| A02 | Review legacy memory and dictate locally | Phone lacks memory review and in-app dictation. Keyboard dictation is separate. | Gap | — |
| P01 | Session-only content, credentials, provider setup, files, export, backup and restore | Outside the phone surface. | PC only | — |
| P02 | Direct deletion from management screens | No dedicated phone delete operation. Card actions need separate review. | PC only | — |
| P03 | Destructive goal changes from chat cards | Phone can accept them. Reconcile with the PC-only deletion policy before expanding the feature. | Blocked | — |

## Destructive cards

The intent in [decisions](decision.md) is PC-side review for deletion. Today [phone card handling](../app/phone_api.py) can return a `goal_delete` card. [Android](../android-app/src/components/proposal-card.tsx) asks for confirmation, then submits `accept`. The [shared proposal application](../app/proposals.py) can delete the goal. A `goal_update` can remove milestones too. Hiding a direct delete button does not enforce a server policy.

Before resolving P03, decide which operations are allowed, enforce that choice on the PC, represent it in the client and cover the relevant accepted and refused requests with synthetic data. This inventory does not change permissions.

## Verified pairs

Append a row only after verifying a pair. Record gaps separately from intentional exclusions. Keep previous supported pairs while older clients remain in use.

| Milestone | PC version and commit | Android version, versionCode and commit | Contract and tested directions | Feature IDs, evidence and gaps |
| --- | --- | --- | --- | --- |
| No verified pair yet | — | — | — | — |
