# Two-player Haven experiment

The gate can put distinct characters into one Haven instance and send each
player the other's position. This is an opt-in server experiment. Native
character rendering has yet to be verified.

## Offline check

From the repository root with Python 3.14, run

```sh
python -I -B server/tests/test_haven.py -v
```

The test uses synthetic characters and two in-memory views. Each view decodes
the gate's outgoing messages independently. The test checks that both players
get the same space, see exactly one peer, receive changes in both directions,
and lose the old peer on departure or replacement. It also checks a separate
gate, another map and the default solo mode. It opens no sockets.

### Combining gameplay handlers

The gate uses the selected character ID even when a property override supplies
another ID. A peer receives the final appearance and teleport position after
the local character and checkpoint handlers have run. Remote entity creation
does not run the receiving player's equipment selection.

Both movement paths pass an accepted absolute position to the active gameplay
handler once. After a replacement is ready, the old player's movement cannot
update that handler or its checkpoint. The roster is shared, while each
character keeps its own objectives, equipment and saved position.

A world adapter can expose a per-player `space` with `spaceno`, a byte-string
`spaceid`, a `loaded` flag and a list of `on_space_loaded_hooks` on the player.
For a matching Haven teleport, the gate aligns the space ID and adds a callback
to that player's copy of the hook list. The adapter should mark the space
loaded and invoke each hook with the player after sending the initial roster.
The adapter retains ownership of map readiness and its own entities.

On versions that populate NPCs after fast travel, preserve the map's
`Space.OnTeleportDone` handler. The gate calls it before announcing peers.
Keep the destination's `space_id` equal to the outgoing teleport ID. Each
peer's creation message includes its initial position, followed by the
normal movement update. When combining with a newer property encoder,
keep its nested property encoding and append the initial position to the
same property message.

## Local client check

Set these variables in the local emulator's environment before starting it.

```powershell
$env:DRGATE_HAVEN_COOP = "1"
$env:DRGATE_SPACENO = "100101"
```

Keep avatar creation enabled. Use two isolated test profiles with distinct
characters on the same local gate. Selecting the same character twice tests
replacement. Separate gate processes create separate worlds.

First check that both clients can select a world and reach the Haven HUD.
An empty server picker or error 10050 occurs before these movement checks.
Record the client build and the first screen that fails. A successful download
alone cannot establish that the client accepted a world.

1. Load Haven in both views. Move apart because the initial spawn is shared.
2. Walk and stop in the first view. Confirm the second shows the other character
   moving and stopping at the same landmarks. Swap roles.
3. Leave and return. Check that only one copy appears at the current position.
   A silent disconnect can take the gate's 120-second idle timeout to clear.

Remove DRGATE_HAVEN_COOP and restart the gate to return to solo mode.

## Limits

The [recorded load sequence](port.md) includes movement before teleport
completion. The default gate caches early positions and publishes peers after
either Space.OnTeleportDone or AvatarLogin.OnLoginProcessComplete on the
avatar. With a world adapter it also waits for the adapter's loaded flag.
Only complete absolute float or double positions are supported. Packed deltas
are ignored. The remote spatial class defaults to Avatar (DRGATE_PEER_CLASS).
That class and the native client's handling of visibility messages still need
confirmation. Shared objectives, combat and party invites are outside this test.

<!-- -AA -->
