# Player recovery after a lethal hit or fall

## Current main branches · 23 December 2026

Official `80ea7974` and fork `4ed69a59` contain the same combat and reward
implementations. Main has a return path after a fall or lethal hit.
The optional patrol simulation below follows a separate path.

**Reproduced on both.** A reward that raises the team level during death
updates the maximums and also sends full current health and shields. The player
is still marked dead. The test calls the real reward and combat methods with
invented tables and a recording stand-in for the caller. It does not establish
whether a player can trigger this sequence in a live client.

The [one-line candidate](defer-recovery.patch) keeps both current bars at zero
while dead. The existing return method then fills them to the new maximums.
A living player still receives the normal level-up refill.

### Compare and verify

Use a disposable checkout of either main revision above and Python 3.12.
Run the following from this review branch with the separate checkout as the
target. The review branch itself predates the current combat module.

```powershell
$target = 'path/to/disposable-main'
$patch = (Resolve-Path docs/defer-recovery.patch).Path
python -I -B tools/check_player_recovery.py $target
git -C $target apply --check $patch
git -C $target apply $patch
python -I -B tools/check_player_recovery.py $target
git -C $target apply --reverse $patch
```

| Identical checks | Official | Fork |
| --- | --- | --- |
| Unchanged | 7 passed, dead level-up failed | 7 passed, dead level-up failed |
| Candidate applied | 8 passed | 8 passed |
| Candidate removed | Same failure | Same failure |

The checks cover repeated falls and taps, arrival before a late tap,
checkpoint and fallback selection, clearing old shots, temporary protection
and both level-up states. They do not run a client, connect to a service,
use a profile or verify persistent progress. The patch is provided for
integration review. It does not automatically modify either main.

## Separate offline patrol and arena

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

## Which clock can already restore health?

The [standalone arena bridge](https://github.com/omegamalkior/Project-Lightkeeper/blob/9045f1fd034e9b4618771bb3a92e68c802908b41/server/arena_combat.py)
can restore an actor's original HP and shield when the match advances.
To test it, use two trusted local checkouts. The first should contain the patrol at
`38e73fc`. The second should contain the arena at `8638679`. From the branch
containing this note, run:

```sh
python -I -B tools/check_patrol_return.py path/to/patrol path/to/arena
```

The check runs the two simulations together in memory. They do not need a
merged checkout. Both Windows hosts produced these results:

| Owner of the lethal hit | Outcome |
| --- | --- |
| Arena bridge, using the patrol's actors | The match clock advanced while combat was stopped. On the due tick the bridge restored the original HP and shield. New damage worked. Repeating the tick did not heal new damage. Replaying the original lethal event did not count twice. |
| Patrol acting independently, using the same actor objects as the arena | The patrol recorded defeat. The arena recorded zero deaths and zero returns. Advancing the match alone did not recover the player. |

The second case now fails the test if patrol defeat never happens or if an arena return is scheduled. Sharing the actors does not connect the
damage and recovery paths. The next integration test should route exactly one
authoritative defeat to the selected recovery policy and synchronize the
encounter state on return. Keep teammate rescue and checkpoint selection
separate from competitive scoring. No branch tested here wires this pair into
a playable client session.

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

The patrol and arena checks use isolated simulations. No client animation, spectator camera,
co-op rescue, team wipe, checkpoint restart or return of input was verified.
The probe records the observed failure mode. Its output should change when
recovery is implemented.

Reviewed 22 December 2026. -AA

Updated 23 December 2026. -A
