"""Combat and enemy AI state, travel cleanup, door entry, and staged spawn guards. -G

The real modules and a real session without a transport (see _session_fixture.py); the tables are synthetic."""
import os
import random
import struct
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, call, patch

from _session_fixture import make_session, use_loop, use_server


def synthetic_tables():
    return {
        "CombatSceneData": {"default": {"monsterDifficulty": ["1"], "attackMulti1": [1.0]}},
        "MonsterDifficultyConfigData": {
            "std": {"1": {"Property": {"initMaxHpRatio": 1.0, "initSkillAttackRatio": 1.0}}},
        },
        "MonsterLevelGrowthData": {"1": {"1": {"baseHp": [100.0], "baseSkillAttack": [0.0]}}},
        "BasePrefab/MonsterPrefab": {
            "unarmed": {"numericTier": 1, "DifficultyTemplate": "std", "Property": {}, "weaponIDList": []},
            "armed": {
                "numericTier": 1, "DifficultyTemplate": "std", "Property": {},
                "weaponIDList": ["w1"], "Skill": {"shootSkillID": ["s1"]},
            },
        },
        "WeaponData": {"w1": {"absoluteDistance": [0.0, 40.0]}},
        "BulletData": {"10": {"maxHitDamage": 10.0}},
        "SunshineData/MonsterSkillData/s1": {
            "skillData": {"totalTime": {"mainTrackList": 0.25}},
            "skillList": {"mainTrackList": [{"Type": "NonPlayerCreateBullet", "frameId": 1, "bulletID": 10}]},
        },
    }


class EnemyCombatStateTests(unittest.TestCase):
    def setUp(self):
        self.tables = synthetic_tables()
        self.gate = use_server(self, tables=self.tables)
        import combat
        import enemies
        import prologue

        self.combat, self.enemies, self.prologue = combat, enemies, prologue
        self.now = 100.0
        self.enterContext(patch.object(enemies, "time", SimpleNamespace(monotonic=lambda: self.now, time=time.time)))
        self.loop = use_loop(self)

    def session(self):
        """A player who stands in a place. s.told: his entity calls with the entity that each one is for."""
        s = make_session(self.gate, {"teamLevel": 1}, b"player")
        s.told = []
        s.entity_call = lambda name, *args, eid=None: s.told.append((name, eid, args))
        s.position, s.arrived = (0.0, 0.0, 0.0), True
        s.combat.props()
        s.combat.life = {"shield": 50.0, "hp": 100.0}
        s.combat.full = {"shield": 50.0, "hp": 100.0}
        return s

    def ask_states(self, s, eid):
        """The client has created an entity and asks what it is doing."""
        s.cs_State__GetStateDataFromClient(s.avatar_id, eid.decode())

    def alive_replies(self, s, eid):
        return [told for told in s.told
                if told[0] == "State.SyncStateData" and told[1] == eid and "Alive" in told[2][1].get("activeStateKeys", [])]

    def moves(self, s, eid):
        return sum(1 for name, who, args in s.told
                   if name == "State.HandleFromRPC" and who == eid and args[0] == self.enemies.MOVE_NORMAL)

    def test_leave_clears_grouped_direct_and_full_health_while_preserving_unrelated(self):
        s = self.session()
        s.guids[b"npc"] = 2
        s.in_space[b"npc"] = b"npc-frame"
        s.people.add(b"npc")
        s.full[b"unrelated"] = 777.0
        s.places[b"unrelated"] = [9.0, 9.0, 9.0]
        s.guids[b"unrelated"] = 99
        s.in_space[b"unrelated"] = b"keep"

        patrol_id = s.enemies.add("armed", [5.0, 0.0, 0.0], 0.0, 100.0)
        direct_id = s.create_monster("unarmed", [1.0, 0.0, 0.0], hp=75.0)
        pending_id = s.create_monster("unarmed", [2.0, 0.0, 0.0], hp=0.0)
        # A turret is an entity of its own that belongs to its tank
        turret_id = s.create_in_space("CompositeMonster", {}, [5.0, 0.0, 0.0])
        s.parts[turret_id] = patrol_id, "unarmed"
        shooter = s.enemies.find(patrol_id)
        old_shot = next(s.combat.numbers)
        s.combat.enemies.append(shooter)
        s.combat.bullets[old_shot] = shooter, 5.0, "s1"
        for created in (patrol_id, direct_id, pending_id, turret_id):
            self.assertIn(created, s.guids)
            self.assertIn(created, s.in_space)

        s.enemies.leave()
        s.enemies.leave()

        self.assertEqual(s.enemies.groups, [])
        self.assertEqual(s.monsters, {})
        self.assertEqual(s.parts, {})
        self.assertEqual(s.combat.bullets, {})
        self.assertEqual(s.combat.enemies, [])
        for departed in (patrol_id, direct_id, pending_id, turret_id):
            self.assertNotIn(departed, s.full)
            self.assertNotIn(departed, s.places)
            self.assertNotIn(departed, s.guids)
            self.assertNotIn(departed, s.in_space)
        self.assertEqual(s.full, {b"unrelated": 777.0})
        self.assertEqual(s.places, {b"unrelated": [9.0, 9.0, 9.0]})
        self.assertEqual(s.guids, {b"player": 1, b"npc": 2, b"unrelated": 99})
        self.assertEqual(s.in_space, {b"npc": b"npc-frame", b"unrelated": b"keep"})

        # Late projectile report is discarded and fresh numbering still works.
        s.combat.hit(old_shot)
        self.assertEqual(s.combat.life["shield"], 50.0)
        fresh_shot = next(s.combat.numbers)
        self.assertNotEqual(old_shot, fresh_shot)
        s.combat.bullets[fresh_shot] = shooter, 5.0, "s1"
        s.combat.hit(old_shot)
        s.combat.hit(fresh_shot)
        self.assertEqual(s.combat.life["shield"], 45.0)

    def test_dead_monster_state_request_emits_no_alive_reply_before_delayed_removal(self):
        s = self.session()
        eid = s.enemies.add("unarmed", [5.0, 0.0, 0.0], 0.0, 100.0)
        self.ask_states(s, eid)
        self.assertEqual(len(self.alive_replies(s, eid)), 1)

        s.damage(eid, {}, 100.0)
        self.assertEqual(s.monsters[eid], 0.0)
        self.assertEqual(self.loop.scheduled, [(6, s.remove_entity, (eid,))])
        before = len(s.told)
        self.ask_states(s, eid)
        s.monster_state(s.avatar_id, eid)
        self.assertEqual(s.told[before:], [])

        self.loop.run()
        self.assertNotIn(eid, s.monsters)
        self.assertNotIn(eid, s.full)
        self.ask_states(s, eid)  # a late request for one that is gone: nobody answers it
        self.assertEqual(s.told[before:], [])

    def test_door_entrant_normal_run_and_defeated_before_ready_emits_no_alive_or_run(self):
        enemies = self.enemies
        self.enterContext(patch.object(enemies, "position_info", lambda *args: b"pos"))
        random.seed(244)
        s = self.session()
        start, finish = [0.0, 0.0, 0.0], [4.0, 0.0, 0.0]
        run = enemies.speeds("unarmed")[enemies.RUN]

        living = s.enemies.add("unarmed", finish, 0.0, 100.0, door=start)
        self.assertEqual(s.places[living], start)
        self.assertEqual(self.moves(s, living), 0)
        self.ask_states(s, living)
        self.assertEqual(len(self.alive_replies(s, living)), 1)
        self.assertEqual(self.moves(s, living), 1)

        self.now += enemies.STEP
        s.enemies.tick()
        self.assertAlmostEqual(s.places[living][0], run * enemies.STEP)
        for _ in range(10):
            self.now += enemies.STEP
            s.enemies.tick()
        self.assertEqual(s.places[living], finish)
        self.assertEqual(s.enemies.find(living).way, [])
        self.assertIsNone(s.enemies.find(living).post)

        defeated = s.enemies.add("unarmed", finish, 0.0, 100.0, door=start)
        s.damage(defeated, {}, 100.0)
        self.assertEqual(s.monsters[defeated], 0.0)
        before = len(s.told)
        self.ask_states(s, defeated)
        s.monster_state(s.avatar_id, defeated)
        s.enemies.ready(defeated)
        self.assertEqual(s.told[before:], [])
        self.assertEqual(self.moves(s, defeated), 0)
        self.assertEqual(s.enemies.find(defeated).way, [])
        self.assertEqual(s.monsters[living], 100.0)

    def test_enter_stages_gun_and_health_across_rows_without_partial_group_or_wave_loss(self):
        s = self.session()
        existing = s.enemies.add("unarmed", [0.0, 0.0, 0.0], 0.0, 303.0)
        s.fight = [existing]
        # As in the story of a mission: (prefab, place, direction, health)
        wave1 = [("unarmed", (1.0, 0.0, 0.0), 0.0, 77.0), ("armed", (2.0, 0.0, 0.0), 0.0, 64.0)]
        wave2 = [("unarmed", (3.0, 0.0, 0.0), 0.0, 50.0)]
        s.to_come = [(0.9, wave1), (0.2, wave2)]
        entities = dict(s.in_space)

        real_gun = self.combat.gun

        def fail_second_row(prefab, scene, level):
            if prefab == "armed":
                raise IndexError("injected gun lookup failure")
            return real_gun(prefab, scene, level)

        with patch.object(self.prologue.combat, "gun", side_effect=fail_second_row):
            with self.assertRaises(IndexError):
                s.damage(existing, {}, 100.0)

        # Row 1 must not have been partially added, and neither wave was lost.
        self.assertEqual([e.eid for g in s.enemies.groups for e in g.members], [existing])
        self.assertEqual(set(s.monsters), {existing})
        self.assertEqual(set(s.full), {existing})
        self.assertEqual(s.in_space, entities)
        self.assertEqual(s.helpers, [])
        self.assertEqual(len(s.to_come), 2)

        # Repairing the lookup retries cleanly without duplicates.
        s.damage(existing, {}, 1.0)
        ids = [e.eid for g in s.enemies.groups for e in g.members]
        self.assertEqual(len(ids), 3)
        self.assertEqual(ids[0], existing)
        self.assertEqual(s.helpers, ids[1:])
        self.assertEqual([s.monsters[eid] for eid in ids[1:]], [77.0, 64.0])
        self.assertEqual(len(s.to_come), 1)
        self.assertIs(s.to_come[0][1], wave2)

    def test_tick_drops_despawned_and_removed_alerted_enemies_from_watch_list_and_keeps_corpses(self):
        enemies = self.enemies
        # Case A: open-world alerted group despawned beyond FAR must leave combat.enemies.
        s = self.session()
        g = enemies.Group(["unarmed"], [5.0, 0.0, 0.0], 0.0)
        eid = s.create_monster("unarmed", [5.0, 0.0, 0.0], 0.0, 100.0)
        enemy = enemies.Enemy(eid, "unarmed", [5.0, 0.0, 0.0], 0.0, s.combat)
        g.members.append(enemy)
        g.alert = True
        s.enemies.groups.append(g)
        s.combat.watch([enemy])
        s.position = (200.0, 0.0, 0.0)
        self.now += enemies.STEP
        s.enemies.tick()
        self.assertEqual(g.members, [])
        self.assertEqual(s.combat.enemies, [])
        self.assertIsNone(s.enemies.find(eid))
        self.assertEqual(s.sent_of("set_props")[-1], (b"player", {"SkillLite_assistReportList": []}))

        # Case B: alerted once-group defeated and removed must not stay in combat.enemies.
        s2 = self.session()
        eid2 = s2.enemies.add("unarmed", [5.0, 0.0, 0.0], 0.0, 100.0)
        e2 = s2.enemies.find(eid2)
        s2.enemies.groups[0].alert = True
        s2.enemies.groups[0].changed = self.now
        s2.combat.watch([e2])
        # The corpse lies there until it is removed: the client still reports for it, and the list is not told again
        s2.monsters[eid2] = 0.0
        told = len(s2.sent_of("set_props"))
        self.now += enemies.STEP
        s2.enemies.tick()
        self.assertEqual(s2.combat.enemies, [e2])
        self.assertEqual(len(s2.sent_of("set_props")), told)
        s2.remove_entity(eid2)
        self.now += enemies.STEP
        s2.enemies.tick()
        self.assertEqual(s2.enemies.groups, [])
        self.assertEqual(s2.combat.enemies, [])
        self.assertIsNone(s2.enemies.find(eid2))
        self.assertEqual(s2.sent_of("set_props")[-1], (b"player", {"SkillLite_assistReportList": []}))

    def test_notice_skips_dead_corpses_awaiting_delayed_removal(self):
        s = self.session()
        living_id = s.enemies.add("unarmed", [5.0, 0.0, 0.0], 0.0, 100.0)
        corpse_id = s.create_monster("unarmed", [6.0, 0.0, 0.0], 0.0, 0.0)
        corpse = self.enemies.Enemy(corpse_id, "unarmed", [6.0, 0.0, 0.0], 0.0, s.combat)
        s.enemies.groups[0].members.append(corpse)
        s.sent.clear()
        s.enemies.notice(s.enemies.groups[0], True)
        self.assertEqual([eid for eid, _ in s.sent_of("set_props")], [living_id])

    def test_combat_hit_guards_empty_life_unknown_bullet_and_none_safe_spawn(self):
        s = self.session()
        shooter = s.enemies.find(s.enemies.add("armed", [5.0, 0.0, 0.0], 0.0, 100.0))
        s.combat.life = {}  # before the login has given him his health
        s.combat.bullets[1] = shooter, 10.0, "s1"
        s.combat.hit(1)
        self.assertFalse(s.combat.dead)
        self.assertEqual(s.combat.life, {})

        # A report for a shot that nobody has fired (or that has hit already) costs nothing
        s.combat.life = {"hp": 50.0, "shield": 0.0}
        s.combat.hit(1)
        s.combat.hit(2)
        self.assertFalse(s.combat.dead)
        self.assertEqual(s.combat.life, {"hp": 50.0, "shield": 0.0})

        s.enemies.safe = None
        s.back = None
        s.position = (3.0, 4.0, 5.0)
        s.combat.bullets[3] = shooter, 500.0, "s1"
        s.combat.hit(3)
        self.assertTrue(s.combat.dead)
        self.assertEqual(s.combat.back[0], (3.0, 4.0, 5.0))

    def test_position_info_wire_exact(self):
        # Verify precompiled position_info packing matches original struct encoding byte-for-byte.
        enemies, pb_field = self.enemies, self.gate.pb_field
        with patch.object(enemies, "time", SimpleNamespace(time=lambda: 1234.567)):
            got = enemies.position_info(42, [1.25, -2.5, 3.75], 0.5, 7.0)
        floats = lambda *v: b"".join(struct.pack("<Bf", i << 3 | 5, x) for i, x in enumerate(v, 1))
        want = (pb_field(1, 42) + pb_field(4, floats(1.25, -2.5, 3.75)) +
                pb_field(5, floats(0.5)) + struct.pack("<Bf", 6 << 3 | 5, 7.0) +
                pb_field(7, int(1234.567 * 1000) % 0x8000))
        self.assertTrue(pb_field(1, 42))
        self.assertEqual(got, want)

    def test_find_tracks_add_direct_append_remove_and_leave(self):
        enemies = self.enemies
        s = self.session()
        e1_id = s.enemies.add("unarmed", [1.0, 0.0, 0.0], 0.0, 100.0)
        self.assertIsNotNone(s.enemies.find(e1_id))
        manual_group = enemies.Group(["unarmed"], [2.0, 0.0, 0.0], 0.0)
        e2_id = s.create_monster("unarmed", [2.0, 0.0, 0.0], 0.0, 100.0)
        e2 = enemies.Enemy(e2_id, "unarmed", [2.0, 0.0, 0.0], 0.0, s.combat)
        turret = enemies.Enemy(b"turret", "unarmed", e2.pos, 0.0, s.combat)
        e2.parts.append(turret)
        manual_group.members.append(e2)
        s.enemies.groups.append(manual_group)
        self.assertIs(s.enemies.find(e2_id), e2)
        self.assertIs(s.enemies.find(b"turret"), turret)
        s.enemies.remove(manual_group)
        self.assertIsNone(s.enemies.find(e2_id))
        self.assertIsNone(s.enemies.find(b"turret"))
        self.assertNotIn(e2_id, s.monsters)
        s.enemies.leave()
        self.assertIsNone(s.enemies.find(e1_id))

    def test_arrive_drgate_levels_queues_the_quest_scripts_and_loads_each_once(self):
        enemies = self.enemies
        self.tables["TaskData"] = {"10001": {}, "10002": {}}
        s = self.session()
        s.quests.load = Mock()
        # Without DRGATE_LEVELS nothing is queued
        s.enemies.arrive()
        self.assertEqual(s.enemies.scripts, [])
        s.quests.load.assert_not_called()

        with patch.dict(os.environ, {"DRGATE_LEVELS": "1"}):
            s.enemies.arrive()
        self.assertEqual(s.enemies.scripts[-2:], [[10001, 10002], enemies.CONVERSATIONS])
        s.quests.load.assert_not_called()

        # The client is asked for them one after the other, the first quest (quests.FIRST) among them, each one once
        import quests
        self.assertEqual(quests.FIRST, 10001)
        s.enemies.load_level(self.now)
        self.assertEqual(s.enemies.scripts[-1], [10001, 10002])
        s.quests.load.assert_not_called()
        s.enemies.load_level(self.now)
        self.assertEqual(s.quests.load.call_args_list, [call(10001), call(10002)])
        self.assertNotIn([10001, 10002], s.enemies.scripts)


if __name__ == "__main__":
    unittest.main()
