"""Combat and enemy AI state, travel cleanup, door entry, and staged spawn guards. -G"""
import asyncio
from pathlib import Path
import random
import sys
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


SERVER = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(SERVER), *sys.path]), patch.dict(
        sys.modules, gate=SimpleNamespace(pb_field=lambda *args: b"", game_table=lambda *args: {})):
    import combat
    import enemies
    import prologue


class FakeLoop:
    def __init__(self):
        self.pending = []

    def call_later(self, delay, fn, *args):
        self.pending.append((delay, fn, args))

    def run_all(self):
        while self.pending:
            _, fn, args = self.pending.pop(0)
            fn(*args)


def make_session(now_box):
    session = object.__new__(prologue.Prologue)
    session.prologue_init()
    session.avatar_id = b"player"
    session.avatar = {"teamLevel": 1}
    session.dungeon = None
    session.spaceno = 100399
    session.position = (0.0, 0.0, 0.0)
    session.arrived = True
    session.yaw = 0.0
    session.guids = {b"player": 1, b"npc": 2}
    session.in_space = {b"npc": b"npc-frame"}
    session.people = {b"npc"}
    session.calls = []
    session.props = []
    session.combat = combat.Combat(session)
    session.combat.life = {"shield": 50.0, "hp": 100.0}
    session.combat.full = {"shield": 50.0, "hp": 100.0}
    session.abilities = SimpleNamespace(guard=1.0, leave=Mock())
    session.rewards = SimpleNamespace(leave=Mock())
    session.enemies = enemies.Enemies(session)

    def set_props(eid, props):
        session.props.append((eid, props))

    def entity_call(name, *args, eid=None):
        session.calls.append((name, eid, args))

    session.set_props = set_props
    session.entity_call = entity_call
    session.call = Mock()

    next_id = [0]

    def create_monster(prefab_id, position, yaw=0.0, hp=100.0, camp=3):
        next_id[0] += 1
        eid = f"m{next_id[0]}".encode()
        session.guids[eid] = 100 + next_id[0]
        session.in_space[eid] = b"monster-frame"
        session.monsters[eid] = session.full[eid] = hp
        session.places[eid] = list(position)
        return eid

    session.create_monster = create_monster
    return session


class EnemyCombatStateTests(unittest.TestCase):
    def setUp(self):
        combat.gun.cache_clear()
        combat.weak_spots.cache_clear()
        self.tables = {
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
                "skillList": [{"Type": "NonPlayerCreateBullet", "frameId": 1, "bulletID": 10}],
            },
        }
        self.enterContext(patch.object(combat, "table", side_effect=lambda name: self.tables.get(name, {})))

    def test_leave_clears_grouped_direct_and_full_health_while_preserving_unrelated(self):
        now = [100.0]
        s = make_session(now)
        s.full[b"unrelated"] = 777.0
        s.places[b"unrelated"] = [9.0, 9.0, 9.0]
        s.guids[b"unrelated"] = 99
        s.in_space[b"unrelated"] = b"keep"

        patrol_id = s.enemies.add("armed", [5.0, 0.0, 0.0], 0.0, 100.0)
        direct_id = s.create_monster("unarmed", [1.0, 0.0, 0.0], hp=75.0)
        pending_id = s.create_monster("unarmed", [2.0, 0.0, 0.0], hp=0.0)
        old_shot = next(s.combat.numbers)
        s.combat.enemies.append(s.enemies.find(patrol_id))
        s.combat.bullets[old_shot] = s.enemies.find(patrol_id)

        s.enemies.leave()
        s.enemies.leave()

        self.assertEqual(s.enemies.groups, [])
        self.assertEqual(s.monsters, {})
        self.assertEqual(s.combat.bullets, {})
        self.assertEqual(s.combat.enemies, [])
        for departed in (patrol_id, direct_id, pending_id):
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
        s.combat.bullets[fresh_shot] = SimpleNamespace(gun=SimpleNamespace(damage=5.0))
        s.combat.hit(old_shot)
        s.combat.hit(fresh_shot)
        self.assertEqual(s.combat.life["shield"], 45.0)

    def test_dead_monster_state_request_emits_no_alive_reply_before_delayed_removal(self):
        now = [100.0]
        loop = FakeLoop()
        s = make_session(now)
        with patch.object(asyncio, "get_running_loop", return_value=loop):
            eid = s.enemies.add("unarmed", [5.0, 0.0, 0.0], 0.0, 100.0)
            s.monster_state(s.avatar_id, eid)
            alive_replies = [
                c for c in s.calls
                if c[0] == "State.SyncStateData" and c[1] == eid and "Alive" in c[2][1].get("activeStateKeys", [])
            ]
            self.assertEqual(len(alive_replies), 1)

            s.damage(eid, {}, 100.0)
            self.assertEqual(s.monsters[eid], 0.0)
            self.assertEqual(len(loop.pending), 1)
            before = len(s.calls)
            s.monster_state(s.avatar_id, eid)
            self.assertEqual(s.calls[before:], [])

            loop.run_all()
            self.assertNotIn(eid, s.monsters)
            self.assertNotIn(eid, s.full)
            s.monster_state(s.avatar_id, eid)
            self.assertEqual(s.calls[before:], [])

    def test_door_entrant_normal_run_and_defeated_before_ready_emits_no_alive_or_run(self):
        now = [100.0]
        loop = FakeLoop()
        clock = SimpleNamespace(monotonic=lambda: now[0])
        with patch.object(enemies, "time", clock), patch.object(enemies, "position_info", lambda *args: b"pos"), \
                patch.object(asyncio, "get_running_loop", return_value=loop):
            random.seed(244)
            s = make_session(now)
            start, finish = [0.0, 0.0, 0.0], [4.0, 0.0, 0.0]

            def moves(eid):
                return sum(1 for name, who, args in s.calls
                           if name == "State.HandleFromRPC" and who == eid and args[0] == enemies.MOVE_NORMAL)

            living = s.enemies.add("unarmed", finish, 0.0, 100.0, door=start)
            self.assertEqual(moves(living), 0)
            s.monster_state(s.avatar_id, living)
            s.enemies.ready(living)
            self.assertEqual(moves(living), 1)

            now[0] += enemies.STEP
            s.enemies.tick()
            self.assertAlmostEqual(s.places[living][0], enemies.RUN * enemies.STEP)
            for _ in range(10):
                now[0] += enemies.STEP
                s.enemies.tick()
            self.assertEqual(s.places[living], finish)
            self.assertIsNone(s.enemies.find(living).to)

            defeated = s.enemies.add("unarmed", finish, 0.0, 100.0, door=start)
            s.damage(defeated, {}, 100.0)
            self.assertEqual(s.monsters[defeated], 0.0)
            before = len(s.calls)
            s.monster_state(s.avatar_id, defeated)
            s.enemies.ready(defeated)
            self.assertEqual(s.calls[before:], [])
            self.assertEqual(moves(defeated), 0)
            self.assertEqual(s.monsters[living], 100.0)

    def test_enter_stages_gun_and_health_across_rows_without_partial_group_or_wave_loss(self):
        now = [100.0]
        s = make_session(now)
        existing = s.enemies.add("unarmed", [0.0, 0.0, 0.0], 0.0, 303.0)
        s.fight = [existing]
        wave1 = [("unarmed", [1.0, 0.0, 0.0], 0.0, 77.0), ("armed", [2.0, 0.0, 0.0], 0.0, 64.0)]
        wave2 = [("unarmed", [3.0, 0.0, 0.0], 0.0, 50.0)]
        s.to_come = [(0.9, wave1), (0.2, wave2)]

        real_gun = combat.gun

        def fail_second_row(prefab, scene, level):
            if prefab == "armed":
                raise IndexError("injected gun lookup failure")
            return real_gun(prefab, scene, level)

        with patch.object(prologue.combat, "gun", side_effect=fail_second_row):
            with self.assertRaises(IndexError):
                s.damage(existing, {}, 100.0)

        # Row 1 must not have been partially added, and neither wave was lost.
        self.assertEqual([e.eid for g in s.enemies.groups for e in g.members], [existing])
        self.assertEqual(set(s.monsters), {existing})
        self.assertEqual(set(s.full), {existing})
        self.assertEqual(len(s.to_come), 2)

        # Repairing the lookup retries cleanly without duplicates.
        s.damage(existing, {}, 1.0)
        ids = [e.eid for g in s.enemies.groups for e in g.members]
        self.assertEqual(len(ids), 3)
        self.assertEqual(ids[0], existing)
        self.assertEqual([s.monsters[eid] for eid in ids[1:]], [77.0, 64.0])
        self.assertEqual(len(s.to_come), 1)
        self.assertIs(s.to_come[0][1], wave2)

    def test_tick_drops_despawned_and_dead_alerted_enemies_from_watch_list(self):
        now = [100.0]
        clock = SimpleNamespace(monotonic=lambda: now[0], time=lambda: 1000.0)
        with patch.object(enemies, "time", clock):
            # Case A: open-world alerted group despawned beyond FAR must leave combat.enemies.
            s = make_session(now)
            g = enemies.Group(["unarmed"], [5.0, 0.0, 0.0], 0.0)
            eid = s.create_monster("unarmed", [5.0, 0.0, 0.0], 0.0, 100.0)
            enemy = enemies.Enemy(eid, "unarmed", [5.0, 0.0, 0.0], 0.0, s.combat)
            g.members.append(enemy)
            g.alert = True
            s.enemies.groups.append(g)
            s.combat.watch([enemy])
            s.position = (200.0, 0.0, 0.0)
            now[0] += enemies.STEP
            s.enemies.tick()
            self.assertEqual(g.members, [])
            self.assertEqual(s.combat.enemies, [])
            self.assertIsNone(s.enemies.find(eid))

            # Case B: alerted once-group defeated and removed must not stay in combat.enemies.
            s2 = make_session(now)
            eid2 = s2.enemies.add("unarmed", [5.0, 0.0, 0.0], 0.0, 100.0)
            e2 = s2.enemies.find(eid2)
            s2.enemies.groups[0].alert = True
            s2.enemies.groups[0].changed = now[0]
            s2.combat.watch([e2])
            s2.remove_entity(eid2)
            now[0] += enemies.STEP
            s2.enemies.tick()
            self.assertEqual(s2.enemies.groups, [])
            self.assertEqual(s2.combat.enemies, [])
            self.assertIsNone(s2.enemies.find(eid2))

    def test_notice_skips_dead_corpses_awaiting_delayed_removal(self):
        now = [100.0]
        s = make_session(now)
        living_id = s.enemies.add("unarmed", [5.0, 0.0, 0.0], 0.0, 100.0)
        corpse_id = s.create_monster("unarmed", [6.0, 0.0, 0.0], 0.0, 0.0)
        corpse = enemies.Enemy(corpse_id, "unarmed", [6.0, 0.0, 0.0], 0.0, s.combat)
        s.enemies.groups[0].members.append(corpse)
        s.props.clear()
        s.enemies.notice(s.enemies.groups[0], True)
        self.assertEqual([eid for eid, _ in s.props], [living_id])

    def test_combat_hit_guards_empty_life_missing_gun_and_none_safe_spawn(self):
        now = [100.0]
        s = make_session(now)
        s.combat.life = {}
        s.combat.bullets[1] = SimpleNamespace(eid=b"m1", gun=SimpleNamespace(damage=10.0))
        s.combat.hit(1)
        self.assertFalse(s.combat.dead)

        s.combat.life = {"hp": 50.0, "shield": 0.0}
        s.combat.bullets[2] = SimpleNamespace(eid=b"m1", gun=None)
        s.combat.hit(2)
        self.assertFalse(s.combat.dead)

        s.enemies.safe = None
        s.back = None
        s.position = (3.0, 4.0, 5.0)
        s.combat.bullets[3] = SimpleNamespace(eid=b"m1", gun=SimpleNamespace(damage=500.0))
        s.combat.hit(3)
        self.assertTrue(s.combat.dead)
        self.assertEqual(s.combat.back[0], (3.0, 4.0, 5.0))

    def test_mark_enemy_handles_ungrouped_monster_and_position_info_wire_exact(self):
        now = [100.0]
        s = make_session(now)
        s.step = 6
        ungrouped = s.create_monster("unarmed", [1.0, 2.0, 3.0], 0.0, 100.0)
        s.fight = [ungrouped]
        s.mark_enemy()
        self.assertEqual(s.marked, ungrouped)

        # Verify precompiled position_info packing matches original struct encoding byte-for-byte.
        import struct
        with patch.object(enemies.time, "time", return_value=1234.567):
            got = enemies.position_info(42, [1.25, -2.5, 3.75], 0.5, 7.0)
            floats = lambda *v: b"".join(struct.pack("<Bf", i << 3 | 5, x) for i, x in enumerate(v, 1))
            want = (enemies.gate.pb_field(1, 42) + enemies.gate.pb_field(4, floats(1.25, -2.5, 3.75)) +
                    enemies.gate.pb_field(5, floats(0.5)) + struct.pack("<Bf", 6 << 3 | 5, 7.0) +
                    enemies.gate.pb_field(7, int(1234.567 * 1000) % 0x8000))
            self.assertEqual(got, want)

    def test_find_index_tracks_add_direct_append_remove_and_leave(self):
        now = [100.0]
        s = make_session(now)
        e1_id = s.enemies.add("unarmed", [1.0, 0.0, 0.0], 0.0, 100.0)
        self.assertIsNotNone(s.enemies.find(e1_id))
        manual_group = enemies.Group(["unarmed"], [2.0, 0.0, 0.0], 0.0)
        e2_id = s.create_monster("unarmed", [2.0, 0.0, 0.0], 0.0, 100.0)
        e2 = enemies.Enemy(e2_id, "unarmed", [2.0, 0.0, 0.0], 0.0, s.combat)
        manual_group.members.append(e2)
        s.enemies.groups.append(manual_group)
        self.assertIs(s.enemies.find(e2_id), e2)
        s.enemies.remove(manual_group)
        self.assertIsNone(s.enemies.find(e2_id))
        s.enemies.leave()
        self.assertIsNone(s.enemies.find(e1_id))

    def test_arrive_drgate_levels_loads_first_quest_and_guards_missing_quests(self):
        import os
        now = [100.0]
        s = make_session(now)
        # Stub without .quests must not crash under DRGATE_LEVELS=1.
        with patch.dict(os.environ, {"DRGATE_LEVELS": "1"}):
            s.enemies.arrive()
        self.assertTrue(s.enemies.scripts)

        # Real session with .quests invokes quests.load(quests.FIRST) only when script is missing.
        s.quests = SimpleNamespace(load=Mock())
        with patch.dict(os.environ, {"DRGATE_LEVELS": "1"}), patch.object(enemies.quests, "script", return_value={}):
            s.enemies.arrive()
        s.quests.load.assert_called_once_with(enemies.quests.FIRST)

        # Existing taskData_10001 script or active dungeon skips duplicate quest load.
        s.quests.load.reset_mock()
        with patch.dict(os.environ, {"DRGATE_LEVELS": "1"}), patch.object(enemies.quests, "script", return_value={"nodes": {}}):
            s.enemies.arrive()
        s.quests.load.assert_not_called()

        s.enemies.scripts = []
        s.dungeon = 602201
        with patch.dict(os.environ, {"DRGATE_LEVELS": "1"}), patch.object(enemies.quests, "script", return_value={}):
            s.enemies.arrive()
        s.quests.load.assert_not_called()
        self.assertEqual(s.enemies.scripts, [])


if __name__ == "__main__":
    unittest.main()
