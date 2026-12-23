"""Enemy state must end when travel starts, before the new area is ready."""
import sys
import unittest
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import Mock, patch

# Exercise the two managers without importing the transport or any runtime data.
SERVER = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(SERVER), *sys.path]), patch.dict(sys.modules, gate=ModuleType("gate")):
    from combat import Combat
    from enemies import Enemies


class EnemyTravelTests(unittest.TestCase):
    def setUp(self):
        self.session = s = SimpleNamespace(
            avatar_id=b"player", guids={b"player": 1, b"npc": 2},
            monsters={}, places={}, abilities=SimpleNamespace(guard=1.0), set_props=Mock(),
        )
        self.enemies = Enemies(s)
        s.combat = Combat(s)
        s.combat.life = {"shield": 50.0, "hp": 100.0}

    def test_departure_forgets_only_monsters(self):
        s = self.session
        self.enemies.groups.append(SimpleNamespace(members=[SimpleNamespace(eid=b"patrol")]))
        # A level can also create a monster directly, outside a patrol group.
        for eid, hp in ((b"patrol", 100), (b"single", 75), (b"pending_removal", 0)):
            s.guids[eid] = len(s.guids) + 1
            s.monsters[eid] = hp
            s.places[eid] = (1, 2, 3)
        self.enemies.leave()
        self.enemies.leave()
        self.assertEqual(self.enemies.groups, [])
        self.assertEqual(s.monsters, {})
        self.assertEqual(s.places, {})
        self.assertEqual(s.guids, {b"player": 1, b"npc": 2})
        s.set_props.assert_not_called()

    def test_old_projectile_cannot_hit_during_travel_or_use_a_new_number(self):
        fight = self.session.combat
        enemy = SimpleNamespace(gun=SimpleNamespace(damage=10.0))
        fight.enemies.append(enemy)
        old = next(fight.numbers)
        fight.bullets[old] = enemy
        self.enemies.leave()
        fight.hit(old)
        self.assertEqual(fight.life["shield"], 50.0)
        self.assertEqual(fight.enemies, [])
        self.session.set_props.assert_not_called()

        fresh = next(fight.numbers)
        self.assertNotEqual(old, fresh)
        fight.bullets[fresh] = SimpleNamespace(gun=SimpleNamespace(damage=5.0))
        fight.hit(old)
        fight.hit(fresh)
        fight.hit(fresh)
        self.assertEqual(fight.life["shield"], 45.0)
        self.session.set_props.assert_called_once()


if __name__ == "__main__":
    unittest.main()
