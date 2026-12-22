# Offline team match handler

Run the following commands from the repository root with Python 3.14. The full dispatcher test needs the standard library compression module. Earlier versions skip that test.

```sh
python -I -B -m unittest discover -s server/tests -v
python -I -B tools/check_team_results.py
```

The first command exercises an in-memory match and the existing application dispatcher. The second independently checks a small synthetic result record with the server codec. Neither command starts a listener or a game client.

## Host and participant roles

Create a fresh Arena for each match. The host sets team size, target, duration, return delay and credit value. Use join with a complete party for atomic group admission. The smaller team receives that group if it fits. There is no reassignment of earlier parties. The single-seat adapter joins one participant per request.

The host calls start on a full lobby, advances a monotonic clock in integer ticks and supplies validated defeat IDs at the current tick. A participant cannot issue a credit or advance time through the adapter. A return due exactly at the deadline is suppressed. When scores are equal at timeout the match stops without a winner. Leaving during active play is unsupported. Final standings remain readable by the remaining participants until the last exit clears the roster.

## What the end-to-end test covers

Twelve synthetic seats call Join, Read and Leave through GateSession.on_game_entity_method. The adapter returns snapshots through the existing MessagePack implementation. The host supplies scripted defeats. All seats observe the same final score and individual totals. The test checks duplicate admission, return timing, no late scoring and cleanup.

The six-per-side fixture uses a target of 100, 600 ticks, two ticks to return and one credit per defeat. These are configurable test inputs. This is an in-process tool. The normal server has no registration for the synthetic Trial methods. It cannot receive game client requests, choose maps, simulate opponents, determine valid combat hits or drive a results screen. Connecting a real client would need a separately verified client interface, a host clock, validated combat events and a delivery path for each participant's state.
