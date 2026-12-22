# Objective tracking and waypoint checks

22 December 2026 · Project Lightkeeper QA · -AA

**The optional journal now sends one active objective.** The next missing evidence is a marker on the correct live placement. The separate companion panel can guide one trial. A successful panel test does not establish that the game displayed a marker.

## Where the evidence stops

| Path | Verified scope | Remaining question |
| --- | --- | --- |
| [Official main](https://github.com/KIexster/Project-Lightkeeper/tree/b9bf053e418efd409389c5855d32851868adeadd) and [fork main](https://github.com/omegamalkior/Project-Lightkeeper/tree/61e2f96ab13d53a2cde6de405530d3a49ccd27b9) | Official map travel and NPC creation affect marker lifetimes. Neither main supplies the ordered snapshot consumer tested below. | Does the client acquire a real active objective and destination during ordinary play? |
| [Journal experiment](https://github.com/omegamalkior/Project-Lightkeeper/blob/bb9f0beac1e6478f4ae9fd73f37cc9fc4d2f1bca/server/ikora_journal.py#L106-L126) | The optional path now supplies one unfinished objective. This supersedes the earlier empty node map. A completion request alone does not advance the quest. | Confirm that the journal and HUD select the same live placement on entry and reconnect. |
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

## Placement freshness check

Using the [checklist resolver](https://github.com/omegamalkior/Project-Lightkeeper/blob/6d8af306e61c22ac24e593031f01d552cc6cf5fa/server/ikora_flow.py) and its [synthetic arrival fixture](https://github.com/omegamalkior/Project-Lightkeeper/blob/6d8af306e61c22ac24e593031f01d552cc6cf5fa/server/tests/test_ikora_flow.py), supply an active objective and change the placement table between calls.

| Input | Observed result |
| --- | --- |
| Matching scene and placement, then only a different scene with the same placement name | Resolved, then unavailable |
| Matching placement moves from X = 0 to X = 42 | Resolved to X = 42 |
| Mark the objective finished and supply either position | Neither position resolved |
| With the objective active, deliver the X = 0 snapshot after X = 42 | Returned X = 0 again |

The resolver consumes the snapshot it receives. The caller must discard older updates and separate local markers from off-map guidance. In a combined test, leave and re-enter the scene, then deliver a delayed update from the earlier scene instance. Check that it cannot overwrite the current target. This isolated result does not establish an in-game defect.

## Test delayed deliveries · PL-1733

The [isolated validator](../tools/check_waypoint_order.py) adds ordering around the existing resolver. It changes no shared runtime code. Use Python 3.10+ with an existing trusted [mission-list checkout](https://github.com/omegamalkior/Project-Lightkeeper/tree/6d8af306e61c22ac24e593031f01d552cc6cf5fa) in `../mission-list`. Run from the checkout containing this note. Use isolated mode to avoid importing unrelated tools.

```sh
python -I -B tools/check_waypoint_order.py ../mission-list --unguarded
python -I -B tools/check_waypoint_order.py ../mission-list
python -I -B -m unittest discover -s ../mission-list/server/tests -p test_ikora_flow.py
```

The first command is the negative control. It deliberately fails 8 of 11 checks. The guarded run passed all 11, including all 720 permutations of six deliveries. Each intermediate marker was compared with the first maximum sequence for the current selection. All 27 resolver tests passed on the pinned checkout.

* Sequence 2 placed the marker at X = 42. A late sequence 1 at X = 0 used to move it back. The guard keeps 42.
* Switching objectives or re-entering a scene starts a fresh subscription. Capture that identity at registration. A delayed message from the retired subscription cannot update the replacement, even with a higher counter and the same placement.
* A new snapshot without the target clears the marker and advances the last accepted sequence. Late coordinates cannot restore it. A newer valid snapshot can.
* The resolver accepts complete snapshots without any sequence argument. For this validator, sequence numbers are nonnegative integers per subscription. Equal numbers are duplicate deliveries. The first accepted value wins, including a missing target. Validate that assumption against the producer before connecting it to live updates.

The check assumes serialized delivery and a trusted selection change. It cannot distinguish stale coordinates already bundled into a newly numbered snapshot. The world and HUD owners still need to verify the subscription boundary, source ordering and actual marker display together.

## Next acceptance test

1. **Resolve the correct target.** Use the active objective from the revised journal. Resolve the map and current placement. Test two actors sharing a label or template ID. Never guess by label, proximity or the order of localized text.
2. **Switch only when permitted.** With two eligible objectives A and B, track A, select B, then deliver a late update for A. Only B should remain. Repeat when story rules lock selection. A rejected switch or untrack must preserve the original selection.
3. **Advance and travel.** Move B, advance it, replay the previous step, then change maps. Keep only the current target. An off-map target should offer destination guidance without a local distance. When a target is unavailable, suppress its old position and recheck when it appears.
4. **Reload and clean up.** Reopen the same character with B active and verify the selection after a fresh location arrives. Complete B and reload again. Repeat with abandonment and with manual untracking. Neither late events nor duplicates should bring back a cleared marker. Untracking alone must not cancel the quest.

These are proposed acceptance criteria. For an in-game pass, observe the journal selection, map target and HUD together from acceptance through cleanup on a disposable character. Record the build and first mismatch. No client-side pass is claimed here.
