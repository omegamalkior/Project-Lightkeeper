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
3. With DRGATE_PATROL_HIT_METHOD unset, fire one shot into empty ground and
   one at the enemy. Look for "patrol direct contact via" and the following
   health update on the second shot only. Verify the actual avatar method
   and payload shape before treating this as native support. Setting the
   variable limits matching to that method and also enables the older
   target-first fallback. Use that fallback only for a confirmed method.
4. Verify that shooting reduces the enemy's shield and health, that a miss
   does nothing and that zero health stops attacks. Check visible removal
   separately. A zero-health update alone does not establish a death animation.

## Direct contacts

The native GenBulletHitHarmArgs builder in the inspected x86-64 library
names twelve fields including attackerID, bulletuid, startPos, harmPos,
direction, emitTime and shield information. GenBulletExplodeHarmArgs shares
several fields but lacks the direct-hit direction and sword shield flag.
These are internal client records. No observed game message establishes
that the client forwards them unchanged.

The opt-in patrol inspects otherwise unhandled avatar calls for that complete
record as a direct argument or in a shallow batch. It assumes text or byte
IDs, three-number vectors and a numeric emission time. It checks the attacker,
start proximity and impact against a vertical capsule at the current enemy
position. The forward ray from the muzzle must also intersect that capsule.
A sideways miss cannot deal damage just because the contact names a point
on the target. This assumes a straight shot in world coordinates and does
not model ricochets. The capsule and three-unit muzzle tolerance are
test estimates. No terrain raycast, latency compensation or native weapon
balance is implemented. Shield crossings, sword blocks and recent duplicate
projectiles are excluded. The server applies fixed damage and its cooldown.
The tests construct messages from these assumptions. They cannot establish
that a shot from the running client reaches this path.

## Reproducible checks

Run with Python 3.14 from the repository root.

```sh
python -I -B server/tests/test_map_patrol.py
```

The suite uses a synthetic layout by default. Set TEST_PATROL_LAYOUT to a
local unpacked layout to repeat with that route. It runs the server handlers
and inspects outgoing frames in memory. Position and target-hit inputs are
synthetic. No game client or network is involved.
