# Offline team match handler

Run the following commands from the repository root with Python 3.14. The full dispatcher test needs the standard library compression module. Earlier versions skip that test.

```sh
python -I -B -m unittest discover -s server/tests -v
python -I -B tools/check_team_results.py
```

The first command exercises an in-memory match, the application dispatcher and the five existing result checks. The second runs just those five checks. Neither command starts a listener or a game client.

Two recovery checks run without optional modules. They verify that an actor already down outside the arena receives no arena credit or scheduled return, whether the arena clock advances before or after external recovery. Each case then verifies a fresh arena defeat and one return. These tests cover the arena side only. The caller remains responsible for submitting only confirmed arena defeats to the host's credit method. The separate contact tests require the patrol module as described below.

## Host and participant roles

Create a fresh Arena for each match. The host sets team size, target, duration, return delay and credit value. Use join with a complete party for atomic group admission. The smaller team receives that group if it fits. There is no reassignment of earlier parties. The single-seat adapter joins one participant per request.

The host calls start on a full lobby, advances a monotonic clock in integer ticks and supplies validated defeat IDs at the current tick. A participant cannot issue a credit or advance time through the adapter. A return due exactly at the deadline is suppressed. When scores are equal at timeout the match stops without a winner. Leaving during active play is unsupported. Final standings remain readable by the remaining participants until the last exit clears the roster.

## What the end-to-end test covers

Twelve synthetic seats call Join, Read and Leave through GateSession.on_game_entity_method. The adapter returns snapshots through the existing MessagePack implementation. The host supplies scripted defeats. All seats observe the same final score and individual totals. The test checks duplicate admission, return timing, no late scoring and cleanup.

The six-per-side fixture uses a target of 100, 600 ticks, two ticks to return and one credit per defeat. These are configurable test inputs. This is an in-process tool. The normal server has no registration for the synthetic Trial methods. It cannot receive game client requests, choose maps, simulate opponents, determine valid combat hits or drive a results screen. Connecting a real client would need a separately verified client interface, a host clock, validated combat events and a delivery path for each participant's state.

## Combat and final results

After admission and start, create one CombatBridge with the match and a distinct actor per player. Each actor exposes hp, shield and hurt(amount). Bind each OfflineSeat to the same bridge with bind_combat. Have the host call bridge.advance before each group of hits and bridge.hit once per accepted damage event. Use unique event IDs across the entire match. From that point on, let the bridge own all health, clock and credit changes. Applying the same damage separately would count it twice.

The bridge ignores friendly hits, duplicates and defeated participants. It only credits a transition to zero health. Returns restore initial health and shield. The arena records the scoreboard once at completion, including when the host supplies the last credit or advances the clock directly. The synthetic Results request yields a detached snapshot until that seat leaves. The host can read the final score and standings even if its first request comes after all exits.

The default suite uses an independent dummy actor. For an optional cross-check, use Python 3.14 from the repository root with a separate trusted checkout of the fork's feature/in-game-patrol branch at 38e73fc. Substitute its server directory in the following snippet. The test uses a disposable database path and imports only the actor implementation from that checkout.

```python
import os, sys, tempfile
from pathlib import Path

sys.path.insert(0, str(Path("server/tests").resolve()))
from test_arena_combat import full_match
sys.path.append("/path/to/patrol-checkout/server")
from patrol import Actor

with tempfile.TemporaryDirectory() as tmp:
    os.environ["DRGATE_DB"] = str(Path(tmp) / "unused.json")
    views, host = full_match(lambda: Actor((0, 0, 0)))
    assert views == [host.result()] * 12
    assert host.result()["score"] == {"Red": 100, "Blue": 99}
    assert host.match.phase == "closed"
```

This checks the damage calculation with scripted hits. The patrol's enemy contacts cannot establish the identities of two opposing players. There is no binding here from a weapon input to a player target or from a results snapshot to a native UI.

## Checking contacts against the roster

ContactRouter uses the optional patrol module's contact validator with a roster of positioned actors. Its caller must supply the shooter slot, an already authorized shot and the host's damage amount. It accepts a single matching opposing actor at the reported contact. Ambiguous overlaps, friendly targets, replayed shots and invalid geometry must leave health unchanged. This is a geometry check only. It does not validate line of sight, ammunition, firing cadence, world positions or a live client method.

CombatBridge.standing returns the final outcome from one participant's perspective. A tied clock stays unresolved. The client graph's per-player outcome branches select end music. That observation does not identify the results screen's entry point or establish a client message format.

To include the optional geometry tests, run this with Python 3.14 from the repository root after substituting a trusted patrol checkout's server directory. The standalone suite skips the geometry cases when the patrol module is absent.

```python
from pathlib import Path
import sys, unittest

sys.path.insert(0, str(Path("server").resolve()))
sys.path.insert(1, "/path/to/patrol-checkout/server")
suite = unittest.defaultTestLoader.discover("server/tests")
result = unittest.TextTestRunner().run(suite)
if result.skipped or not result.wasSuccessful():
    raise SystemExit(1)
```
