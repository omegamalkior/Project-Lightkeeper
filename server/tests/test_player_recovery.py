"""Offline regression checks for player death, revives and respawning. No client or server needed. -G"""
import importlib.util
import itertools
import json
import math
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch


SERVER = Path(__file__).resolve().parents[1]


def load_modules(store=None):
    tables = {
        "ItemData": {"11": {"itemType": 1}},
        "ItemTypeData": {"1": {"itemClass": "teamLevelExp"}},
        "ItemClassData": {},
        "DestBoxRewardData": {"1": {"rewardID": "xp_box"}},
        "RewardControlData": {"7": {"xp_box": {"limit": 1, "refreshType": 0}}},
        "RewardDetail": {"xp_box": {"a": {"dropID": "11", "dropWeight": 10}}},
        "RoleTeamLevelData": {
            "1": {"exp": 10, "baseHp": 73, "baseShield": 17, "rewardLevel": 1},
            "2": {"exp": 20, "baseHp": 97, "baseShield": 23, "rewardLevel": 2},
        },
        "RoleData": {"h308": {"hpAutoRecover": 10.0, "shieldAutoRecover": 20.0}},
    }
    ids = itertools.count(1)
    if store is None:
        gate_mod = ModuleType("gate")
    else:
        gate_mod = SimpleNamespace(
            DB=store,
            game_table=lambda key: tables.get(key, {}),
            object_id=lambda: next(ids).to_bytes(4, "big"),
            weapon_record=lambda uid, weapon, now: {"weaponID": weapon},
        )

    combat_spec = importlib.util.spec_from_file_location("recovery_combat_fixture", SERVER / "combat.py")
    combat_mod = importlib.util.module_from_spec(combat_spec)
    with patch.dict(sys.modules, {"gate": gate_mod}):
        combat_spec.loader.exec_module(combat_mod)

    rewards_spec = importlib.util.spec_from_file_location("recovery_rewards_fixture", SERVER / "rewards.py")
    rewards_mod = importlib.util.module_from_spec(rewards_spec)
    with patch.dict(sys.modules, {"gate": gate_mod, "combat": combat_mod}):
        rewards_spec.loader.exec_module(rewards_mod)

    return combat_mod, rewards_mod


class _MemoryStore:
    def __init__(self):
        self.roles = {"A": {"teamLevel": 1, "teamExp": 0, "pub_info": {"teamLevel": 1}}}
        self.saved = json.dumps(self.roles)
        self.writes = 0
        self.interrupt = False

    def save(self):
        draft = json.dumps(self.roles)
        if self.interrupt:
            raise OSError("save interrupted")
        self.saved = draft
        self.writes += 1


class PlayerRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.combat, self.rewards_mod = load_modules()
        self.clock = 100.0
        self.actor = SimpleNamespace(
            arrived=True,
            avatar_id=b"fixture",
            abilities=SimpleNamespace(guard=1.0, leave=Mock()),
            entity_call=Mock(),
            teleport=Mock(),
            set_props=Mock(),
            set_attr=Mock(),
            back=None,
            enemies=SimpleNamespace(safe=(7, 8, 9)),
            yaw=0.25,
            position=(0.0, 10.0, 0.0),
        )
        self.c = self.combat.Combat(self.actor)
        self.full = {"hp": 73.0, "shield": 17.0}
        self.c.full = self.full.copy()
        self.c.life = self.full.copy()
        self.c.recovery = {"hp": 10.0, "shield": 20.0}
        self.c.recovery_at = self.clock
        self.enterContext(patch.object(self.combat, "time", SimpleNamespace(monotonic=lambda: self.clock)))

    def lethal_hit(self):
        self.c.bullets[1] = SimpleNamespace(
            eid=b"dummy", gun=SimpleNamespace(damage=1e6, skill=1), prefab_id=2
        )
        self.c.hit(1)
        self.assertTrue(self.c.dead)
        self.assertEqual(self.c.life["hp"], 0.0)
        self.assertEqual(self.c.life["shield"], 0.0)

    def expect_return(self, destination):
        self.c.revive()
        self.c.revive()
        self.assertFalse(self.c.dead)
        self.assertIsNone(self.c.killer)
        self.assertEqual(self.c.life, self.full)
        self.actor.teleport.assert_called_once_with(*destination)
        self.actor.abilities.leave.assert_called_once()
        states = [
            call.args[1]
            for call in self.actor.entity_call.call_args_list
            if call.args[0] == "State.Handle"
        ]
        self.assertEqual(states, [self.combat.STATE_DIE, self.combat.STATE_REBORN])

    def level_up(self):
        self.actor.avatar = {"teamLevel": 1, "teamExp": 0}
        self.actor.combat = self.c
        levels = {1: {"exp": 10}, 2: {"exp": 20}}
        tables = {"RoleTeamLevelData": {"2": {"baseHp": 97, "baseShield": 23}}}
        with patch.object(self.rewards_mod, "team_levels", return_value=levels), \
                patch.object(self.rewards_mod, "reward_level", return_value=2), \
                patch.object(self.combat, "table", side_effect=lambda key: tables.get(key, {})):
            self.rewards_mod.Rewards(self.actor).team_xp(10)
        self.assertEqual(self.actor.avatar["teamLevel"], 2)
        self.assertEqual(self.c.full, {"hp": 97.0, "shield": 23.0})
        return self.actor.set_props.call_args.args[1]

    def test_01_hit_without_checkpoint(self):
        self.lethal_hit()
        self.c.report()
        dead_info = self.actor.entity_call.call_args.args[1]
        self.assertEqual(dead_info, {"pve": True, "skillID": 1, "elementType": 0, "killerInfo": {"id": 2}})
        self.expect_return((self.actor.enemies.safe, self.actor.yaw))
        self.c.report()
        self.assertEqual(self.actor.entity_call.call_args.args[1], {"pve": True})

    def test_02_hit_at_checkpoint_drops_old_shots(self):
        self.actor.back = ((2, 5, 6), 0.75)
        self.c.bullets[2] = object()
        self.lethal_hit()
        self.assertFalse(self.c.bullets)
        self.expect_return(self.actor.back)
        self.clock += self.combat.SAFE + 1.0
        self.c.hit(2)
        self.assertEqual(self.c.life, self.full)

    def test_03_no_revive_while_alive_or_fall_before_arrival(self):
        self.c.revive()
        self.actor.arrived = False
        self.c.fall((0, 0, 0), 0.0)
        self.assertFalse(self.c.dead)
        self.actor.teleport.assert_not_called()
        self.actor.entity_call.assert_not_called()

    def test_04_fall_repeated_before_tap(self):
        original = ((1, 2, 3), 0.5)
        self.c.fall(*original)
        self.c.fall((9, 8, 7), 1.0)
        self.assertTrue(self.c.dead)
        self.assertEqual(self.c.life, {"hp": 0.0, "shield": 0.0})
        self.c.heal(50.0)
        self.assertEqual(self.c.life["hp"], 0.0)
        self.expect_return(original)

    def test_05_late_tap_after_new_area_arrival(self):
        self.lethal_hit()
        self.actor.spaceno = 12
        with patch.object(self.combat, "table", return_value={}):
            self.c.arrive()
        self.c.revive()
        self.actor.teleport.assert_not_called()
        self.assertFalse(self.c.dead)
        self.assertEqual(self.c.life, self.full)
        events = [
            call.args[1]
            for call in self.actor.entity_call.call_args_list
            if call.args[0] == "State.Handle"
        ]
        self.assertEqual(events, [self.combat.STATE_DIE, self.combat.STATE_REBORN])

    def test_06_hit_during_and_after_protection(self):
        self.lethal_hit()
        self.expect_return((self.actor.enemies.safe, self.actor.yaw))
        self.clock += self.combat.SAFE / 2.0
        self.c.bullets[3] = SimpleNamespace(gun=SimpleNamespace(damage=1.0))
        self.c.hit(3)
        self.assertEqual(self.c.life, self.full)
        self.clock += self.combat.SAFE
        self.c.bullets[4] = SimpleNamespace(gun=SimpleNamespace(damage=1.0))
        self.c.hit(4)
        self.assertLess(self.c.life["shield"], self.full["shield"])

    def test_07_living_level_up_still_restores(self):
        sent = self.level_up()
        self.assertEqual(self.c.life, self.c.full)
        self.assertEqual((sent["hp"], sent["shield"]), (97.0, 23.0))
        self.assertEqual((sent["maxhp"], sent["maxshield"]), (97.0, 23.0))

    def test_08_level_up_while_dead_waits_for_revival(self):
        self.lethal_hit()
        sent = self.level_up()
        self.assertTrue(self.c.dead)
        self.assertEqual((sent["maxhp"], sent["maxshield"]), (97.0, 23.0))
        self.assertEqual(sent["finalValue"], {"maxHP": 97.0, "maxShield": 23.0})
        self.assertEqual((sent["hp"], sent["shield"]), (0.0, 0.0))
        self.assertEqual(self.c.life, {"hp": 0.0, "shield": 0.0})
        self.full = self.c.full.copy()
        self.expect_return((self.actor.enemies.safe, self.actor.yaw))

    def test_09_restart_after_defeat(self):
        self.lethal_hit()
        fresh = PlayerRecoveryTests("test_01_hit_without_checkpoint")
        self.addCleanup(fresh.doCleanups)
        fresh.setUp()
        fresh.c.revive()
        self.assertFalse(fresh.c.dead)
        self.assertIsNone(fresh.c.killer)
        self.assertEqual(fresh.c.life, fresh.full)
        fresh.actor.teleport.assert_not_called()
        fresh.actor.entity_call.assert_not_called()
        fresh.actor.set_props.assert_not_called()
        fresh.lethal_hit()
        fresh.expect_return((fresh.actor.enemies.safe, fresh.actor.yaw))
        self.assertTrue(self.c.dead)
        self.assertEqual(self.c.life, {"hp": 0.0, "shield": 0.0})
        self.actor.teleport.assert_not_called()

    def test_10_repeat_after_damage_at_expiry(self):
        self.lethal_hit()
        self.expect_return((self.actor.enemies.safe, self.actor.yaw))
        end = self.clock + self.combat.SAFE
        self.clock = math.nextafter(end, -math.inf)
        self.c.bullets[3] = SimpleNamespace(gun=SimpleNamespace(damage=1.0))
        self.c.hit(3)
        self.assertEqual(self.c.life, self.full)
        self.clock = end
        self.c.bullets[4] = SimpleNamespace(gun=SimpleNamespace(damage=1.0))
        self.c.hit(4)
        self.assertLess(self.c.life["shield"], self.full["shield"])
        before = (
            self.c.life.copy(),
            self.c.hurt,
            self.actor.set_props.call_count,
            self.actor.entity_call.call_count,
            self.actor.teleport.call_count,
        )
        self.c.revive()
        self.assertEqual(
            before,
            (
                self.c.life,
                self.c.hurt,
                self.actor.set_props.call_count,
                self.actor.entity_call.call_count,
                self.actor.teleport.call_count,
            ),
        )

    def test_11_fall_level_up_and_new_area(self):
        self.c.fall((1, 2, 3), 0.5)
        sent = self.level_up()
        self.assertTrue(self.c.dead)
        self.assertEqual((sent["hp"], sent["shield"]), (0.0, 0.0))
        self.assertEqual(self.c.life, {"hp": 0.0, "shield": 0.0})
        self.actor.spaceno = 12
        with patch.object(self.combat, "table", return_value={}):
            self.c.arrive()
        self.c.revive()
        self.assertEqual(self.c.life, {"hp": 97.0, "shield": 23.0})
        self.assertFalse(self.c.dead)
        self.actor.teleport.assert_not_called()
        events = [
            call.args[1]
            for call in self.actor.entity_call.call_args_list
            if call.args[0] == "State.Handle"
        ]
        self.assertEqual(events, [self.combat.STATE_DIE, self.combat.STATE_REBORN])

    def test_12_transactional_claim_level_up_while_dead_and_rollback(self):
        store = _MemoryStore()
        combat_mod, rewards_mod = load_modules(store)
        clock = 100.0
        self.enterContext(patch.object(combat_mod, "time", SimpleNamespace(monotonic=lambda: clock)))
        actor = SimpleNamespace(
            arrived=True,
            avatar=store.roles["A"],
            avatar_id=b"A",
            abilities=SimpleNamespace(guard=1.0, leave=Mock()),
            entity_call=Mock(),
            teleport=Mock(),
            set_props=Mock(),
            set_attr=Mock(),
            log=Mock(),
            back=None,
            enemies=SimpleNamespace(safe=(7, 8, 9)),
            yaw=0.25,
            weapons={},
        )
        fight = actor.combat = combat_mod.Combat(actor)
        fight.props()
        rew = rewards_mod.Rewards(actor)
        rew.props({"Role_roleData": {}, "Backpack_weaponData": {}})

        fight.bullets[1] = SimpleNamespace(
            eid=b"dummy", gun=SimpleNamespace(damage=1e6, skill=1), prefab_id=2
        )
        fight.hit(1)
        self.assertTrue(fight.dead)
        actor.set_props.reset_mock()

        # Interrupted save must roll back team level and never touch combat maxima/bars.
        store.interrupt = True
        with self.assertRaisesRegex(OSError, "save interrupted"):
            rew.open_box({"entityRewardIndex": 1})
        self.assertEqual(actor.avatar["teamLevel"], 1)
        self.assertEqual(fight.full, {"hp": 73.0, "shield": 17.0})
        self.assertEqual(fight.life, {"hp": 0.0, "shield": 0.0})
        actor.set_props.assert_not_called()

        # Successful claim runs _ClaimUpdates.refresh_level() after save: update maxima, keep 0/0 while dead.
        store.interrupt = False
        rew.open_box({"entityRewardIndex": 1})
        self.assertEqual(store.writes, 1)
        self.assertEqual(actor.avatar["teamLevel"], 2)
        self.assertTrue(fight.dead)
        self.assertEqual(fight.full, {"hp": 97.0, "shield": 23.0})
        self.assertEqual(fight.life, {"hp": 0.0, "shield": 0.0})
        health_updates = [
            call.args[1]
            for call in actor.set_props.call_args_list
            if "maxhp" in call.args[1]
        ]
        self.assertEqual(len(health_updates), 1)
        self.assertEqual((health_updates[0]["hp"], health_updates[0]["shield"]), (0.0, 0.0))
        self.assertEqual((health_updates[0]["maxhp"], health_updates[0]["maxshield"]), (97.0, 23.0))

        # Revival restores the new level maxima once.
        fight.revive()
        self.assertFalse(fight.dead)
        self.assertEqual(fight.life, {"hp": 97.0, "shield": 23.0})

    def test_13_tick_does_not_regenerate_while_dead_after_level_up(self):
        self.lethal_hit()
        self.level_up()
        self.c.tick(self.clock + 5.0)
        self.c.tick(self.clock + 10.0)
        self.assertTrue(self.c.dead)
        self.assertIsNone(self.c.recovery_at)
        self.assertEqual(self.c.life, {"hp": 0.0, "shield": 0.0})
        self.full = self.c.full.copy()
        self.expect_return((self.actor.enemies.safe, self.actor.yaw))

        # After revival and protection expiry, a non-lethal hit regenerates cleanly toward the new maxima.
        self.assertEqual(self.c.recovery, {"hp": 50.0, "shield": 125.0})
        self.clock += self.combat.SAFE + 1.0
        self.c.bullets[5] = SimpleNamespace(gun=SimpleNamespace(damage=10.0))
        self.c.hit(5)
        self.assertEqual(self.c.life, {"hp": 97.0, "shield": 13.0})
        self.c.tick(self.clock + self.combat.SHIELD_AFTER)
        self.c.tick(self.clock + self.combat.SHIELD_AFTER + 0.04)
        self.assertAlmostEqual(self.c.life["shield"], 18.0)
        self.c.tick(self.clock + self.combat.SHIELD_AFTER + 0.10)
        self.assertEqual(self.c.life["shield"], 23.0)

    def test_14_level_up_preserves_switched_character_recovery_rate(self):
        self.actor.characters = SimpleNamespace(role="h102")
        self.actor.avatar = {"teamLevel": 1, "teamExp": 0}
        self.actor.combat = self.c
        levels = {1: {"exp": 10}, 2: {"exp": 20}}
        tables = {
            "RoleTeamLevelData": {"2": {"baseHp": 97, "baseShield": 23}},
            "RoleData": {
                "h308": {"hpAutoRecover": 50.0, "shieldAutoRecover": 125.0},
                "h102": {"hpAutoRecover": 80.0, "shieldAutoRecover": 200.0},
            },
        }
        with patch.object(self.rewards_mod, "team_levels", return_value=levels), \
                patch.object(self.rewards_mod, "reward_level", return_value=2), \
                patch.object(self.combat, "table", side_effect=lambda key: tables.get(key, {})):
            self.c.recover("h102")
            self.lethal_hit()
            self.rewards_mod.Rewards(self.actor).team_xp(10)
        self.assertEqual(self.c.recovery, {"hp": 80.0, "shield": 200.0})
        self.assertEqual(self.c.life, {"hp": 0.0, "shield": 0.0})

    def test_15_stale_revive_during_travel_is_ignored_until_arrival(self):
        self.lethal_hit()
        self.assertIsNotNone(self.c.back)
        # Travel starts (enter_space sets arrived=False before Space B finishes loading).
        self.actor.arrived = False
        self.c.revive()
        self.assertTrue(self.c.dead)
        self.actor.teleport.assert_not_called()
        states = [
            call.args[1]
            for call in self.actor.entity_call.call_args_list
            if call.args[0] == "State.Handle"
        ]
        self.assertEqual(states, [self.combat.STATE_DIE])
        # Arrival in Space B stands the player up once and clears stale respawn target.
        self.actor.arrived = True
        self.actor.spaceno = 12
        with patch.object(self.combat, "table", return_value={}):
            self.c.arrive()
        self.assertFalse(self.c.dead)
        self.assertIsNone(self.c.back)
        self.assertEqual(self.c.life, self.full)
        self.c.revive()
        self.actor.teleport.assert_not_called()

    def test_16_lethal_hit_without_safe_spot_falls_back_cleanly(self):
        # Neither mission checkpoint nor enemies.safe is populated yet: fall back to current position.
        self.actor.back = None
        self.actor.enemies.safe = None
        self.actor.position = (11.0, 12.0, 13.0)
        self.lethal_hit()
        self.assertEqual(self.c.back, ((11.0, 12.0, 13.0), self.actor.yaw))
        self.expect_return(((11.0, 12.0, 13.0), self.actor.yaw))

        # Even if position is None, fall back to session.way_back() without crashing or stranding dead.
        self.clock += self.combat.SAFE + 1.0
        self.actor.position = None
        self.actor.way_back = Mock(return_value=([4.0, 5.0, 6.0], 0.75))
        self.actor.teleport.reset_mock()
        self.actor.abilities.leave.reset_mock()
        self.actor.entity_call.reset_mock()
        self.lethal_hit()
        self.actor.way_back.assert_called_once()
        self.expect_return(([4.0, 5.0, 6.0], 0.75))

    def test_17_hit_ignored_while_not_arrived_and_nonfinite_damage_or_heal_rejected(self):
        # Hit during teleport/travel (arrived=False) must not damage or kill.
        self.actor.arrived = False
        self.c.bullets[10] = SimpleNamespace(eid=b"dummy", gun=SimpleNamespace(damage=1e6, skill=1), prefab_id=2)
        self.c.hit(10)
        self.assertFalse(self.c.dead)
        self.assertEqual(self.c.life, self.full)
        self.actor.set_props.assert_not_called()

        # Non-finite or negative damage must not corrupt hp/shield or update hurt.
        self.actor.arrived = True
        for bad_damage in (math.nan, math.inf, -math.inf, -5.0):
            self.c.bullets[11] = SimpleNamespace(
                eid=b"dummy", gun=SimpleNamespace(damage=bad_damage, skill=1), prefab_id=2
            )
            self.c.hit(11)
            self.assertFalse(self.c.dead)
            self.assertEqual(self.c.life, self.full)
            self.assertEqual(self.c.hurt, 0.0)

        # Negative or non-finite heal must not reduce or corrupt hp.
        self.c.life["hp"] = 50.0
        for bad_heal in (-10.0, math.nan, math.inf, -math.inf):
            self.c.heal(bad_heal)
            self.assertEqual(self.c.life["hp"], 50.0)
        self.c.heal(10.0)
        self.assertEqual(self.c.life["hp"], 60.0)

    def test_18_tick_with_none_position_or_full_health_is_safe(self):
        self.actor.position = None
        self.c.tick(self.clock + 10.0)
        self.assertFalse(self.c.dead)
        self.actor.set_props.assert_not_called()

        # Steady-state ticks at full health/shield emit no property updates.
        self.actor.position = (0.0, 10.0, 0.0)
        self.c.tick(self.clock + 11.0)
        self.c.tick(self.clock + 12.0)
        self.actor.set_props.assert_not_called()

    def test_19_box_collection_level_up_while_dead_keeps_zero_bars(self):
        store = _MemoryStore()
        combat_mod, rewards_mod = load_modules(store)
        clock = 100.0
        self.enterContext(patch.object(combat_mod, "time", SimpleNamespace(monotonic=lambda: clock)))
        actor = SimpleNamespace(
            arrived=True,
            avatar=store.roles["A"],
            avatar_id=b"A",
            characters=SimpleNamespace(role="h308"),
            abilities=SimpleNamespace(guard=1.0, leave=Mock()),
            entity_call=Mock(),
            teleport=Mock(),
            set_props=Mock(),
            set_attr=Mock(),
            log=Mock(),
            back=None,
            enemies=SimpleNamespace(safe=(7, 8, 9)),
            yaw=0.25,
            weapons={},
        )
        fight = actor.combat = combat_mod.Combat(actor)
        fight.props()
        rew = rewards_mod.Rewards(actor)
        rew.props({"Role_roleData": {}, "Backpack_weaponData": {}})
        fight.bullets[1] = SimpleNamespace(eid=b"dummy", gun=SimpleNamespace(damage=1e6, skill=1), prefab_id=2)
        fight.hit(1)
        actor.set_props.reset_mock()

        marked = []
        notify = rew.save_box({"entityRewardIndex": 1}, save_step=True)
        notify(lambda: marked.append("collected"))
        self.assertEqual(marked, ["collected"])
        self.assertEqual(store.writes, 1)
        self.assertTrue(fight.dead)
        self.assertEqual(fight.full, {"hp": 97.0, "shield": 23.0})
        self.assertEqual(fight.life, {"hp": 0.0, "shield": 0.0})


if __name__ == "__main__":
    unittest.main()
