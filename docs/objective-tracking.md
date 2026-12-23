# Objective tracking and waypoint checks

22 December 2026 · Project Lightkeeper QA · -AA
Updated 23 December 2026 · -A

**Both main branches lose a tracked quest when an unrelated quest finishes.** The selection check uses synthetic quest rows with the actual quest module. The earlier companion panel and ordered placement checks use separate experimental branches. None of these tests observes a native HUD.

## Reproduce the current selection issue

[Official](https://github.com/KIexster/Project-Lightkeeper/blob/e204c07f04abc6ee3e7a4fbe0425cce7f61b33b1/server/quests.py) and [personal](https://github.com/omegamalkior/Project-Lightkeeper/blob/b04fd3783de8dc4d135204a15b6352c7ddd6a967/server/quests.py) have the same quest source. Use Python 3.10 or newer. From this review branch, supply a trusted checkout with `server/quests.py`. The check substitutes an in-memory store and fabricated rows. It starts no server or client.

```sh
python -I -B tools/check_waypoint_selection.py ../official
python -I -B tools/check_waypoint_selection.py ../personal
```

Both pinned revisions fail the same five of eleven assertions and return exit code 1. The command returns 0 only when all assertions pass. This review branch supplies the tests. The production module is unchanged here.

| Synthetic input | Expected | Observed on both mains |
| --- | --- | --- |
| Select 702 out of 701, 702, 703. Finish 703. | Keep 702. | The saved selection disappears. |
| Reopen from the last saved snapshot after that finish. | Restore 702. | 701 is selected first. |
| Let 703 start a follow-up 704. | Keep 702. | 704 takes over. |
| Select 702 again and deliver a delayed request for finished 703. | Keep 702 without another save. | The request selects and saves 703. |
| Reopen an older snapshot that points at finished 703. | Choose an active quest. | The completed selection survives. |

[Completion](https://github.com/KIexster/Project-Lightkeeper/blob/e204c07f04abc6ee3e7a4fbe0425cce7f61b33b1/server/quests.py#L173-L183) removes the selected ID for every finished quest. [Selection](https://github.com/KIexster/Project-Lightkeeper/blob/e204c07f04abc6ee3e7a4fbe0425cce7f61b33b1/server/quests.py#L302-L305) also accepts a delayed choice after completion. Check the stored ID against completion history **and** active quests on entry, completion and selection. Compare IDs using the same text keys as the saved maps. An active repeat must remain selectable.

An isolated local correction passed all eleven cases on Python 3.10 and 3.13. The same sequence made four simulated saves instead of five by dropping the late choice. That measures work avoided in this fixture. Game speed and memory use remain unverified.

The current quest module advanced guidance from X = 12 to X = 42, ignored the previous step and stopped offering the old destination when the position was absent or the quest finished. The test records a request to travel without changing maps. It checks that a completed task is removed from quest data. It does not establish how the native HUD clears a marker or whether untracking persists across reloads.

## Companion panel on the separate trial branch

Use the [trial checkout](https://github.com/omegamalkior/Project-Lightkeeper/tree/0f23c607e415a3693ebeae420bc8db962f92c980) for the panel tests. The [journal](https://github.com/omegamalkior/Project-Lightkeeper/blob/0f23c607e415a3693ebeae420bc8db962f92c980/server/ikora_journal.py#L146-L151) defers to the existing quest handler when it is present. A panel reading cannot establish that the player saw the same target in the world.

```sh
python -I -B -m unittest discover -s tools -p test_waypoint_trial.py
python -I -B tools/check_waypoint_trial.py ../trial
python -I -B tools/check_waypoint_trial.py ../trial --strict
```

The [panel check](../tools/check_waypoint_trial.py) reads the trial's mission and walk modules. It uses five fabricated steps, a disposable store and a stand-in for scene changes. Each distance must be the only complete range on the expected target's row. A previous substring check accepted `12.0 away` when movement should have shown `2.0 away`. A duplicate range or a matching number beside a different target also fails now.

* **Reach differs on two steps.** On steps 2 and 3, the [panel](https://github.com/omegamalkior/Project-Lightkeeper/blob/0f23c607e415a3693ebeae420bc8db962f92c980/server/walk.py#L49-L58) reduces a radius of 3 to 1.65. The [interaction method](https://github.com/omegamalkior/Project-Lightkeeper/blob/0f23c607e415a3693ebeae420bc8db962f92c980/server/mission.py#L221-L238) uses 3. At distances 2 and 3 there was no prompt, yet calling the method advanced the step. The normal panel requires an offered action.
* **Scene departure retains guidance.** From four units away the old distance remained visible in the synthetic prompt. Leaving while in reach retained action `(2, 0)`. Calling it advanced the step and wrote once to the disposable store. Test departure at both distances. Require a matching scene and fresh position before restoring guidance.

The diagnostic command exits 0 with four reported gaps. Strict mode exits 1 on this trial. Unexpected assertion failures stop either run. The check also covers duplicate advances, repeated positions, role isolation and restoration from an in-memory checkpoint.

## Check the current writer and resolver together

Use the [mission list](https://github.com/omegamalkior/Project-Lightkeeper/tree/0040178ebe869f25c46a5254b6ea00ae8a72e47d) and the [fallback journal](https://github.com/omegamalkior/Project-Lightkeeper/tree/0f23c607e415a3693ebeae420bc8db962f92c980). These peer checkouts supply test inputs and stay outside both mains.

```sh
python -I -B tools/check_waypoint_boundary.py ../official ../mission-list ../trial
python -I -B tools/check_waypoint_boundary.py ../personal ../mission-list ../trial
```

The [boundary test](../tools/check_waypoint_boundary.py) calls the quest module's record writer and advances the peer fixture by one step. The writer names only the active node and omits its finished flag. The preceding resolver rejected this record before the first marker. The updated resolver showed X = 12 on both mains, then X = 42 for the new step. A late position and removal from the old subscription had no effect. A current missing target cleared the marker. An equal sequence could not revive it. A new sample restored X = 43. The fallback journal also left the existing quest handler intact. This compares modules in memory. No game, network or live quest data is involved.

## Placement freshness check

Using the [checklist resolver](https://github.com/omegamalkior/Project-Lightkeeper/blob/0040178ebe869f25c46a5254b6ea00ae8a72e47d/server/ikora_flow.py) and its [synthetic arrival fixture](https://github.com/omegamalkior/Project-Lightkeeper/blob/0040178ebe869f25c46a5254b6ea00ae8a72e47d/server/tests/test_ikora_flow.py), supply an active objective and change the placement table between calls.

| Input | Observed result |
| --- | --- |
| Matching scene and placement, then only a different scene with the same placement name | Resolved, then unavailable |
| Matching placement moves from X = 0 to X = 42 | Resolved to X = 42 |
| Mark the objective finished and supply either position | Neither position resolved |
| With the objective active, deliver the X = 0 snapshot after X = 42 | Returned X = 0 again |

The resolver consumes the snapshot it receives. The caller must discard older updates and separate local markers from off-map guidance. In a combined test, leave and re-enter the scene, then deliver a delayed update from the earlier scene instance. Check that it cannot overwrite the current target. This isolated result does not establish an in-game defect.

## Test delayed deliveries · PL-1733

The [isolated validator](../tools/check_waypoint_order.py) adds ordering around the existing resolver. It changes no shared runtime code. Use Python 3.10+ with an existing trusted [mission-list checkout](https://github.com/omegamalkior/Project-Lightkeeper/tree/0040178ebe869f25c46a5254b6ea00ae8a72e47d) in `../mission-list`. Run from the checkout containing this note. Use isolated mode to avoid importing unrelated tools.

```sh
python -I -B tools/check_waypoint_order.py ../mission-list --unguarded
python -I -B tools/check_waypoint_order.py ../mission-list
python -I -B -m unittest discover -s ../mission-list/server/tests -p test_ikora_flow.py
```

The unguarded control fails 9 of 12 checks. The guarded run passed all 12, including all 720 permutations of six deliveries. Each intermediate marker was compared with the first maximum sequence for the current selection. All 36 resolver tests passed on the pinned checkout. The added A to B to A test delivers a callback from the original A before the restored A has any position. The marker must stay empty until a current delivery.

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
