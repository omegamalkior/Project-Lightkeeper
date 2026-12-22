# What happens after a player falls in the offline patrol?

The patrol can detect a defeat. It cannot get the same player back into the fight.
The encounter stops advancing at zero HP. A recovery timer inside that loop
would stop as well.

## Evidence

| Snapshot | What the check established |
| --- | --- |
| Upstream main `208db89` and fork main `7c415f8` | Both initialize health and shields. Neither contains the optional patrol encounter. |
| [Patrol encounter at 38e73fc](https://github.com/omegamalkior/Project-Lightkeeper/blob/38e73fc71e9bb2009d086286f995c97d96abc17a/server/patrol.py#L209-L269) | An enemy can deplete the player's shield and health. At defeat, further steps leave the clock and health unchanged. Late hits are rejected. Enemy death instead produces victory. |
| [Map update at the same revision](https://github.com/omegamalkior/Project-Lightkeeper/blob/38e73fc71e9bb2009d086286f995c97d96abc17a/server/gate.py#L294-L313) | Code review shows that the map update also returns when combat is over. The final health change and state log do not establish client recovery. |

## Reproduce without a client

Use a trusted checkout of **the patrol revision linked above**. Save this example
as `probe.py` outside the checkout. Run `python -I -B path/to/probe.py` from the checkout
root. It uses an invented two-point route and two in-memory encounters. No server,
network connection, game files or saved profile are needed.

```python
import sys
from pathlib import Path

sys.path.insert(0, str(Path("server").resolve()))
from patrol import Encounter, Patrol

start = (0.0, 0.0, 0.0)
route = (start, (1.0, 0.0, 0.0))
layout = Patrol("synthetic", start, route, 0.1, 1.0, 1.0, 1.0, 0)
world = Encounter(layout, (0.5, 0.0, 0.0))
for _ in range(1800):
    world.step()
    if world.over:
        break
assert world.state == "defeat" and world.player.hp == 0
stopped = world.time
for _ in range(1800):
    world.step()
print("Clock advanced:", world.time != stopped)
print("Late hit accepted:", world.take_hit())

# Deliberately simulate an incomplete fix in memory.
world.player.hp = 100.0
for _ in range(90):
    world.step()
print("HP only:", world.state, world.over, world.take_hit())

other = Encounter(layout, (0.5, 0.0, 0.0))
other.enemy.hp, other.enemy.shield = 1, 0
assert other.take_hit() and other.state == "victory"
```

Observed with Python 3.12 on two Windows machines:

```text
Clock advanced: False
Late hit accepted: False
HP only: defeat False True
```

The last line is a deliberate experiment. After restoring HP alone the encounter
still says `defeat`, yet it accepts a hit. No existing revive action caused this.
A new encounter also starts healthy, which is a separate operation from restoring
the player in the current encounter.

## Acceptance checks for a recovery change

1. Keep recovery time advancing after combat ends. Give one owner responsibility
   for settling a defeat, so repeated notifications produce a single outcome.
2. Test an interrupted teammate revive, followed by a successful attempt.
   If the timeout and revive overlap, only one may complete or spend a charge.
3. Restore a consistent combat state, validate a checkpoint through the map
   owner and verify movement, camera and input before accepting more damage.
   Ignore late events from the previous life, including after rejoining.
4. Test a full team wipe separately from a single death. Check that the encounter
   resets once and that completed objectives and rewards do not repeat.
   Exercise modes with restricted returns separately from free respawns.

Only the isolated patrol was exercised. No client animation, spectator camera,
co-op rescue, team wipe, checkpoint restart or return of input was verified.
The probe records the observed failure mode. Its output should change when
recovery is implemented.

Reviewed 22 December 2026. -AA
