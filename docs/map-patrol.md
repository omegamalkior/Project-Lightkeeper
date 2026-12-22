# Experimental map patrol

This opt-in feature runs in the regular Lightkeeper gate. No viewer, extra
listener or game assets are required in the repository. Use a disposable
offline profile. Set DRGATE_PATROL_LAYOUT in the server process to the local
unpacked Estela_Quest01_RSR.etsb or its decoded JSON equivalent. Leave it
unset for normal play. Restart the test server after changing the setting.

## Server behavior

On teleport the gate retains the same space ID passed to the avatar. It waits
for that avatar's first explicit ForwardPosInfo with PositionInfo.pos and
float x, y, z. Packed-only data leaves the encounter pending. A position
report is a readiness heuristic, not confirmation that loading is complete.

The gate selects one War Beast with a linked patrol and translates the whole
route to the negative X side of the player, three units outside detection.
It uses the layout's relative positions, interval and initial stat ratios.
It does not run the original quest trigger or check terrain. Use an open area.
The server creates a space-bound Monster, sends movement via update_aoi_info
and health and shield changes via update_aoi_props. Combat uses experimental
distances, speeds, timing and damage. The enemy follows straight lines and
tracks the last reported position. Losing sight does not reset pursuit.
Re-login clears server encounter state. No encounter progress is saved.

## Native acceptance still required

The 1.4 client descriptors establish field shapes. The actual client class,
prefab property, position encoding, loading order, model, collisions,
health display, animations and death cleanup remain unconfirmed. The launcher
has not reached gameplay in this test environment.

1. With a matching offline installation, enter the world and check for
   'patrol created in avatar space'. If the gate waits for explicit coordinates,
   verify which position form the client sends before adding another decoder.
2. Verify one visible enemy follows the linked points. Approach and back out
   during windup. Check the HUD against server health after a second approach.
3. Confirm the avatar's weapon event name and arguments. Only if a target-first
   hit event is confirmed, set DRGATE_PATROL_HIT_METHOD to its exact name.
   This optional adapter accepts the current enemy ID and applies fixed damage
   with a cooldown. It trusts the target report and does no raycast. It is
   intended only for local testing. No client method is assumed by default.
4. Verify that shooting reduces the enemy's shield and health, that a miss
   does nothing and that zero health stops attacks. Check visible removal
   separately. A zero-health update alone does not establish a death animation.

## Reproducible checks

Run with Python 3.14 from the repository root.

```sh
python -I -B server/tests/test_map_patrol.py
```

The suite uses a synthetic layout by default. Set TEST_PATROL_LAYOUT to a
local unpacked layout to repeat with that route. It runs the server handlers
and inspects outgoing frames in memory. Position and target-hit inputs are
synthetic. No game client or network is involved.
