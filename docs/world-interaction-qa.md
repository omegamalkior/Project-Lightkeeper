# Checking world interactions and environmental puzzles

An offline player can reach a marker without using the object beside it. Test those two outcomes independently.

## Current evidence

On the [fork baseline](https://github.com/omegamalkior/Project-Lightkeeper/tree/7c415f891d9438bea9a546201b04fc92b9ff08aa) I could not verify a general object activation path or puzzle state handler. The bundled client may handle some objects locally. A source search cannot establish what a live room does.

The [optional Haven trial](https://github.com/omegamalkior/Project-Lightkeeper/blob/82d2899514e8f8884883160697247eaa9bc4e73c/server/walk.py#L46-L75) provides a useful negative control. I isolated its position handler with a fake parent session, synthetic markers, a controlled clock and a recorder in place of mission progression. No client, account or network session participated. The eight cases below passed on Python 3.12.

| Synthetic input to the trial | Calls to the progress recorder |
| --- | --- |
| First marker, at its center at 0 and 1 seconds, no action input | One |
| Leave the radius before the second sample, then return | Zero |
| Samples at 0 and 5 seconds with no intermediate updates | Zero |
| Insert a missing position before returning | Zero |
| Same position with the confirmation panel active | Zero |
| Second marker, 2 units away for 3 seconds with a nominal radius of 3 | Zero |
| Second marker, 1 unit away at 0, 2.9 and 3 seconds | One |
| First marker, repeat the final sample at the same timestamp | One total |

These results describe a trial that deliberately uses proximity. Keep that trial intact. A puzzle test needs an independent observation of the object's state and its effect on the room.

## First room to check

Use a disposable offline fixture with a manual control, a connected barrier and a second unrelated control. Give the controls overlapping discovery areas. Pick the expected activation rule before the run. Some objects can be triggered by occupancy or damage. Treat those as separate cases.

1. Approach the first control and wait without pressing anything. Record which target the client offers and whether the barrier changes.
2. Begin a manual action. Leave the eligible area or change targets before completion, then release. Neither control should complete from that cancelled attempt.
3. Return and complete once. Confirm only the intended barrier changes, its collision agrees with its appearance and the player can pass. Repeat the final input and check for duplicate effects.
4. Repeat after leaving the room and after reloading a disposable checkpoint. Record whether the room is intended to persist or reset. Check the control and barrier together.

If this fails, identify the first missing observation. Check target selection, accepted activation, room state, collision and objective notification in that order. Record the build, room, object, action and outcome in the test report. Keep raw traces and personal data local.

## Puzzle regression cases

| Case | What to test | Failure that blocks progress |
| --- | --- | --- |
| Two switch groups in one room | Change both, then reset one. Use groups with different starting arrangements. | One reset also clears the other group or restores a single global default. |
| Linked nodes | Leave a required link open, then complete it. Retry after reset. | Completing a partial chain or keeping stale links after reset. |
| Timed or ordered inputs | Insert an invalid step and retry. Reset while a completion is pending. | Late completion from the old attempt changes the new one. |
| Moving surface | Ride through departure, arrival and return. Interrupt the trip and retry. | The surface moves visually while its collision or rider stays behind. |
| Shared controls | In a synthetic two-player test, send simultaneous uses, then add a late observer. | Double completion or different barrier states for the observers. |

For each case keep separate results for the isolated test and the in-client run. If an object has no confirmed activation rule, record it as unknown. A label, an animation, a nearby marker or an objective update alone cannot prove the object worked.

Reviewed 2026-12-22 -AA
