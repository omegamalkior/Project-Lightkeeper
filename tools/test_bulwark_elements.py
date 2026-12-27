"""Run with python -I tools/test_bulwark_elements.py. Synthetic waves only."""
import sys
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
deps = "archive combat enemies missions season cordon gifts strikes weaponry"
with patch.dict(sys.modules, {name: Mock() for name in deps.split()}):
    import bulwark
    import shields


class Elements(unittest.TestCase):
    def setUp(self):
        self.session = Mock(full={1: 100}, monsters={1: 100}, avatar_id=b"player")
        self.session.mutated.holds.return_value = False
        self.session.perks.bursting.return_value = 1.0  # tower shots carry no weapon catalyst
        self.shields = self.session.shields = shields.Shields(self.session)
        self.shields.affixes = Mock(return_value=[])
        self.game = bulwark.Bulwark(self.session)
        self.game.paths = {1: (None, [[0, 0, 0], [10, 0, 0]])}
        self.enemy = Mock(eid=1)
        self.session.enemies.come.return_value.members = [self.enemy]
        self.row = dict(rank="Elite", moveSpeed=5, prefab="test")
        rates = [1.0] * 11
        rates[7], rates[8] = 3, 2
        shields.combat.table.return_value = {"6": {"rate": rates}}

    def test_wave(self):
        wave = dict(elementShieldIndex=1, maxCount=1, initInterval=0, spawnCount=1, interval=1, monsterAffixProb=0)
        self.game.parts = Mock(return_value=[wave])
        self.game.tell = Mock()
        with patch.object(bulwark, "kind", return_value=self.row), patch.object(
                bulwark, "perks", return_value=[(1, {"elementTag": "Arc"})]):
            self.game.attack(1)
        self.game.spawn(float("inf"))
        self.assertEqual(self.shields.on[1].element, 1)
        self.assertEqual(self.shields.on[1].full, 40)
        self.shields.remove(1)
        self.assertNotIn(1, self.shields.on)

    def test_missing(self):
        with patch.object(bulwark, "perks", return_value=[]):
            self.assertIsNone(bulwark.shield_tag(1, {}))
            self.assertIsNone(bulwark.shield_tag(1, {"elementShieldIndex": 1}))
        self.shields.tower_shield(1, "Head", "unknown")
        self.assertEqual(self.shields.catch(1, 20, None, {}, 1), (20, {}))

    def test_absorb_and_break(self):
        self.shields.tower_shield(1, "Elite", "solar")
        self.assertEqual(self.shields.catch(1, 5, None, {}, 1)[0], 0)
        self.assertEqual(self.shields.on[1].now, 30)
        left, shown = self.shields.catch(1, 15, None, {}, 2)
        self.assertEqual(left, 5)
        self.assertAlmostEqual(shown[shields.KEY_BURST], shields.BURST * 40)
        self.assertNotIn(shields.KEY_BURST, self.shields.catch(1, 1, None, {}, 2)[1])

    def test_tower_hit(self):
        self.game.walking[self.enemy] = Mock()
        fight = self.game.fight
        fight.force = fight.weakness = Mock(return_value=1)
        fight.hurt(Mock(dealt=0), self.enemy, 8, element=3)
        self.session.damage.assert_called_once_with(1, {}, 8, tower_element=3)


if __name__ == "__main__":
    unittest.main()
