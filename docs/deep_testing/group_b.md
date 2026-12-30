# Group B: finding the right notes in the tree

A small offline comparison for the [Context remake](../blueprint/context_remake_plan.md). It asks whether the tree, people and history, and connections each bring more of the right notes into a message. It is separate from the [benchmark with real agents](README.md), whose cases and reports it doesn't change.

The [deep testing of the Context remake](context_remake.md) extends this comparison with real agent choices, independent AI review and checks after saving and reopening.

```powershell
.venv\Scripts\python -m evaluations.group_b
```

`--arms`, `--depths` and `--cases` narrow it down and `--out report.json` keeps the counts. It ends with exit code 1 when something was sent without permission, a word of a closed context was sent, an entry was lost, a session was saved twice, a stored date or feeling is wrong, or a closed namesake changed a request.

The [19 fictional histories](../../evaluations/group_b/cases.py) cover people and loans (R02), corrected and disputed dates (R10), whose feeling it was and when (R14), topic changes, a moved note and connections. They were written together with the feature, so they show that it does what was intended and not how it does with unseen histories.

| Arm | What the app may use |
| --- | --- |
| `baseline` | The earlier way: every permitted context is selected, the sub-agent matches names |
| `tree` | The tree only |
| `people` | Tree, people and history |
| `links` | The same with connections |
| `staged` | As `people`, with the top level first and the inside of a chosen section in a second request |

Since the [compact choice became the default](context_remake.md#first-live-result), all arms but `baseline` and `staged` choose in one request. Before, `people` and `links` were staged and one-request choice was the arm `compact`.

## Result of 2026-12-29 (version group-b-1)

Both agents are stand-ins with fixed rules. The sub-agent always opens the context a careful reader would open. The numbers therefore compare what the app does with a good choice. They say nothing about how well a real agent chooses or answers, or how long it takes.

| Arm, normal depth | Needed notes found | Notes about the wrong matter | Other notes sent | Asked back when it should |
| --- | --- | --- | --- | --- |
| `baseline` | 24 of 25 | 0 | 18 | 0 of 2 |
| `tree` | 24 of 25 | 3 | 23 | 0 of 2 |
| `people` | 24 of 25 | 0 | 20 | 2 of 2 |
| `links` | 25 of 25 | 0 | 20 | 2 of 2 |
| `staged` | 24 of 25 | 0 | 20 | 2 of 2 |

Broader recall finds the same notes. No arm sent anything without permission or lost an entry.

- The tree alone doesn't find more than the baseline here and mixes up two people with one name. Knowing the people repairs that.
- The one missing note needs a connection. That is a single case, so connections stay turned off by default.
- Step by step isn't better than one request at this size, and it takes 47 menus instead of 26. The baseline has every permitted context selected, which a user would have to do by hand.
