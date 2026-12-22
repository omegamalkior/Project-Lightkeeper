# Objective tracking and waypoint checks

22 December 2026 · Project Lightkeeper QA · -AA

**First missing link:** the optional journal can remember an accepted quest, but it supplies no active objective from which to select a destination. The separate companion panel can guide one trial. A successful panel test does not establish that the game displayed a marker.

## Where the evidence stops

| Path | Verified scope | Remaining question |
| --- | --- | --- |
| [Official main](https://github.com/KIexster/Project-Lightkeeper/tree/208db897f32fa5325d8a5ac6bc63b1ec482a87df) and [fork main](https://github.com/omegamalkior/Project-Lightkeeper/tree/7c415f891d9438bea9a546201b04fc92b9ff08aa) | The server source matches across these two snapshots. The fork adds CI and tests. I found no general quest selector or objective-to-marker update path in either server. | Does the client acquire a real active objective and destination during ordinary play? |
| [Journal experiment](https://github.com/omegamalkior/Project-Lightkeeper/blob/2805b909474ea3b5a3fd4e2285724ec28a8f08d9/server/ikora_journal.py#L27-L90) | The opt-in path stores admission per character. Its initial node map is empty. A completion request alone does not advance the quest. | Verify the first active node with the mission owner. Confirm that the journal actually displays it. |
| [Companion panel](https://github.com/omegamalkior/Project-Lightkeeper/blob/2805b909474ea3b5a3fd4e2285724ec28a8f08d9/server/walk.py#L39-L71) | One preselected mission uses step positions, distance text and offsets. Disposable checks exercise the actual Python prompt and progression rules. | No native HUD, unrestricted quest switching, multi-map travel or moving target was exercised. |
| [Checkpoint experiment](https://github.com/omegamalkior/Project-Lightkeeper/blob/54d04fb1986093b1847175d52825f85151b26b0b/server/progress/checkpoint.py) | Checks objective progress and location against a supplied definition. | The most recently saved mission can differ from the one the player chose to track. |

## Reproduce the two panel findings

Use Python 3.10 or newer and a trusted checkout of the [trial revision](https://github.com/omegamalkior/Project-Lightkeeper/tree/2805b909474ea3b5a3fd4e2285724ec28a8f08d9). The two tested modules are unchanged from [the earlier trial](https://github.com/omegamalkior/Project-Lightkeeper/tree/e712fdd8d2c1008f261a04c2acf9b4ada795dee9). Run from the branch containing this note. The argument points to the separate trial checkout.

```sh
python -I tools/check_waypoint_trial.py ../trial
python -I tools/check_waypoint_trial.py ../trial --strict
```

The [check](../tools/check_waypoint_trial.py) imports only the trial's mission and walk modules from that checkout. It supplies fabricated points, an in-memory store, a temporary directory and a stand-in for scene changes. It starts no server or game. Five synthetic steps exercise target selection, including two placements with the same label and two consecutive steps at one position.

* **Reach differs in two places.** On steps 2 and 3, a range of 3 becomes 1.65 in the [panel](https://github.com/omegamalkior/Project-Lightkeeper/blob/2805b909474ea3b5a3fd4e2285724ec28a8f08d9/server/walk.py#L49-L58). The [direct interaction check](https://github.com/omegamalkior/Project-Lightkeeper/blob/2805b909474ea3b5a3fd4e2285724ec28a8f08d9/server/mission.py#L221-L238) still uses 3. At distances 2 and 3 the panel offered no action, yet the direct method advanced. The ordinary panel requires an offered action. No accidental player advance was observed. Use one reach rule for prompts, interaction and validation of newly saved positions. Retain an explicit compatibility decision for older checkpoints.
* **A scene change can leave an old distance.** After a simulated notification for a different scene, the previous prompt remained identical. The [trial](https://github.com/omegamalkior/Project-Lightkeeper/blob/2805b909474ea3b5a3fd4e2285724ec28a8f08d9/server/mission.py#L178-L184) only targets one map. This is a boundary case for future travel support. Clear local distance and interaction eligibility on departure. Restore them only after a matching scene, current placement and fresh position arrive.

On Python 3.12 the diagnostic run exited 0 with three gap reports, one per affected step and one for the scene change. Strict mode exited 1 as expected. Unexpected assertion failures stop either run. The test also confirmed that a duplicate advance was rejected, the distance changed with movement, a reloaded checkpoint required a fresh position, progress stayed separate between characters, and a completed trial no longer showed a distance.

## Next acceptance test

1. **Resolve the correct target.** Obtain the active mission instance and objective from the mission owner. Resolve the map and exact placement. Test two actors sharing a label or template ID. Never guess by label, proximity or the order of localized text.
2. **Switch only when permitted.** With two eligible objectives A and B, track A, select B, then deliver a late update for A. Only B should remain. Repeat when story rules lock selection. A rejected switch or untrack must preserve the original selection.
3. **Advance and travel.** Move B, advance it, replay the previous step, then change maps. Keep only the current target. An off-map target should offer destination guidance without a local distance. When a target is unavailable, suppress its old position and recheck when it appears.
4. **Reload and clean up.** Reopen the same character with B active and verify the selection after a fresh location arrives. Complete B and reload again. Repeat with abandonment and with manual untracking. Neither late events nor duplicates should bring back a cleared marker. Untracking alone must not cancel the quest.

These are proposed acceptance criteria. For an in-game pass, observe the journal selection, map target and HUD together from acceptance through cleanup on a disposable character. Record the build and first mismatch. No client-side pass is claimed here.
