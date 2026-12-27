"""Offline regression checks for player death, revives and respawning. No client or server needed. -G

The real modules and a real session without a transport (see _session_fixture.py); the tables are synthetic."""
import json
import math
import os
from pathlib import Path
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

from _session_fixture import make_session, serve_tables, use_loop, use_server


def synthetic_tables():
    return {
        "ItemData": {"11": {"itemType": 1}},
        "ItemTypeData": {"1": {"itemClass": "teamLevelExp"}},
        "ItemClassData": {},
        "DestBoxRewardData": {"1": {"rewardID": "xp_box"}},
        "RewardControlData": {"7": {"xp_box": {"limit": 1, "refreshType": 0}}},
        "RewardDetail": {"xp_box": {"a": {"dropID": "11", "dropWeight": 10}}},
        "RoleTeamLevelData": {
            "1": {"exp": 10, "baseHp": 73, "baseShield": 17, "rewardLevel": 1},
            "2": {"exp": 20, "baseHp": 97, "baseShield": 23, "rewardLevel": 2},
            # Level 3 only keeps level 2 from being the top one: XP above the top level goes to the season (its own save)
            "3": {"exp": 90, "baseHp": 120, "baseShield": 30, "rewardLevel": 3},
        },
        "RoleData": {
            "h308": {"hpAutoRecover": 50.0, "shieldAutoRecover": 125.0},
            "h102": {"hpAutoRecover": 80.0, "shieldAutoRecover": 200.0},
        },
    }


class PlayerRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.gate = gate = use_server(self)
        import combat
        import enemies

        self.combat, self.enemies_mod = combat, enemies
        self.tables = serve_tables(self, gate, synthetic_tables())
        self.clock = 100.0
        self.enterContext(patch.object(combat, "time", SimpleNamespace(monotonic=lambda: self.clock, time=time.time)))
        use_loop(self)

        self.db_path.write_text(json.dumps({"avatars": {
            "A": {"roleid": "A", "teamLevel": 1, "teamExp": 0, "pub_info": {"teamLevel": 1}}}}), encoding="utf-8")
        gate.DB = gate.GateDb(str(self.db_path))
        gate.DB.save()
        self.writes = 0
        self.interrupt = False
        real_replace = os.replace

        def guarded_replace(src, dst):
            is_primary = Path(dst).resolve() == self.db_path
            if is_primary and self.interrupt:
                raise OSError("save interrupted")
            real_replace(src, dst)
            if is_primary:
                self.writes += 1

        self.enterContext(patch.object(os, "replace", side_effect=guarded_replace))

        self.actor = actor = make_session(gate, gate.DB.data["avatars"]["A"])
        actor.arrived = True
        actor.yaw = 0.25
        actor.position = (0.0, 10.0, 0.0)
        actor.back = None
        actor.enemies.safe = (7, 8, 9)
        actor.teleport = Mock()
        actor.abilities.leave = Mock()
        self.c = actor.combat
        self.c.props()  # the login: the health of team level 1, and Wolf's pace
        self.full = {"hp": 73.0, "shield": 17.0}
        self.assertEqual(self.c.full, self.full)
        self.assertEqual(self.c.life, self.full)
        self.assertEqual(self.c.recovery, {"hp": 50.0, "shield": 125.0})
        self.c.recovery_at = self.clock
        # An enemy that stands where the player's artifacts neither help nor hurt
        self.shooter = enemies.Enemy(b"dummy", "2", (0.0, 10.0, 20.0), 0.0, self.c)
        actor.sent.clear()

    def bullet(self, number, damage):
        """A shot of the enemy that is in the air, as Combat.shoot leaves it."""
        self.c.bullets[number] = self.shooter, damage, 1

    def lethal_hit(self):
        self.bullet(1, 1e6)
        self.c.hit(1)
        self.assertTrue(self.c.dead)
        self.assertEqual(self.c.life["hp"], 0.0)
        self.assertEqual(self.c.life["shield"], 0.0)

    def states(self):
        return [args[0] for args in self.actor.calls("State.Handle")]

    def health_updates(self):
        return [props for _, props in self.actor.sent_of("set_props") if "maxhp" in props]

    def expect_return(self, destination):
        self.c.revive()
        self.c.revive()
        self.assertFalse(self.c.dead)
        self.assertIsNone(self.c.killer)
        self.assertEqual(self.c.life, self.full)
        self.actor.teleport.assert_called_once_with(*destination)
        self.actor.abilities.leave.assert_called_once()
        self.assertEqual(self.states(), [self.combat.STATE_DIE, self.combat.STATE_REBORN])

    def level_up(self):
        self.actor.rewards.team_xp(10)
        self.assertEqual(self.actor.avatar["teamLevel"], 2)
        self.assertEqual(self.c.full, {"hp": 97.0, "shield": 23.0})
        return self.health_updates()[-1]

    def test_01_hit_without_checkpoint(self):
        self.lethal_hit()
        self.c.report()
        dead_info = self.actor.calls("Revive.SyncDeadInfo")[-1][0]
        self.assertEqual(dead_info, {"pve": True, "skillID": 1, "elementType": 0, "killerInfo": {"id": "2"}})
        self.expect_return((self.actor.enemies.safe, self.actor.yaw))
        self.c.report()
        self.assertEqual(self.actor.calls("Revive.SyncDeadInfo")[-1][0], {"pve": True})

    def test_02_hit_at_checkpoint_drops_old_shots(self):
        self.actor.back = ((2, 5, 6), 0.75)
        self.bullet(2, 1e6)
        self.lethal_hit()
        self.assertFalse(self.c.bullets)
        self.expect_return(((2, 5, 6), 0.75))
        self.clock += self.combat.SAFE + 1.0
        self.c.hit(2)
        self.assertEqual(self.c.life, self.full)

    def test_03_no_revive_while_alive_or_fall_before_arrival(self):
        self.c.revive()
        self.actor.arrived = False
        self.c.fall((0, 0, 0), 0.0)
        self.assertFalse(self.c.dead)
        self.actor.teleport.assert_not_called()
        self.assertEqual(self.actor.sent_of("entity_call"), [])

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
        self.c.arrive()
        self.c.revive()
        self.actor.teleport.assert_not_called()
        self.assertFalse(self.c.dead)
        self.assertEqual(self.c.life, self.full)
        self.assertEqual(self.states(), [self.combat.STATE_DIE, self.combat.STATE_REBORN])

    def test_06_hit_during_and_after_protection(self):
        self.lethal_hit()
        self.expect_return((self.actor.enemies.safe, self.actor.yaw))
        self.clock += self.combat.SAFE / 2.0
        self.bullet(3, 1.0)
        self.c.hit(3)
        self.assertEqual(self.c.life, self.full)
        self.clock += self.combat.SAFE
        self.bullet(4, 1.0)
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
        self.assertEqual(fresh.actor.sent, [])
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
        self.bullet(3, 1.0)
        self.c.hit(3)
        self.assertEqual(self.c.life, self.full)
        self.clock = end
        self.bullet(4, 1.0)
        self.c.hit(4)
        self.assertLess(self.c.life["shield"], self.full["shield"])
        before = (self.c.life.copy(), self.c.hurt, len(self.actor.sent), self.actor.teleport.call_count)
        self.c.revive()
        self.assertEqual(before, (self.c.life, self.c.hurt, len(self.actor.sent), self.actor.teleport.call_count))

    def test_11_fall_level_up_and_new_area(self):
        self.c.fall((1, 2, 3), 0.5)
        sent = self.level_up()
        self.assertTrue(self.c.dead)
        self.assertEqual((sent["hp"], sent["shield"]), (0.0, 0.0))
        self.assertEqual(self.c.life, {"hp": 0.0, "shield": 0.0})
        self.actor.spaceno = 12
        self.c.arrive()
        self.c.revive()
        self.assertEqual(self.c.life, {"hp": 97.0, "shield": 23.0})
        self.assertFalse(self.c.dead)
        self.actor.teleport.assert_not_called()
        self.assertEqual(self.states(), [self.combat.STATE_DIE, self.combat.STATE_REBORN])

    def claimant(self):
        """The player as the login leaves him (Rewards.props), killed by a shot."""
        self.actor.rewards.props({"Role_roleData": {}, "Backpack_weaponData": {}})
        self.lethal_hit()
        self.actor.sent.clear()
        self.writes = 0
        return self.actor.rewards

    def test_12_transactional_claim_level_up_while_dead_and_rollback(self):
        fight, rew = self.c, self.claimant()

        # Interrupted save must roll back team level and never touch combat maxima/bars.
        self.interrupt = True
        with self.assertRaisesRegex(OSError, "save interrupted"):
            rew.open_box({"entityRewardIndex": 1})
        self.assertEqual(self.actor.avatar["teamLevel"], 1)
        self.assertEqual(self.gate.DB.data["avatars"]["A"]["teamLevel"], 1)
        self.assertEqual(fight.full, {"hp": 73.0, "shield": 17.0})
        self.assertEqual(fight.life, {"hp": 0.0, "shield": 0.0})
        self.assertEqual(self.actor.sent_of("set_props"), [])

        # Successful claim refreshes the level after the save: update maxima, keep 0/0 while dead.
        self.interrupt = False
        rew.open_box({"entityRewardIndex": 1})
        self.assertEqual(self.writes, 1)
        self.assertEqual(self.actor.avatar["teamLevel"], 2)
        self.assertEqual(json.loads(self.db_path.read_text(encoding="utf-8"))["avatars"]["A"]["teamLevel"], 2)
        self.assertTrue(fight.dead)
        self.assertEqual(fight.full, {"hp": 97.0, "shield": 23.0})
        self.assertEqual(fight.life, {"hp": 0.0, "shield": 0.0})
        health_updates = self.health_updates()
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
        self.bullet(5, 10.0)
        self.c.hit(5)
        self.assertEqual(self.c.life, {"hp": 97.0, "shield": 13.0})
        self.c.tick(self.clock + self.combat.SHIELD_AFTER)
        self.c.tick(self.clock + self.combat.SHIELD_AFTER + 0.04)
        self.assertAlmostEqual(self.c.life["shield"], 18.0)
        self.c.tick(self.clock + self.combat.SHIELD_AFTER + 0.10)
        self.assertEqual(self.c.life["shield"], 23.0)

    def test_14_level_up_preserves_switched_character_recovery_rate(self):
        self.actor.characters.role = "h102"
        self.c.recover("h102")
        self.lethal_hit()
        self.level_up()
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
        self.assertEqual(self.states(), [self.combat.STATE_DIE])
        # Arrival in Space B stands the player up once and clears stale respawn target.
        self.actor.arrived = True
        self.actor.spaceno = 12
        self.c.arrive()
        self.assertFalse(self.c.dead)
        self.assertIsNone(self.c.back)
        self.assertEqual(self.c.life, self.full)
        self.c.revive()
        self.actor.teleport.assert_not_called()
        self.assertEqual(self.states(), [self.combat.STATE_DIE, self.combat.STATE_REBORN])

    def test_16_lethal_hit_without_safe_spot_falls_back_cleanly(self):
        # Neither mission checkpoint nor enemies.safe is populated yet: fall back to current position.
        self.actor.back = None
        self.actor.enemies.safe = None
        self.actor.position = (11.0, 12.0, 13.0)
        self.lethal_hit()
        self.assertEqual(self.c.back, ((11.0, 12.0, 13.0), self.actor.yaw))
        self.expect_return(((11.0, 12.0, 13.0), self.actor.yaw))

        # Even if position is None, fall back to session.way_back() without crashing or stranding dead. An enemy
        # only shoots at a player whose place is known, so this is a hit of the place itself (a trap, a storm).
        self.clock += self.combat.SAFE + 1.0
        self.actor.position = None
        self.actor.way_back = Mock(return_value=([4.0, 5.0, 6.0], 0.75))
        self.actor.teleport.reset_mock()
        self.actor.abilities.leave.reset_mock()
        self.actor.sent.clear()
        self.c.wound(None, 1e6, None)
        self.assertTrue(self.c.dead)
        self.assertEqual(self.c.life, {"hp": 0.0, "shield": 0.0})
        self.actor.way_back.assert_called_once()
        self.expect_return(([4.0, 5.0, 6.0], 0.75))

    def test_17_hit_ignored_while_not_arrived_and_nonfinite_damage_or_heal_rejected(self):
        # Hit during teleport/travel (arrived=False) must not damage or kill.
        self.assertEqual(self.c.hurt, 0.0)
        self.actor.arrived = False
        self.bullet(10, 1e6)
        self.c.hit(10)
        self.assertFalse(self.c.dead)
        self.assertEqual(self.c.life, self.full)
        self.assertEqual(self.actor.sent_of("set_props"), [])

        # Non-finite or negative damage must not corrupt hp/shield or update hurt.
        self.actor.arrived = True
        for bad_damage in (math.nan, math.inf, -math.inf, -5.0):
            self.bullet(11, bad_damage)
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
        # The ticker runs from the connection on. Until he stands in his first place there is no position
        # (enter_space sets it before the client can arrive): such a tick does nothing.
        self.actor.position, self.actor.arrived = None, False
        self.c.tick(self.clock + 10.0)
        self.assertFalse(self.c.dead)
        self.assertIsNone(self.c.recovery_at)
        self.assertEqual(self.actor.sent, [])

        # Steady-state ticks at full health/shield emit no property updates.
        self.actor.position, self.actor.arrived = (0.0, 10.0, 0.0), True
        self.c.tick(self.clock + 11.0)
        self.c.tick(self.clock + 12.0)
        self.assertEqual(self.actor.sent_of("set_props"), [])

    def test_19_box_collection_level_up_while_dead_keeps_zero_bars(self):
        fight, rew = self.c, self.claimant()

        marked = []
        notify = rew.save_box({"entityRewardIndex": 1}, save_step=True)
        notify(lambda: marked.append("collected"))
        self.assertEqual(marked, ["collected"])
        self.assertEqual(self.writes, 1)
        self.assertTrue(fight.dead)
        self.assertEqual(fight.full, {"hp": 97.0, "shield": 23.0})
        self.assertEqual(fight.life, {"hp": 0.0, "shield": 0.0})
        health_updates = self.health_updates()
        self.assertEqual(len(health_updates), 1)
        self.assertEqual((health_updates[0]["hp"], health_updates[0]["shield"]), (0.0, 0.0))


if __name__ == "__main__":
    unittest.main()
