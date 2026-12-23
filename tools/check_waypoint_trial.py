"""Offline behavioral checks for the optional single-mission panel.

Run with a trusted checkout containing server/mission.py and server/walk.py.
Only fabricated objectives and a disposable store are used. No client needed.
Project Lightkeeper QA, 2026-12-22 -AA
"""

import argparse
import copy
import json
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch


class Actor:
    """Record a local scene change without connecting to anything."""

    def entity_call(self, name, *args, eid=None):
        self.scene = args[0]


class Store:
    def __init__(self, folder, records):
        self.data = records
        self.path = folder / "synthetic.json"
        self.writes = 0

    def save(self):
        self.writes += 1


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def shows_range(text, target, distance):
    """Check the one target/range pair, ignoring the optional direction column."""
    if text.count("away") != 1:
        return False
    expected = [target, f"{distance:.1f} away"]
    return any([field.strip() for field in line.split("|", 2)[:2]] == expected
               for line in text.splitlines())


def run(mission, walk, folder):
    # Two placements share a label. The final two steps share one placement.
    start = mission.Point((0, 0, 0), 3, "Start")
    near = mission.Point((12, 0, 0), 3, "Guide")
    other = mission.Point((12, 4, 0), 3, "Agent")
    far = mission.Point((42, 4, 0), 3, "Guide")
    trial = mission.Mission(
        key="qa-route", title="Route", steps=("A", "B", "C", "D", "E"),
        summaries=(), points=(start, near, other, far, far), reward=701,
        name="Example", conversations=((), (), (), (), ()), target=702,
    )

    def open_panel(records, role="first"):
        store = Store(folder, records)
        local = SimpleNamespace(DB=store, GateSession=Actor)
        with patch.object(walk, "load_archive", return_value=trial):
            walk.install(local, None)
        actor = local.GateSession()
        actor.role = role
        actor.avatar_id = 1
        return actor, store

    gaps = []

    def assess(ok, label):
        print("PASS" if ok else "GAP", label)
        if not ok:
            gaps.append(label)

    player, db = open_panel({})
    require(player.prompt()[0][0] == "accept", "must start without a target")
    require(player.accept(), "accept")
    require(not player.accept() and db.writes == 1, "duplicate acceptance")
    require(player.prompt()[0] is None, "no position must not allow progress")
    require("away" not in player.prompt()[1], "unknown location must not show a range")
    player.position = start.xyz
    require(player.interact(0), "arrive")
    require(not player.interact(0) and db.writes == 2, "late step must not advance")
    require(shows_range(player.prompt()[1], near.name, 12), "first placement and distance")
    print("PASS acceptance, missing position, distance and stale advance")

    def check_reach(step, point):
        # Each attempt starts from a fresh copy of the checkpoint.
        mismatches = []
        for distance in (0, 1.5, 2, 3, 4):
            probe, _ = open_panel(copy.deepcopy(db.data))
            x, y, z = point.xyz
            probe.position = (x + distance, y, z)
            action = probe.prompt()[0]
            offered = action is not None
            require(not offered or action == (step, 0), "wrong interaction for current step")
            accepted = probe.interact(step)
            if offered != accepted:
                mismatches.append((distance, offered, accepted))
            if distance in (0, 4):
                require(offered == accepted == (distance == 0), "reach endpoints")
        assess(not mismatches, f"same reach rule for step {step + 1}")
        if mismatches:
            print("  distance, prompt offered, direct advance:", mismatches)

    check_reach(1, near)

    player.position = near.xyz
    require(player.prompt()[0] == (1, 0) and player.interact(1), "near placement")
    require(shows_range(player.prompt()[1], other.name, 4), "target must change immediately")
    check_reach(2, other)
    before = player.prompt()
    player.position = (12, 2, 0)
    require(shows_range(player.prompt()[1], other.name, 2), "movement must update distance")
    player.position = near.xyz
    require(player.prompt() == before and db.writes == 3, "pure repeated refresh")
    player.position = None
    require("away" not in player.prompt()[1], "stale location retained")
    player.position = near.xyz
    print("PASS retargeting, distance refresh and no writes from repeated prompts")

    # This is an isolated boundary probe, not a claim that map travel is enabled.
    changed, _ = open_panel(copy.deepcopy(db.data))
    changed.position = near.xyz
    original = changed.prompt()
    changed.entity_call("OnTeleportIn", 999999, None, (0, 0, 0), eid=1)
    require(changed.scene == 999999, "scene change did not reach test double")
    assess("away" not in changed.prompt()[1],
           "old local distance cleared upon notification of a different scene")
    print("  prior prompt unchanged =", original == changed.prompt())

    # A player four units away had no action to clear. Leave again while in reach.
    ready, separate = open_panel(copy.deepcopy(db.data))
    ready.position = other.xyz
    require(ready.prompt()[0] == (2, 0), "action before leaving scene")
    writes = separate.writes
    ready.entity_call("OnTeleportIn", 999999, None, (0, 0, 0), eid=1)
    require(ready.scene == 999999, "scene change did not reach test double")
    action = ready.prompt()[0]
    advanced = ready.interact(2)
    writes = separate.writes - writes
    assess(action is None and not advanced and writes == 0,
           "leaving a scene while in reach clears the action and prevents a write")
    print("  after departure: action, advanced, writes:", action, advanced, writes)

    saved = json.dumps(db.data)
    stranger, _ = open_panel(json.loads(saved), "second")
    require(not stranger.progress(), "role isolation")
    player, db = open_panel(json.loads(saved))
    require(player.progress()["step"] == 2, "reload step")
    require("away" not in player.prompt()[1], "need fresh position after reload")
    require(not player.interact(2), "missing position must prevent advancement")
    player.position = near.xyz
    require(player.prompt() == before, "reload target")
    print("PASS checkpoint round-trip, role isolation and position refresh")

    player.position = other.xyz
    require(player.interact(2), "middle placement")
    require(shows_range(player.prompt()[1], far.name, 30), "wrong same-name placement")
    player.position = far.xyz
    require(player.interact(3) and player.prompt()[0] == (4, 0),
            "a repeated location is still a distinct step")
    require(not player.interact(3), "duplicate near identical location")
    require(player.interact(4), "finish")
    done, _ = open_panel(json.loads(json.dumps(db.data)))
    done.position = start.xyz
    require(done.prompt()[0][0] == "equip" and "away" not in done.prompt()[1],
            "completed trial must not show another target")
    require(not done.interact(4), "late finish must not repeat")
    print("PASS same-name placements, shared location, completion and reload")
    print("NOT TESTED: native HUD, travel, moving targets, multi-quest selection")
    return gaps


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("checkout", type=Path, help="trusted trial checkout")
    parser.add_argument("--strict", action="store_true", help="fail on observed gaps")
    args = parser.parse_args()
    folder = args.checkout.resolve() / "server"
    if not all((folder / name).is_file() for name in ("mission.py", "walk.py")):
        parser.error("provide a trial checkout with both mission.py and walk.py")
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(folder))
    import mission
    import walk
    with TemporaryDirectory(prefix="waypoint-qa-") as temp:
        gaps = run(mission, walk, Path(temp))
    print("Observed gaps:", len(gaps))
    return int(args.strict and bool(gaps))


if __name__ == "__main__":
    raise SystemExit(main())
