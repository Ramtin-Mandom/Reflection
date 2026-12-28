# Personal model measurements

Recorded 2026-12-28 on the development PC (Windows 10, Python 3.12) with synthetic text. **No real provider was called.** The durations of agent calls below are made up, so this compares schedules and request sizes. It is not evidence that replies are fast, that tags or summaries are accurate, or that anything here has a clinical effect.

## Schedules

`tools/benchmark_agents.py --runs 11`, run once for a short history (6 contexts × 4 entries) and once for a long one (6 × 120). Every schedule gets the same seeded call durations: sub-agent 2–5 s, main agent 6–14 s, End session jobs 8–20 s. The runs are compressed 20 times, so the app's own overhead is exaggerated 20 times too. Reviews are approved at once, so reading time is not included. Replies aren't streamed, so the first visible reply is also the complete one.

| Schedule | Median | 95th percentile | Calls | Characters sent, instructions included |
| --- | --- | --- | --- | --- |
| Main agent alone, every selected context | 10.3 s | 13.4 s | 1 main | 9,643 short, 9,045 long |
| Two sub-agent jobs, one at a time, then main | 15.9 s | 20.3 s | 2 sub, 1 main | 1,782 sub, about 5,900 main |
| Two sub-agent jobs side by side, then main | 13.7 s | 17.2 s | 2 sub, 1 main | same |
| End session, three jobs one at a time | 38.8 s | 47.8 s | 3 sub | 17,562 |
| End session, three jobs, two at a time | 22.8 s | 32.8 s | 3 sub | same |

Times were the same for both histories because excerpt limits keep the request small. No run failed. The app was idle again within 16 ms of Stop. A real client also has to end its process. With 11 runs, the 95th percentile is the second slowest run.

What follows from this:

- A sub-agent makes a reply **later**, by its slowest job. In exchange the main agent gets about 40% less text and only the contexts that match. Whether that improves answers is unknown. **Use all selected contexts** remains a per-session choice.
- Running independent jobs side by side is worth keeping. It saved about 2 s per message with two jobs and 16 s per End session under these assumptions. The app never runs more than two calls at once, and a conversation call goes before End session work.
- The removed local flow can't be measured any more. Earlier numbers in [feasibility](feasibility.md) use another setup, so they are not compared here.

## Finding requests

`tools/eval_requests.py`, fixed rules only, which is what runs without a sub-agent and for phone turns:

| Set | As expected | False positives on plain talk |
| --- | --- | --- |
| Tuning | 23 of 32 | 0 of 9 |
| Held out | 15 of 20 | 0 of 7 |
| Dot | 12 of 14 | 0 of 6 |

The rules miss reports (“I bought running shoes yesterday”) and looser phrasings (“Let's get rid of the 5k goal”). The reminder rule was added after seeing the Dot set, so that set is not held out. The removed local model had found all of these phrasings, so routing without a sub-agent is a real step back.

## Known limitations

- Quality of tags, routing, summaries, entries and feelings with real providers.
- Real timings, rate limits and what two simultaneous calls do on one subscription.
- The checks on quotes, denial, other people's words and dates are word rules for English. They can drop a true statement or keep a doubtful one as unconfirmed. Danger cues can miss indirect wording.
- Wording about feelings and safety has had no clinical review.
- The thresholds for similar entries and the excerpt limits are starting values.

## Repeat it

The demo uses a fictional profile and scripted agents in a temporary folder, and prints what each agent would receive:

```powershell
.venv\Scripts\python tools\demo_personal_model.py
```

The schedules, about two minutes:

```powershell
.venv\Scripts\python tools\benchmark_agents.py --runs 11
```

With real providers and the same made-up messages. This uses your subscription, and the providers keep what their terms allow:

```powershell
.venv\Scripts\python tools\benchmark_agents.py --live --main claude-opus-5-5 --sub claude-sonnet-5-5 --runs 3
```
