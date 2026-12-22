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

## Local client check

Set these variables in the local emulator's environment before starting it.

```powershell
$env:DRGATE_HAVEN_COOP = "1"
$env:DRGATE_SPACENO = "100101"
```

Keep avatar creation enabled. Use two isolated test profiles with distinct
characters on the same local gate. Selecting the same character twice tests
replacement. Separate gate processes create separate worlds.

1. Load Haven in both views. Move apart because the initial spawn is shared.
2. Walk and stop in the first view. Confirm the second shows the other character
   moving and stopping at the same landmarks. Swap roles.
3. Leave and return. Check that only one copy appears at the current position.
   A silent disconnect can take the gate's 120-second idle timeout to clear.

Remove DRGATE_HAVEN_COOP and restart the gate to return to solo mode.

## Limits

The [recorded load sequence](port.md) includes movement before teleport
completion. The gate caches early positions and publishes peers after either
Space.OnTeleportDone or AvatarLogin.OnLoginProcessComplete on the avatar.
Only complete absolute float or double positions are supported. Packed deltas
are ignored. The remote spatial class defaults to Avatar (DRGATE_PEER_CLASS).
That class and the native client's handling of visibility messages still need
confirmation. Shared objectives, combat and party invites are outside this test.

<!-- -AA -->
