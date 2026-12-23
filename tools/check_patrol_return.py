"""Offline compatibility checks for two trusted Project Lightkeeper checkouts.

Run with Python 3.12 and -I -B. Arguments are the patrol root, then arena root.
The examples use invented timing, actors, teams and damage values. -AA
"""
from pathlib import Path
import sys
import unittest

def load_checkouts(roots):
    global Arena, CombatBridge, Encounter, Patrol
    if len(roots) != 2:
        raise SystemExit("Pass the patrol checkout and arena checkout, in that order.")
    patrol_root, arena_root = [(Path(p) / "server").resolve() for p in roots]
    for folder, required in ((patrol_root, ("patrol.py", "mpack.py")),
                             (arena_root, ("arena.py", "arena_combat.py"))):
        for filename in required:
            if not (folder / filename).is_file():
                raise SystemExit(f"Missing {filename} in {folder}")
    sys.path.insert(0, str(patrol_root))
    from patrol import Encounter, Patrol
    sys.path.insert(0, str(arena_root))
    from arena import Arena
    from arena_combat import CombatBridge


def fresh():
    pos = (0.0, 0.0, 0.0)
    layout = Patrol("synthetic", pos, (pos, (1, 0, 0)), 0.1, 1.0, 1.0, 1.0, 0)
    world = Encounter(layout, (0.5, 0, 0))
    match = Arena(size=1, target=4, duration=10, delay=3, points=1)
    if not (match.join("red") and match.join("blue") and match.start()):
        raise RuntimeError("Could not start synthetic match")
    bridge = CombatBridge(match, {"red": world.enemy, "blue": world.player})
    return world, match, bridge


class BridgeTests(unittest.TestCase):
    def test_only_match_clock_continues(self):
        world, match, bridge = fresh()
        self.assertTrue(bridge.hit("first", "red", "blue", 200))
        self.assertTrue(world.over)
        world.step()
        self.assertEqual(world.time, 0)
        self.assertTrue(bridge.advance(2))
        self.assertEqual(world.player.hp, 0)
        self.assertEqual(match.players["blue"].deaths, 1)

    def test_restores_both_values_at_return(self):
        world, match, bridge = fresh()
        self.assertTrue(bridge.hit("first", "red", "blue", 200))
        bridge.advance(3)
        self.assertEqual((world.player.hp, world.player.shield), (100, 100))
        self.assertFalse(world.over)
        self.assertTrue(bridge.hit("second", "blue", "red", 10))
        self.assertEqual(world.enemy.shield, 15)

    def test_repeat_tick_cannot_refill_new_damage(self):
        world, match, bridge = fresh()
        bridge.hit("first", "red", "blue", 200)
        bridge.advance(3)
        bridge.hit("second", "red", "blue", 15)
        bridge.advance(3)
        self.assertEqual(world.player.shield, 85)
        self.assertEqual(match.players["blue"].returns, 1)

    def test_previous_lethal_event_ignored_after_return(self):
        world, match, bridge = fresh()
        bridge.hit("first", "red", "blue", 200)
        bridge.advance(3)
        self.assertFalse(bridge.hit("first", "red", "blue", 200))
        self.assertEqual((world.player.hp, world.player.shield), (100, 100))
        self.assertEqual(match.players["blue"].deaths, 1)

    def test_patrol_defeat_does_not_schedule_an_arena_return(self):
        world, match, bridge = fresh()
        slot = match.players["blue"]
        for _ in range(1800):
            world.step()
            if world.over:
                break
        self.assertTrue(world.over)
        self.assertEqual((world.state, world.player.hp), ("defeat", 0))
        self.assertGreater(world.enemy.hp, 0)
        self.assertEqual((slot.deaths, slot.returns, slot.ready_at), (0, 0, None))

        self.assertTrue(bridge.advance(match.delay))
        self.assertEqual((slot.deaths, slot.returns, slot.ready_at), (0, 0, None))
        self.assertEqual((world.state, world.player.hp), ("defeat", 0))
        self.assertFalse(world.take_hit())


if __name__ == "__main__":
    load_checkouts(sys.argv[1:])
    del sys.argv[1:]
    unittest.main(module=__name__, verbosity=2)
