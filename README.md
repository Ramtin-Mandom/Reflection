# Reflection

Reflection is a local-first Windows app for conversations, reusable contexts and goals. The optional Android client uses the PC's saved data. Desktop development leads each milestone and Android catches up once the feature is approved.

The desktop opens in Standard. Use **Options → Window** for Compact or **F11** for Full-screen. Drag Standard to 640 px or less to enter Compact on release. Drag Compact to 760 px or more to return. Explore holds the workspaces. The writing actions beside the editor include writing without a reply, a check-in and a progress note. See the [desktop workspace guide](docs/UI%20design.md).

[Run the app](#running-the-app) · [Privacy and providers](#where-the-words-go) · [Android](#phone-access) · [Development workflow](#development-workflow) · [Roadmap](docs/roadmap.md)

## One session

1. Choose **Tired**, **Deep**, and **Talk it through**, and optionally your **Study** context. The three controls are independent. Tired keeps each reply short. Deep lets you stay with one concern over several turns. You can change any control as you go.
2. Start with “I keep putting off my practice sheet.” The model uses recent chat and the contexts and goals in view. It might ask, “What part feels hardest today?” You can pause here.
3. Later you say, “Opening just the first question helped yesterday.” You decide to try one question for ten minutes tomorrow. Schedule Maxing is not connected.
4. Select **End session**. You see exactly what the sub-agent would read and allow it, or write the summary yourself. The result is saved in one step: a summary, and a dated entry in your Study context such as “Opening just the first question helped.” **Undo** is there if you don't want it.
5. Next time, you can report “I opened the sheet but stopped there.” The Study context already holds what you learnt last time, and the end of this session adds today's part.

## Where the words go

Saved chats, contexts, goals, check-ins and older reviewed memories live in your app folder on this computer. Session-only conversations stay in memory. Explicitly saved changes to shared records can survive closing the window. Slack delivery to Dot and the optional phone server are separate connections. Without any agent you can still write, check in, edit your contexts and history, review goals, end the session manually and open Help.

**AI replies on the PC come from the agents you choose in Settings → AI agents.** Each of the two rows has its own model and intensity:

- **Main agent** talks with you. Each session keeps one conversation with it.
- **Sub-agent** is optional. It does small separate jobs: finding which of your selected contexts a message is about, checking for a request about a goal or Dot when a word suggests one, and reading a session after **End session**. Every job is a new conversation with no tools and no web search.

Choosing an agent sends nothing. A provider chosen in an earlier version is only a suggestion until you select **Use this model**. New sessions on the PC then start with **AI replies**. The menu above the message box switches a session to **Writing only**. Sessions that were local before stay writing only until you turn AI replies on. For each message:

1. A local check for danger cues comes first and opens Help before anything else happens.
2. If the session uses the sub-agent, you review its exact input: the message and the names of your selected contexts (and of goals, when it looks for a request). Allow it for the session or for one message, use all selected contexts instead, or go without background. Declining sends it nothing.
3. The app compares the message with your own entries on this PC and combines that with what the sub-agent found, so a context can match even if the sub-agent missed it. Only contexts you selected are looked at. It then picks short, dated excerpts from the matching contexts. If you ask about earlier conversations (“Where were we?”), it can add a few entries and open questions from the last three you ended. Staying on a topic brings in a little more of its history each time, and changing the subject stops that. Goals linked to those contexts can be included. For a goal change the request can include **all goals outside Achievements**, including paused and closed ones.
4. You review the main agent's request separately whenever its destination or any record in it is new. You can remove or edit parts. A context you remove stays out of the rest of the session. **What was sent**, **What was sent last** and **What the sub-agent received** show the exact text later.
5. The installed client runs in an empty working folder. The app does not provide an OS-level isolation guarantee. See [the evidence and limits](docs/research/feasibility.md).

Web search is off in reflection sessions unless you turn it on in Settings, and always available to the main agent in Yapping. Names and details are not hidden from the provider, so read the preview. What earlier turns sent stays in the provider's conversation even if you later remove a context. If you decline, your words stay in the composer.

No language model runs on this computer any more, and Reflection doesn't need Ollama. If you installed it only for Reflection, you can remove it yourself. The app doesn't touch it. Dictation still recognises speech locally.

| Provider | Storage considerations |
| --- | --- |
| Claude Opus 5.5 or Sonnet 5.5 via Claude Code | The client can retain a local conversation transcript for resume. Provider retention depends on the account and settings. |
| Codex GPT-6.2 Sol via the Codex client | Conversations can persist outside Reflection. Codex is unavailable for session-only chats. |

Each Reflection session uses one provider conversation. After a send, the provider stays fixed. Reopening a saved session continues the same conversation. If continuation fails, the session becomes writing only. **Session only** controls Reflection's local storage. Check the installed client's settings and current account terms before sending. The offline help card remains available.

## Contexts and their history

Each context has two views. **Summary & recent** holds a short overview you write, the last few dated changes and the background text. **Full history** lists every entry in time order. You can add an entry, correct one that was wrong, record that something **has changed since** (the earlier entry stays true for its time), confirm, disagree, archive or delete. One entry can belong to several contexts. Text from before this version shows as undated background and isn't given invented dates. An entry from a chat has a date only if your words give one: “I feel calm” is today, “I felt calm” has no date. Entries added by End session say so and link to the conversation. When you correct something in a chat (“it was August, not September”), End session proposes to correct the earlier entry. It shows you which one, keeps the old wording under **What changed**, and leaves both entries if it isn't clear which you mean. Similar entries from different days can be grouped into a longer-lived note, which you can rename, confirm, disagree with or delete. An overview written by the sub-agent is labelled and never replaces yours.

### Contexts that are found by themselves

A new profile starts with ten broad contexts such as Family, Education and Career. If you already have contexts, **Set up automatic background** on the Contexts page asks where each belongs. Nothing is guessed, and what you leave as it is keeps working by hand. You can put contexts inside others and describe what belongs in them.

With **Automatic: found among all your contexts** the sub-agent looks for fitting contexts for each message. It reads your message and the names and descriptions of contexts, never a note, and you review that first. You still review what the main agent gets. **Look further back and in more contexts** allows more for one topic. For each context you choose:

- **Automatically**: it can be found.
- **Only when I select it**: nobody looks there unless you pick it.
- **Never automatically, and keep its notes out**: it is never used. A note in it stays out even when it is also in another context.

**Who is who, and open questions** on a context's page asks who a name in your notes is, whether two notes tell of the same occasion, and where an unfiled entry belongs. Two people with the same name stay apart, and you can undo a decision.

When a context has grown large, **End session** may offer to look at how it is organized. You read what the sub-agent would get, then its proposal, and untick notes that should stay. **Keep current structure and save** changes nothing. Undo takes a split back.

**Suggest and use connections between contexts** in Settings is off until you turn it on. End session may then suggest that one context matters for another in a certain situation. It is used only after you agree, and you can limit or stop it.

## Mental State

**Explore → Mental State** is a private timeline of how you feel. A check-in takes a few seconds: pick one or more feelings and, if you like, add a strength, your words, energy, hope, distress, what helped or a safety concern. Opposite feelings on one day are both kept. Days without an entry stay blank. You can backdate, edit and delete entries and view a day, week, month or any range up to a year. There are no scores, streaks or diagnoses.

Check-ins work offline and no agent sees them. Two switches under **From your sessions** are off until you turn them on: adding the feeling you chose for a session, and letting the sub-agent look for feelings you stated outright when a session ends. A feeling gets the time you gave (“by noon”, “this morning”), not the time you wrote about it. If you gave no time, it is kept **Without a date** below the timeline, where you can add one. Whatever it isn't sure about, and every safety concern, waits for you to confirm or delete it. If you turn on sharing there, up to three entries from the last seven days are offered when you ask about your mental state or tick them in the **Context** menu, and you review them every time. Safety concerns are never included. Ordinary exports leave the timeline out. **Export Mental State…** writes it to a separate file. Backups include it. Under **My plan for hard moments** you can write what helps and whom to reach, which then shows with Help. Nobody monitors entries, and the app can't reliably detect an emergency.

## Yapping mode

Some sessions are just for fun: you talk about educational, political or historical topics with the model, in a debate, learning or exploring way. Before the first message of a new session, choose **Mode: Formal** (a reflection session, as before) or **Mode: Yapping**, next to Storage. On the phone this choice is at the top of a new session on Talk. The mode is fixed once you send the first message, and every session from before modes existed is Formal.

In a yapping session:
- You don't pick a feeling. Under **Session options**, choose a **style** instead of a reflection approach:
  - **Debate**: it takes a side and argues it, and pushes back on yours.
  - **Learn**: it explains clearly, with examples, and checks you've got it.
  - **Explore** (the default): it follows your curiosity and connects ideas.

  You can change the style and depth during the session.
- Add contexts under **Context** if you want background. They're sent as reference only and never changed. Goals aren't sent.
- The model gets a short guide on laying out answers (the direct answer first, short paragraphs, one per person, book or period, accurate and fair on contested topics) plus the style and depth, and nothing about the app's workflow. In Debate it argues a side and says that it's arguing.
- Replies come from the main agent at the intensity set for it. A yapping turn is just you and the main agent talking: the model gets the same short guide, style and depth, and is asked to list its sources at the end, and the request is your message as you wrote it, after any contexts you selected and earlier conversation the model hasn't seen, never your goals. The model may search the web to answer, and its answer is plain text; links are moved to a Sources list at the end. You review it before the first send, and again whenever it would include something new.
- Messages aren't routed and the sub-agent never sees them, so nothing goes to Dot and no goal changes are suggested, even if the remote answer tries to suggest some.
- The safety rules are the same as in formal sessions: the help card for danger cues, and no diagnosis or medication advice.
- **Close session** writes nothing: no summary, no commit, and no changes to contexts or goals, so there's nothing to undo. The transcript stays saved (unless the session is session-only), and **Continue session** reopens it.

## Ending and continuing a session

**End session** pauses the session and shows what the sub-agent would read. Nothing is sent until you choose **Send and save the results**. There are up to three jobs, and you can turn each one off:

- **Summary**: the new part of the conversation and your open goals. It returns a detailed summary, a note on each goal it concerned and the milestones you said are done.
- **New entries**: your own messages and the names of the selected contexts. It returns dated entries, each with the exact words they come from. The app drops an entry when those words aren't in your message. A reading of what you said, rather than your own statement, is marked **not confirmed**.
- **Feelings**, only when you turned that on in Mental State: your messages that mention how you feel.

If a new entry resembles earlier ones, or a context could get a fresh overview, a second review shows exactly which earlier entries would be read. You can skip it. The app then saves everything in one step, or nothing.

The Session summary page lists what was added and from which jobs. **Undo what was added** takes it back, except entries you changed since. Your own context text is never edited. Suggestion cards you didn't confirm in the chat are left out. If a job fails, the others are kept: try again, or save without it. You can always **Write summary myself** or **End without a summary**, also without any agent. A session-only chat asks once more, **Save to this device** or **Don't save**, because your contexts are on this device.

The sub-agent can miss something or overstate it, so read the entries on the summary page. How well real providers do this hasn't been measured. See [what was measured](docs/research/personal_model_measurements.md).

The session isn't closed for good: open it again and choose **Continue session** to keep talking. In a session with AI replies the same Claude or Codex conversation continues. The next **End session** covers only what came after the last one, and its summary is added after the earlier summary. If no context is selected, End session writes only the summary, and names none of your contexts or goals to the sub-agent. You can tick contexts on the review page if you want entries added.

For ordinary formal replies the app uses recent turns, excerpts of selected contexts and linked goals, or the pinned goal when no context is selected. Request matching can use the wider catalog. Earlier reviewed memories are still available under Settings → Privacy & storage and no longer enter prompts.

In the composer, **Enter** sends. **Shift+Enter** or **Ctrl+Shift+Enter** starts a new line.

## Asking for changes in the chat

You can ask for changes to your goals in your own words:

| You say, for example | The app offers |
| --- | --- |
| “I booked the exam!” | Mark the milestone **Book the exam** as met. |
| “The mock test isn't actually done” | Mark that milestone as not done. |
| “Change my running goal to a 10k” | A goal change: new title, outcome or milestones, shown against the goal as it is now. |
| “Add a milestone to the exam goal: review chapter 4” / “Remove the shoes milestone” / “Rename the booking milestone to ‘Book the June exam’” | The milestone change. |
| “Add a new goal: learn to swim this summer” | A new goal with milestones, linked to the session's contexts. |
| “Pause / resume / close the reading goal” | The status change. |
| “Mark the exam goal as complete” | Completing it; the card can't be applied while milestones are open. |
| “Delete the reading goal” | Deleting it, after a second confirmation that says what goes with it. |
| “Note on my running goal: ran 3 km” | A dated note. |
| “Add to my Study context that the exam moved to June” | A context addition, saved when you choose **Add to context**. |
| “I'm exhausted, put a rest day on my calendar for Friday” / “Send this to Dot: …” | A message for Dot, shown on a card for you to send (see Send to Dot below). |

Goal and context proposals wait for confirmation. A missing requested change can produce a notice. A message for Dot is a separate action. On the PC it waits for your click. For a message from the phone it is sent immediately when Slack is configured.

### How a message is handled

Formal sessions use three steps. Yapping skips routing.

1. **Route.** A quick check on this computer skips messages that don't mention a goal, milestone, note or context, the name of one of your goals or milestones, or Dot, a schedule, calendar or reminder: they get a normal answer with no extra step. For the rest, the sub-agent reads the message and the names of the goals in view, with your permission, and decides what it needs besides an answer: **Dot** (something to pass to Dot) and/or **goals** (a change to your goals, milestones, notes or contexts). It has to quote the words in your message that ask for it, and the app checks the quote is really yours, so “my calendar is a mess” doesn't count. Clear commands such as “send this to Dot”, “put … on my calendar” or “pause my running goal” always count; without a sub-agent, and in turns from the phone, only those count.
2. **Ask.** The main agent returns `answer`, `dot` and `proposals`. The app matches changes to known labels such as G1, M1 and C1.
3. **Split.** The app displays the answer and turns valid changes into cards. A remote answer can suggest limited changes on its own. Dot delivery and destructive goal requests require routing. If the message for Dot is missing, the app can send the quoted request instead.

The sub-agent's routing hasn't been measured with real providers. The fixed rules alone found 23 of 32 tuning phrasings, 15 of 20 held-out phrasings and 12 of 14 messages about Dot, with no false positives on plain talk. What they miss is mostly reports such as “I bought the shoes”, where the main agent can still suggest the milestone itself. Run `tools\eval_requests.py` to repeat this, and add `--sub claude-sonnet-5-5` to test a real sub-agent with the same made-up messages.

## Voice dictation

Click the microphone button (**Dictate**) next to **Write without a reply** and speak. A bar shows **● Recording** with a timer; click the button again (it shows a stop square: **Stop dictation**) when you're done, or **Cancel** to throw the recording away and keep your draft as it was. The words are added to your draft at the cursor, and anything you type meanwhile is kept. Dictation never sends anything: edit the text, then press **Send** as usual, and it follows the same privacy path as typed text.

Speech is recognised on this computer by Whisper (faster-whisper), a dedicated speech recognizer. Audio stays in memory, the microphone is released the moment you stop or cancel, the recording is discarded right after transcription, and neither audio nor text is logged. A recording stops by itself after five minutes.

**Setup (once):** Settings → Dictation → **Download speech model**. This downloads the multilingual Whisper *small* model, about 485 MB, from Hugging Face into the app's data folder. After that dictation works offline. Setting the language under **Language** makes it faster (about 2 s for 7 s of speech, against 3.7 s with automatic detection, measured on this computer). It runs on the CPU by default. **GPU** is an option when NVIDIA's CUDA libraries are installed, and falls back to the CPU if they aren't. Pick a microphone under **Microphone** (**System default** until you choose). The choice is remembered by name; if that microphone is unplugged, the app says so before recording and you can pick another.

**Check it yourself on Windows:** choose your microphone in Settings → Dictation. Type “Today I felt ” in the message box, click the microphone button, say “calmer than yesterday”, and click it again to stop. The words appear after “felt”. Edit them, and confirm that nothing appears in the conversation and no reply starts until you press **Send**.

## Send to Dot

Dot is your scheduling assistant in Slack. Ask for it in the middle of a chat, in your own words and alongside anything else you're saying: “I'm wiped out this week, put a rest day on my calendar for Friday”, “remind me to call the dentist tomorrow at 9”, or “send this to Dot: Hello Dot”. You get the normal answer to everything you said, and a card with the message for Dot. **Send to Dot** on the card posts it to your DM with Dot. A request from the phone is posted straight away.

How it works: the app finds the request for Dot (step 1 above). The main agent writes its answer and, separately, the message for Dot, in the user's voice with only what Dot needs: what, when, how long. The app splits the two, shows the answer, and posts exactly the Dot part, as you, to your Slack DM with Dot: never the conversation, contexts, goals or notes. A **Message for Dot** card under the answer shows that text and how the send went. Reflection doesn't read Slack.

**Known issue (2026-12-07):** Dot doesn't act on messages the app posts. A message posted through Slack's API reaches Dot's DM (or a channel, where a test @mention also arrived) and shows as written by you, but Slack marks it as sent by an app, and Dot ignores app-posted messages: it only starts a turn for messages you type. So **Sent to Dot** means Slack delivered it, not that Dot acted on it. Until Dot accepts messages from your Reflection Slack app (a change in Dot's own backend: allow messages from your user ID posted through that app), use **Copy and open Slack** on the card and paste the message yourself.

Each message for Dot is sent once: a sent card can't be sent again, and a second click while it is on its way is ignored. The card shows one of:
- **Sent**: Slack confirmed the message in your DM with Dot.
- **Not sent**: Slack refused or couldn't be reached; **Try again** sends it.
- **Delivery unknown**: Slack didn't answer within 15 seconds. The message may or may not be there; open the conversation and check before sending again (**Send again…** asks you to confirm). Reflection never retries by itself.
- **Manual handoff**: automatic sending isn't allowed (for example the token lacks `chat:write`, or Dot doesn't accept messages). **Copy and open Slack** opens your DM with Dot in Slack Desktop with the text on the clipboard, and you paste and send it yourself. This is never labelled Sent.
- **Not set up**: before Send to Dot is set up, the card keeps the text. Set it up in Settings, then choose **Send to Dot** on the card, or **Edit…** or **Dismiss** it.

If the answer leaves out the message for Dot, your own words that asked for it are sent instead, and the card says so.

**Why a user token:** only you can post into your DM with Dot. A bot token belongs to another app and would post into that app's own DM instead, so setup refuses `xoxb-` tokens.

**Setup (once, about five minutes):**
1. Go to https://api.slack.com/apps → **Create New App** → **From scratch**, name it (for example “Reflection sender”) and pick your workspace.
2. **OAuth & Permissions** → **User Token Scopes** (not Bot Token Scopes) → add `chat:write`, `im:write` and `users:read`.
3. **Install to Workspace** (your workspace may need an admin to approve it) and copy the **User OAuth Token**, which starts with `xoxp-`.
4. In Reflection, open Settings → Connections → **Send to Dot** and paste the token. Replace the suggested name with Dot's Slack name or paste Dot's member ID from the profile menu. Choose **Check and save**.
5. The section then shows what was verified: Dot's member ID, your DM's ID (it starts with D), the workspace and the account you'll send as. Sends go to that saved DM ID, so they don't depend on the display name. The token is stored in Windows Credential Manager (as `Reflection:slack-user-token`), never in the app's database, exports or Git; **Remove** deletes it.

**Check it yourself:** in a chat, send “Send this to Dot: Hello Dot”. The answer appears, and under it a **Message for Dot** card shows the text that was sent and **Sent to Dot**. Choose **Open in Slack** (or open your DM with Dot in Slack Desktop) and confirm that one message from you is there, and nowhere else.

## Phone access

Use Reflection from the phone app (`android-app/`) while everything stays on this computer. After logging in, the phone works on the PC's data:
- **Talk**: chat with the main agent (choose **Remote** under **Replies from**), with feeling, depth, reflection approach and contexts under **Session options**, **Rename session**, and **End session**. Goal-change cards under a reply work as on the PC: accept, dismiss or close them; a note can be edited before saving, and a new goal suggested without a context gets one here. Adjusting a goal change (**Adjust…**) and sending a message for Dot again stay on the PC; the phone shows where Dot's message stands.
- **Sessions**: your saved sessions by name. Open one to continue it on Talk, or start a **New session**.
- **Goals**: your active goals, Achievements and contexts. Tick a milestone to mark it met; when every milestone is met, the phone offers **Complete goal**. **New goal**, **Add milestone**, **Add note** (progress, note or setback), **New context** and **Edit** on a context save on the PC. If the context changed on the PC while you edited it, the phone says so and you edit it again.
- **Summary**: what End session saved, with **Undo changes to contexts and goals**, **Continue session** and **New session**.
- **Settings**: the PC's default reflection approach for new sessions and **Log out**. The local model shown there no longer exists on the PC.

**End session** on the phone ends the session, and you finish it on the PC: the review of what the sub-agent reads is shown only there. The phone keeps nothing: the login and everything it fetched are kept in memory only, and are gone when the app closes.

On the PC, open Settings → Connections → **Phone access**. Enter a username and password of at least 8 characters twice, then choose **Create account** and **Start phone server**. The section shows the address to enter on the phone. Windows may ask the first time whether to allow Reflection on private networks. **Stop phone server** and closing the app log every phone out.

**On the phone:** the app opens on the login screen. Enter that address, the username and the password, then **Log in**. **Log out** is on the Settings tab.

Good to know:
- Only someone with the password can connect. Five wrong passwords from one address, or 30 in total, block logins for 10 minutes. A login lasts 12 hours, or until you stop the server or change the password.
- The password is stored as a salted PBKDF2 hash in Windows Credential Manager (`Reflection:phone_account`), never in the database, exports or backups.
- The connection is plain HTTP, so use it on your own Wi-Fi. From elsewhere, put the PC and the phone on an encrypted private network such as [Tailscale](https://tailscale.com) and use the PC's Tailscale address. Don't forward the port on your router.
- The phone sees saved sessions only; session-only chats stay on the PC.
- **Remote models from the phone.** Under Session options → **Replies from**, choose **Remote** (the main agent, once confirmed on the PC under Settings → AI agents). The installed phone app still offers **Local model on your PC**, and starts new sessions with it. A message sent that way is refused with an explanation, nothing is saved or sent, and it is never passed on to the main agent instead. For a remote turn, the PC builds the request without a sub-agent, because the phone can't show that review: it uses short excerpts of every selected context. When it needs your review (the first send, or when it would include something new), the request appears on the phone: leave out any context, goal or earlier-conversation block, then **Send** or **Cancel**. Cancel returns the message to the composer, and nothing is sent. Then the PC sends the request to Claude or Codex and the reply appears as usual. The PC window doesn't open its own review for requests from the phone.
- The PC handles direct deletion, goal adjustment, credentials, file operations, backup and restore. **Chat cards are an exception.** The phone can confirm a goal deletion or accept a change that removes milestones. See [Android differences](android-app/README.md#not-on-the-phone-yet) and the [open policy issue](docs/feature_parity.md#destructive-cards).
- When the phone talks in a session, the PC window switches to that session, so both show the same chat. One reply is prepared at a time across the PC and the phone.

**Check it yourself:** start the phone server, log in from the phone on the same Wi-Fi, open a session on the Sessions tab, choose **Remote** under **Replies from**, send a message on Talk and wait for the reply. The PC window shows the same turns. Then **End session** on the phone and finish the review on the PC. The summary then appears on the Summary tab. Tick a milestone on Goals, and the PC's progress panel shows it.

## Patterns

**Explore → Patterns** holds what keeps happening in your life. Each pattern shows how often it happened out of the comparable occasions, what it gave you, what it cost you and what isn't known. You can write down a pattern from your own notes without an agent.

Three switches under **Settings → AI agents** are off until you turn them on:

- **A pattern review after End session.** Your session is saved first. The summary page then offers to look for what repeats across your contexts for automatic use. You read every request before it is sent, a second reading looks for what speaks against each finding, and you decide about each one. You can stop and go on later. **Undo what was added** takes the accepted ones back too, except those you changed since.
- **One fitting pattern in a chat.** Only patterns you allowed one by one, in the exact text you approved, and only with automatic background. The text appears in the request, where you can remove it. If you correct a note it rests on, it is withdrawn at once.
- **Investigations.** Ask a question such as “What tends to help when I'm stuck?”. The app compares occasions with you, step by step, and says so when there is too little to compare. Nothing of the finding is saved until you decide; an answer you choose to save as a note stays.

A pattern isn't a diagnosis, and a score only orders the page. Deleting a pattern keeps your notes. Deleting a note removes what rested on it alone. How good the findings of real providers are hasn't been measured.

## Experiments

**Explore → Experiments** is a notebook for trying something small. Write down a question and what you will try, note what happened each time, and decide yourself what it means. It works without an agent. The page counts only occasions you recorded. A total you report from memory stands beside them.

- **Finishing.** Write what you think, or nothing. A summary is optional: write your own, or let the sub-agent draft one after you read the request and take out what you don't want to share. Only a summary you save is kept.
- **Following up.** Carry on with one thing changed, compare two experiments and group them under one question. What you want to remember becomes a discovery in your own words.
- **From a chat.** **More writing actions** starts an experiment or attaches a message to one. After opening Experiments or Patterns from a chat you can bring one text back for your next message.
- **From a pattern or a goal.** Both can start an experiment. One recorded occasion can become a note for a pattern when you approve its exact text.

Under **Settings → AI agents** three switches are off until you turn them on: an occasional suggestion, results you allowed in chats, and suggestions in replies. An experiment in a session-only chat stays in memory until you choose **Save to this device**.

## Second Take

Open **Explore → Practice**, choose **Practice this…** from the chat's writing actions, or ask to practice a specific conversation. Set a situation, objective and difficulty. Use a local starter or review a request to the main agent. Pause for a hint, rewind to a decision, compare attempts or try the other person's role. **Talk to a version of me** uses excerpts you choose or examples you write. A simulated response is one possibility.

**Finish practice** lets you write or review a short takeaway. If you came from chat, **Return with my takeaway** restores the draft and puts a removable **Practice only** note beside it. **Ask with takeaway** opens a temporary question field. Reflection keeps the exercise and that exchange in memory. Reviewed requests go to the selected provider, whose account terms govern retention.

Occasional practice invitations are off by default. Under **Settings → AI agents**, enable **Suggest Second Take occasionally** and **Let replies suggest what to do next** to allow them. Practice and experiment offers share their frequency limits. [Second Take implementation plan](docs/blueprint/second%20take%20plan.md)

## Contexts, goals and Achievements

- **Contexts** are short documents about parts of your life, such as Study, Work or Family, in your own words. Pick one or more for a session from **Context (n)** above the composer; they appear as tags you can remove with ✕. A chat works fine with none. Manage them under **Contexts** in the right panel.
- **Context updates.** New entries are added when you end a session (see above), or straight away when you ask for it in the chat.
- **Goals** belong to one or more contexts and are stored once, so every context shows the same progress. Each goal has milestones with an observable way to tell they're done, optional dated notes (note, progress or setback), and is active until completed. Progress is counted from milestones you confirm, for example **2 of 4 milestones met**. In a chat the main agent can suggest a new goal (**Accept**, **Adjust**, **Dismiss**), a change to an existing goal, a met milestone (**Confirm**, **Not yet**) or a note; nothing is saved until you accept. Setbacks are notes; a met milestone only reopens when you untick it yourself.
- **Changing a goal in chat.** Ask, for example, to turn a 5k goal into a 10k. The suggestion shows each change against the goal as it is now: a new title or outcome, and milestones to add, reword or remove. Choose **Accept change**, **Adjust…** to edit it first, or **Dismiss**. A reworded milestone keeps its met or open status. If a milestone it names was removed since, or the goal was completed, it can't be applied. You can always edit a goal yourself on the Goals page.
- **Achievements.** When every milestone of a goal is met, the app offers to complete it. Completed goals move to **Achievements** in the right panel, with their completion date, milestones, notes and contexts, and leave the active list and reply context.
- **Deleting.** Deleting a context removes its text from this computer. Goals linked to it keep their milestones and notes but lose the link, and sessions stop including it. A context that is an active goal's only context can't be deleted until the goal is linked to another one. Deleting can't take back anything already sent to a provider. Deleting a chat leaves context changes, goals and milestone updates you approved from it in place.

The app supports self-guided reflection and planning. For diagnosis or medication questions it can help you write down observations or questions to discuss with a qualified clinician. If you indicate immediate danger, the app offers brief, locally available guidance to seek immediate human help. You control whether to contact anyone.

## Current scope

The 0.2 milestone is in progress. AI replies from agents you choose, reusable contexts with a history, Mental State check-ins, goals, summaries, undo and companion phone access are implemented. [Schedule Maxing remains deferred](docs/roadmap.md). The Slack integration is separate.

The guided reflection approaches are **Talk it through** (person-centered, the default), **Examine a thought** (CBT-informed), **Reconnect with what matters** (ACT-informed), **Find a next step** (solution-focused), **Try a small activity** (behavioral activation), **Think through a change** (motivational interviewing), **Explore your story** (narrative), **Practice a skill** (DBT-informed skills), **Explore meaning and choices** (existential) and **Notice recurring patterns** (psychodynamic-informed). They shape the kind of questions you're asked. They are not therapy, and any exercise stays optional.

## Running the app

For a source checkout, follow [local setup](docs/development.md#local-setup) first. Use a synthetic profile for development.

1. For AI replies, sign in once to Claude Code (`claude`) or to the Codex app. Without either you can still write, check in and end sessions by hand.
2. Start `dist\Reflection.exe`, or run `.venv\Scripts\python -m app` from source.
3. Data is stored in `%LOCALAPPDATA%\Reflection\reflection.db`. Settings → Privacy & storage has export, backup and restore. To delete a chat, right-click it in the session list.
4. Choose the default reflection approach in **Settings → Sessions**. New sessions start with it, and a resumed session keeps the approach it was saved with. To change it for one session, open **Session options → Reflection approach**. The change applies from your next message. A reply that is already being prepared keeps the approach it started with.
5. Choose a main agent, and a sub-agent if you want one, in **Settings → AI agents**. It shows whether each one is available and why not, and **Test connection** tries it with a made-up message.

## Development workflow

We built the Windows app with Python, Tk/ttk and SQLite, then connected an Expo and React Native client through the PC's HTTP API. The PC handles storage, model calls and shared rules. For example, marking a milestone complete on Android uses the same logic as clicking it on the desktop.

1. **Build on desktop first.** Try the feature with synthetic data, refine the interaction and run [focused checks](docs/development.md) for the behavior that changed. Reuse passing results until the relevant code or inputs change.
2. **Keep existing phones working.** When shared behavior changes, check the affected API path against the existing client and record any Android gap in the [feature ledger](docs/feature_parity.md).
3. **Sync at an approved milestone.** Port the settled features together, adapt them for touch and [verify the desktop and Android builds together](docs/mobile_app_synchornization.md). Record which versions worked and any remaining gaps.

We use AI coding assistants for implementation, debugging and UI review. The [project instructions](AGENTS.md) and [local skills](docs/README.md#project-local-skills) keep those tasks scoped. Milestone approval stays with the developer.

**Current status.** Both apps exist. The phone API does not automatically check build compatibility, and we have yet to record the first verified release pair.
