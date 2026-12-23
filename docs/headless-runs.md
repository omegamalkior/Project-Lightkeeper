# Reviewing isolated gameplay runs

Use [the offline report checker](../tools/check_headless_runs.py) to catch contradictory
summaries before comparing runs. It reads standard input and never starts or contacts a
client. An accepted summary still needs a reviewer to inspect the local evidence.
Keep reports, captures, logs, game files and paths private.

## Choose a Windows route

Select one `route` per report and use the same route for all clients. Every run
begins with a frame and update acceptance and ends with the client closed.

| Route | Observations between startup and closing |
| --- | --- |
| `fresh` | Character creation, Haven, movement, last observation in Haven |
| `returning` | Haven, movement, last observation in Haven |
| `prologue` | Introductory mission objective, character creation, Haven, movement, last observation in Haven |
| `campaign` (default) | Character selection, Haven, movement, playable campaign mission objective |

These routes measure different milestones. [The creator test](https://github.com/KIexster/Project-Lightkeeper/pull/30)
on Windows client 1.4.64158322 recorded a fresh character entering Haven and the
returning character going there directly. The [optional prologue](prologue.md)
comes before character creation. On December 23, 2026 the [quest notes](quests.md)
recorded that the post-Haven quest stopped at the launch screen for Unsheathed.
Keep the campaign check incomplete if that is the last observation.

## Establish one baseline

Confirm the exact loader, selected application, update and content set from independent
records. Assign that combination a unique label. Check that the selected files belong
to it. An archive checksum alone says nothing about which files the launcher selected.

Use a supported offline configuration with a disposable profile, a read-only source
and separate writes. Ensure the run is invisible and silent before startup. Stop at
the first missing prerequisite. If a run stalls, keep its last observation and leave
later events absent. Use one monotonic clock in milliseconds for all clients.

| Event | What the reviewer should see |
| --- | --- |
| frame | A usable image from a completed presentation. An attempted presentation or a window handle is insufficient. |
| updated | The matching local content has been accepted and the update screen has cleared. |
| selection | The character selector responds to an action. |
| creation | A fresh profile accepts a chosen appearance and name. Automatically receiving an unnamed character fails this check. |
| haven | A controllable character appears in Haven. |
| movement | A deliberate movement changes the character's position in the world. A moving camera alone is insufficient. |
| last_haven | The character is still in Haven after movement. Use the last confirmed moment before leaving or closing. |
| mission | The mission on the chosen route is entered and an objective responds to play. Completion, rewards and persistence are separate checks. |
| closed | The client and its own helper processes have exited cleanly. |

The following example is synthetic and illustrates the input only. Use `source`
`local-client` solely for reviewed observations from a real local run. Keep simulated
controls, CI results and reports from other machines separate.

```json
{
  "route": "campaign",
  "baseline": {
    "source": "fixture", "platform": "windows", "build": "example",
    "offline": true, "hidden": true,
    "silent": true, "disposable": true, "clean_exit": true,
    "frame": 1000, "updated": 4000, "selection": 7000, "haven": 11000,
    "movement": 13000, "mission": 22000, "closed": 30000,
    "profile": "p0", "overlay": "o0", "state": "s0", "log": "l0",
    "endpoint": null, "marker": "a", "observed": ["a"]
  }
}
```

## Compare concurrent clients

After closing the baseline, check measured CPU, memory, GPU and storage headroom.
Add `"headroom": true` only when the machine can sustain the additional load. Add a
`parallel` array of two or more fresh records in the same format. Move each character
while every client is in Haven. Repeat with a larger group only after reviewing the
previous run and its resource use.

Use short labels for independently verified storage locations and local endpoints.
Resolve aliases and shared writable directories before assigning labels. The same
resource must always have the same label. Use `null` only when no endpoint is used.
Choose a distinct, harmless in-game state change for each profile and record all
visible markers in `observed`. Each client should see only its own marker. Review
the logs separately for unintended shared writes or interference.

From the repository root in PowerShell, supply the independent build label and the
private summary. The example above should fail the source check.

```powershell
Get-Content -Raw $reportPath | py -3 -I tools/check_headless_runs.py $expectedBuild
py -3 -I tools/tests/test_headless_runs.py
```

The checker reports the first inconsistency and exits with code 1. A consistent
summary reports the concurrent count, excluding the preceding solo run. A solo
report by itself counts as one.

## Review other claims separately

* **Windows exploration.** Observe continuous control and a change of position
  relative to a landmark. [Fast travel](https://github.com/KIexster/Project-Lightkeeper/pull/35)
  can establish a transition but cannot establish that walking worked.
* **Windows combat.** In Jiangshi Metro or Red Sea Rift, record enemy appearance,
  movement and targeting separately from an incoming attack and its effect on the
  player. Check outgoing shots and resulting damage separately. The December 23
  reports cover [patrols](https://github.com/KIexster/Project-Lightkeeper/pull/45)
  and [selected fights](https://github.com/KIexster/Project-Lightkeeper/pull/47).
  Record location, client build and enemy type to preserve those limits.
* **Android UI.** Keep native device and emulator results separate. Record the
  initial screen, a visible Ghost and a minigame response to an action as three
  different observations. Stop before signing in. A Ghost image in the Windows
  launcher provides no evidence of interactive Android gameplay.
