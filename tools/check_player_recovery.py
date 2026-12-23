"""Test a trusted current checkout's combat recovery using disposable actors. -A"""
import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch


def load_combat(root):
    path = Path(root).resolve() / "server" / "combat.py"
    if not path.is_file():
        raise SystemExit("Pass a current main checkout containing server/combat.py.")
    spec = importlib.util.spec_from_file_location("tested_combat", path)
    module = importlib.util.module_from_spec(spec)
    # Supply no game tables. An unexpected lookup must fail.
    with patch.dict(sys.modules, {"gate": ModuleType("gate")}):
        spec.loader.exec_module(module)
    spec = importlib.util.spec_from_file_location("tested_rewards", path.with_name("rewards.py"))
    rewards = importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules, {"gate": ModuleType("gate"), "combat": module}):
        spec.loader.exec_module(rewards)
    return module, rewards


class Recovery(unittest.TestCase):
    def setUp(self):
        self.clock = 100.0
        self.actor = SimpleNamespace(
            arrived=True, avatar_id=b"fixture", abilities=SimpleNamespace(
                guard=1.0, leave=Mock()), entity_call=Mock(), teleport=Mock(),
            set_props=Mock(), back=None, enemies=SimpleNamespace(safe=(7, 8, 9)), yaw=0.25)
        self.c = combat.Combat(self.actor)
        self.full = {"hp": 73.0, "shield": 17.0}
        self.c.full = self.full.copy()
        self.c.life = self.full.copy()
        clock = patch.object(combat, "time", SimpleNamespace(monotonic=lambda: self.clock))
        clock.start()
        self.addCleanup(clock.stop)

    def lethal_hit(self):
        self.c.bullets[1] = SimpleNamespace(
            eid=b"dummy", gun=SimpleNamespace(damage=1e6, skill=1), prefab_id=2)
        self.c.hit(1)
        self.assertTrue(self.c.dead)
        self.assertEqual(self.c.life["hp"], 0)

    def expect_return(self, destination):
        self.c.revive()
        self.c.revive()
        self.assertFalse(self.c.dead)
        self.assertIsNone(self.c.killer)
        self.assertEqual(self.c.life, self.full)
        self.actor.teleport.assert_called_once_with(*destination)
        self.actor.abilities.leave.assert_called_once()
        states = [call.args[1] for call in self.actor.entity_call.call_args_list
                  if call.args[0] == "State.Handle"]
        self.assertEqual(states, [combat.STATE_DIE, combat.STATE_REBORN])

    def level_up(self):
        self.actor.avatar = {"teamLevel": 1, "teamExp": 0}
        self.actor.combat = self.c
        levels = {1: {"exp": 10}, 2: {"exp": 20}}
        tables = {"RoleTeamLevelData": {"2": {"baseHp": 97, "baseShield": 23}}}
        with patch.object(rewards, "team_levels", return_value=levels), \
                patch.object(rewards, "reward_level", return_value=2), \
                patch.object(combat, "table", side_effect=lambda key: tables.get(key, {})):
            rewards.Rewards.team_xp(SimpleNamespace(session=self.actor), 10)
        self.assertEqual(self.actor.avatar["teamLevel"], 2)
        self.assertEqual(self.c.full, {"hp": 97, "shield": 23})
        return self.actor.set_props.call_args.args[1]

    def test_living_level_up_still_restores(self):
        sent = self.level_up()
        self.assertEqual(self.c.life, self.c.full)
        self.assertEqual((sent["hp"], sent["shield"]), (97, 23))

    def test_level_up_while_dead_waits_for_revival(self):
        self.lethal_hit()
        sent = self.level_up()
        self.assertTrue(self.c.dead)
        self.assertEqual((sent["maxhp"], sent["maxshield"]), (97, 23))
        self.assertEqual((sent["hp"], sent["shield"]), (0, 0))
        self.assertEqual(self.c.life, {"hp": 0, "shield": 0})
        self.full = self.c.full.copy()
        self.expect_return((self.actor.enemies.safe, self.actor.yaw))

    def test_no_revive_while_alive_or_fall_before_arrival(self):
        self.c.revive()
        self.actor.arrived = False
        self.c.fall((0, 0, 0), 0)
        self.assertFalse(self.c.dead)
        self.actor.teleport.assert_not_called()
        self.actor.entity_call.assert_not_called()

    def test_fall_repeated_before_tap(self):
        original = ((1, 2, 3), 0.5)
        self.c.fall(*original)
        self.c.fall((9, 8, 7), 1)
        self.assertTrue(self.c.dead)
        self.assertEqual(self.c.life, {"hp": 0.0, "shield": 0.0})
        self.c.heal(50)
        self.assertEqual(self.c.life["hp"], 0)
        self.expect_return(original)

    def test_late_tap_after_new_area_arrival(self):
        self.lethal_hit()
        self.actor.spaceno = 12
        with patch.object(combat, "table", return_value={}):
            self.c.arrive()
        self.c.revive()
        self.actor.teleport.assert_not_called()
        self.assertFalse(self.c.dead)
        self.assertEqual(self.c.life, self.full)
        events = [call.args[1] for call in self.actor.entity_call.call_args_list
                  if call.args[0] == "State.Handle"]
        self.assertEqual(events, [combat.STATE_DIE, combat.STATE_REBORN])

    def test_hit_at_checkpoint_drops_old_shots(self):
        self.actor.back = ((2, 5, 6), 0.75)
        self.c.bullets[2] = object()
        self.lethal_hit()
        self.assertFalse(self.c.bullets)
        self.expect_return(self.actor.back)
        self.clock += combat.SAFE + 1
        self.c.hit(2)
        self.assertEqual(self.c.life, self.full)

    def test_hit_without_checkpoint(self):
        self.lethal_hit()
        self.expect_return((self.actor.enemies.safe, self.actor.yaw))

    def test_hit_during_and_after_protection(self):
        self.lethal_hit()
        self.expect_return((self.actor.enemies.safe, self.actor.yaw))
        self.clock += combat.SAFE / 2
        self.c.bullets[3] = SimpleNamespace(gun=SimpleNamespace(damage=1))
        self.c.hit(3)
        self.assertEqual(self.c.life, self.full)
        self.clock += combat.SAFE
        self.c.bullets[4] = SimpleNamespace(gun=SimpleNamespace(damage=1))
        self.c.hit(4)
        self.assertLess(self.c.life["shield"], self.full["shield"])


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("Pass one trusted Project Lightkeeper checkout.")
    combat, rewards = load_combat(sys.argv.pop())
    unittest.main(verbosity=2)
