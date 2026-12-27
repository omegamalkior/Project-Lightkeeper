"""Run with python -I tools/test_rampage.py. No game data required."""
import struct
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
dependencies = "bulwark combat gate ground haven legacy leviathan missions nine races training trove walker"
with patch.dict(sys.modules, {name: Mock() for name in dependencies.split()}):
    import prey
    import enemies


class Rampage(unittest.TestCase):
    def setUp(self):
        self.session = Mock(monsters={1: 50}, full={1: 100}, places={}, guids={1: 5})
        self.session.prey = prey.Prey(self.session)
        self.session.prey.running = True
        self.session.prey.chosen = [prey.RAMPAGE]
        self.group = enemies.Enemies.__new__(enemies.Enemies)
        self.group.session = self.session
        self.enemy = Mock(eid=1, speed=10, pos=[0, 0, 0], way=[[100, 0, 0]], prefab_id="Normal")
        self.group.stop = Mock()
        enemies.gate.pb_field.return_value = b""  # isolate the actual speed field in PositionInfo
        prey.tier = lambda prefab: (1, prefab)

    def step(self, speed):
        packet = self.group.advance(self.enemy, True)
        self.assertEqual(packet, struct.pack("<Bf", 6 << 3 | 5, speed))
        self.assertEqual(self.enemy.speed, 10)
        self.assertEqual(self.session.places[1], self.enemy.pos)

    def test_health_changes_during_chase(self):
        for hp, factor in [(51, 1), (50, 1.3), (1, 1.3), (65, 1), (0, 1)]:
            with self.subTest(hp=hp):
                self.session.monsters[1] = hp
                before = self.enemy.pos[0]
                self.step(10 * factor)
                self.assertAlmostEqual(self.enemy.pos[0] - before, 10 * factor * enemies.STEP)
                self.assertEqual(self.session.prey.harder(self.enemy), factor)

    def test_exclusions(self):
        for kind, running, chosen in [("Elite", True, [prey.RAMPAGE]), ("Normal", False, [prey.RAMPAGE]), ("Normal", True, [])]:
            with self.subTest(kind=kind, running=running, chosen=chosen):
                self.enemy.prefab_id = kind
                self.session.prey.running = running
                self.session.prey.chosen = chosen
                self.step(10)
                self.assertEqual(self.session.prey.harder(self.enemy), 1)

    def test_turn_and_stop(self):
        self.enemy.way = [[0.5, 0, 0], [0.5, 0, 1]]
        self.step(13)
        self.assertAlmostEqual(self.enemy.pos[2], 0.8)
        self.group.stop.assert_not_called()
        self.step(13)
        self.assertEqual(self.enemy.pos, [0.5, 0, 1])
        self.group.stop.assert_called_once_with(self.enemy, True)

    def test_glass_cannon_only_scales_damage(self):
        self.session.prey.chosen.append(prey.GLASS)
        self.step(13)
        self.assertAlmostEqual(self.session.prey.harder(self.enemy), 1.8 * 1.3)


if __name__ == "__main__":
    unittest.main()
