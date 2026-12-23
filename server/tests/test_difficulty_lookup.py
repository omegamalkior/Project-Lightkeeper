"""Empty-rank lookup guard, staged spawn recovery, and travel cleanup checks. -G"""
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch


SERVER = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(SERVER), *sys.path]), patch.dict(
        sys.modules, gate=SimpleNamespace(pb_field=lambda *args: b"", game_table=lambda *args: {})):
    import combat
    import enemies
    import prologue


class DifficultyLookupTests(unittest.TestCase):
    def setUp(self):
        combat.gun.cache_clear()
        combat.weak_spots.cache_clear()
        self.tables = {
            "CombatSceneData": {
                "normal": {"monsterDifficulty": ["1", "2"], "attackMulti1": [1.0, 2.0]},
                "empty_diff": {"monsterDifficulty": [], "attackMulti1": []},
                "missing_diff": {},
            },
            "MonsterDifficultyConfigData": {
                "alpha": {
                    "1": {"Property": {"initMaxHpRatio": 1.0, "initSkillAttackRatio": 1.0}},
                    "2": {"Property": {"initMaxHpRatio": 2.0, "initSkillAttackRatio": 3.0}},
                },
                "beta": {
                    "1": {"Property": {"initMaxHpRatio": 4.0, "initSkillAttackRatio": 5.0}},
                },
            },
            "MonsterLevelGrowthData": {
                "1": {
                    "1": {"baseHp": [100.0], "baseSkillAttack": [0.0]},
                    "2": {"baseHp": [], "baseSkillAttack": []},
                },
            },
            "BasePrefab/MonsterPrefab": {
                "m_alpha": {
                    "numericTier": 1, "DifficultyTemplate": "alpha",
                    "weaponIDList": ["w1"], "Skill": {"shootSkillID": ["s1"]},
                },
                "m_beta": {
                    "numericTier": 1, "DifficultyTemplate": "beta",
                    "weaponIDList": ["w1"], "Skill": {"shootSkillID": ["s1"]},
                },
                "m_alpha_r2": {
                    "numericTier": 2, "DifficultyTemplate": "alpha",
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

    def test_empty_rank_lists_fall_back_without_index_error(self):
        self.assertEqual(combat.health("m_alpha", "empty_diff", 1), 100.0)
        self.assertEqual(combat.health("m_beta", "empty_diff", 1), 400.0)
        self.assertEqual(combat.health("m_alpha", "empty_diff", 2), 100.0)
        self.assertEqual(combat.health("m_beta", "missing_diff", 1), 400.0)
        gun_alpha = combat.gun("m_alpha", "empty_diff", 1)
        gun_beta = combat.gun("m_beta", "empty_diff", 1)
        self.assertEqual(gun_alpha.damage, 10.0)
        self.assertEqual(gun_beta.damage, 50.0)
        # Normal rank lookup stays intact and template-isolated.
        self.assertEqual(combat.health("m_alpha", "normal", 1), 100.0)
        self.assertEqual(combat.health("m_alpha_r2", "normal", 1), 200.0)
        self.assertEqual(combat.health("m_beta", "normal", 1), 400.0)

    def test_interrupted_health_lookup_preserves_groups_and_wave_queue(self):
        session = object.__new__(prologue.Prologue)
        session.prologue_init()
        session.avatar_id = b"player"
        session.combat = SimpleNamespace(scene="normal", level=1, bullets={b"b1": 1}, enemies=[b"e1"])
        session.enemies = enemies.Enemies(session)
        session.set_props = Mock()
        session.entity_call = Mock()
        session.in_space = {}
        next_id = [0]

        def create_monster(prefab, pos, yaw, *hp):
            next_id[0] += 1
            eid = f"m{next_id[0]}".encode()
            session.monsters[eid] = hp[0] if hp else 100.0
            session.full[eid] = session.monsters[eid]
            session.places[eid] = list(pos)
            session.in_space[eid] = True
            return eid

        session.create_monster = create_monster
        existing = session.enemies.add("m_alpha", [0, 0, 0], 0.0, 303.0)
        session.fight = [existing]
        wave1 = [("m_alpha", [1, 0, 0], 0.0, 77.0), ("m_beta", [2, 0, 0], 0.0)]
        wave2 = [("m_alpha", [3, 0, 0], 0.0, 50.0)]
        session.to_come = [(0.9, wave1), (0.2, wave2)]

        with patch.object(prologue.combat, "health", side_effect=IndexError("injected lookup failure")):
            with self.assertRaises(IndexError):
                session.damage(existing, {}, 100.0)
        # Unrelated group stays intact and no partial spawn or wave loss occurred.
        self.assertEqual([e.eid for g in session.enemies.groups for e in g.members], [existing])
        self.assertEqual(len(session.to_come), 2)

        with patch.object(prologue.combat, "health", return_value=100.0):
            session.damage(existing, {}, 1.0)
        self.assertEqual([e.eid for g in session.enemies.groups for e in g.members], [existing, b"m2", b"m3"])
        self.assertEqual(len(session.to_come), 1)
        self.assertIs(session.to_come[0][1], wave2)

    def test_interrupted_gun_lookup_does_not_allocate_entity(self):
        session = SimpleNamespace(
            combat=SimpleNamespace(scene="normal", level=1, bullets={}, enemies=[]),
            create_monster=Mock(return_value=b"orphan"),
            monsters={}, places={}, guids={}, in_space={},
        )
        mgr = enemies.Enemies(session)
        with patch.object(enemies.combat, "gun", side_effect=IndexError("gun lookup failed")):
            with self.assertRaises(IndexError):
                mgr.add("m_alpha", [0, 0, 0], 0.0, 77.0)
        session.create_monster.assert_not_called()
        self.assertEqual(mgr.groups, [])

    def test_leave_clears_map_enemies_and_preserves_unrelated_entities(self):
        session = SimpleNamespace(
            combat=SimpleNamespace(scene="normal", level=1, bullets={b"b1": 1}, enemies=[b"e1"]),
            monsters={b"e1": 50.0, b"direct": 75.0},
            full={b"e1": 100.0, b"direct": 75.0, b"other": 99.0},
            places={b"e1": [1, 2, 3], b"direct": [2, 3, 4], b"other": [4, 5, 6]},
            guids={b"e1": 11, b"direct": 12, b"other": 22},
            in_space={b"e1": True, b"direct": True, b"other": True},
        )
        mgr = enemies.Enemies(session)
        group = enemies.Group(["m_alpha"], [1, 2, 3], 0.0)
        group.members.append(SimpleNamespace(eid=b"e1"))
        mgr.groups.append(group)
        mgr.leave()
        self.assertEqual(mgr.groups, [])
        self.assertEqual(session.combat.bullets, {})
        self.assertEqual(session.combat.enemies, [])
        self.assertEqual(session.monsters, {})
        self.assertEqual(session.full, {b"other": 99.0})
        self.assertEqual(session.places, {b"other": [4, 5, 6]})
        self.assertEqual(session.guids, {b"other": 22})
        self.assertEqual(session.in_space, {b"other": True})

    def test_nonpositive_and_missing_numeric_tier_clamp_to_rank_one(self):
        self.tables["MonsterLevelGrowthData"]["1"]["1"] = {
            "baseHp": [100.0, 500.0],
            "baseSkillAttack": [0.0, 1.0],
        }
        for name, tier in (("m_zero", 0), ("m_neg", -2), ("m_none", None), ("m_bool", True)):
            self.tables["BasePrefab/MonsterPrefab"][name] = {
                "numericTier": tier, "DifficultyTemplate": "alpha",
                "weaponIDList": ["w1"], "Skill": {"shootSkillID": ["s1"]},
            }
            self.assertEqual(combat.health(name, "normal", 1), 100.0)
            self.assertEqual(combat.gun(name, "normal", 1).damage, 10.0)
        # Valid higher tiers still scale and clamp at the final list entry.
        self.tables["BasePrefab/MonsterPrefab"]["m_rank2"] = {
            "numericTier": 2, "DifficultyTemplate": "alpha",
            "weaponIDList": ["w1"], "Skill": {"shootSkillID": ["s1"]},
        }
        self.tables["BasePrefab/MonsterPrefab"]["m_rank6"] = {
            "numericTier": 6, "DifficultyTemplate": "alpha",
            "weaponIDList": ["w1"], "Skill": {"shootSkillID": ["s1"]},
        }
        self.assertEqual(combat.health("m_rank2", "normal", 1), 1000.0)
        self.assertEqual(combat.health("m_rank6", "normal", 1), 1000.0)
        self.assertEqual(combat.gun("m_rank2", "normal", 1).damage, 120.0)
        self.assertEqual(combat.gun("m_rank6", "normal", 1).damage, 120.0)

    def test_gun_handles_empty_weapon_and_difficulty_config_lists(self):
        self.tables["MonsterDifficultyConfigData"]["empty_cfg"] = {
            "1": {"emitNum": [], "warnFireRound": [], "firstEmitInterval": [], "emitInterval": []},
        }
        self.tables["SunshineData/MonsterSkillData/s_noskilldata"] = {
            "skillList": [{"Type": "NonPlayerCreateBullet", "frameId": 2, "bulletID": 10}],
        }
        self.tables["BasePrefab/MonsterPrefab"]["m_empty_cfg"] = {
            "numericTier": 1, "DifficultyTemplate": "empty_cfg",
            "weaponIDList": [], "Skill": {"shootSkillID": ["s_noskilldata"]},
        }
        self.tables["WeaponData"]["w_single"] = {"absoluteDistance": [15.0]}
        self.tables["BasePrefab/MonsterPrefab"]["m_single_dist"] = {
            "numericTier": 1, "DifficultyTemplate": "empty_cfg",
            "weaponIDList": ["w_single"], "Skill": {"shootSkillID": ["s_noskilldata"]},
        }
        g_empty = combat.gun("m_empty_cfg", "normal", 1)
        self.assertEqual(g_empty.burst, [1, 3])
        self.assertEqual(g_empty.warnings, [0, 0])
        self.assertEqual(g_empty.first, [0.0, 0.0])
        self.assertEqual(g_empty.interval, [0.25, 0.25])
        self.assertEqual(g_empty.reach, 50.0)
        self.assertEqual(g_empty.damage, 10.0)
        g_single = combat.gun("m_single_dist", "normal", 1)
        self.assertEqual(g_single.reach, 15.0)

    def test_multi_row_enter_gun_failure_preserves_groups_and_wave_queue(self):
        session = object.__new__(prologue.Prologue)
        session.prologue_init()
        session.avatar_id = b"player"
        session.combat = SimpleNamespace(scene="normal", level=1, bullets={}, enemies=[])
        session.enemies = enemies.Enemies(session)
        session.set_props = Mock()
        session.entity_call = Mock()
        session.in_space = {}
        next_id = [0]

        def create_monster(prefab, pos, yaw, *hp):
            next_id[0] += 1
            eid = f"m{next_id[0]}".encode()
            session.monsters[eid] = hp[0] if hp else 100.0
            session.full[eid] = session.monsters[eid]
            session.places[eid] = list(pos)
            session.in_space[eid] = True
            return eid

        session.create_monster = create_monster
        existing = session.enemies.add("m_alpha", [0, 0, 0], 0.0, 303.0)
        session.fight = [existing]
        wave1 = [("m_alpha", [1, 0, 0], 0.0, 77.0), ("m_beta", [2, 0, 0], 0.0, 64.0)]
        wave2 = [("m_alpha", [3, 0, 0], 0.0, 50.0)]
        session.to_come = [(0.9, wave1), (0.2, wave2)]

        real_gun = combat.gun

        def flaky_gun(prefab, scene, level):
            if prefab == "m_beta":
                raise IndexError("injected gun failure on row 2")
            return real_gun(prefab, scene, level)

        with patch.object(combat, "gun", side_effect=flaky_gun), patch.object(
                combat, "health", side_effect=AssertionError("explicit health must not call health lookup")):
            with self.assertRaises(IndexError):
                session.damage(existing, {}, 100.0)
        self.assertEqual([e.eid for g in session.enemies.groups for e in g.members], [existing])
        self.assertEqual(len(session.to_come), 2)

        with patch.object(combat, "health", side_effect=AssertionError("explicit health must not call health lookup")):
            session.damage(existing, {}, 1.0)
        self.assertEqual([e.eid for g in session.enemies.groups for e in g.members], [existing, b"m2", b"m3"])
        self.assertEqual((session.monsters[b"m2"], session.monsters[b"m3"]), (77.0, 64.0))
        self.assertEqual(len(session.to_come), 1)
        self.assertIs(session.to_come[0][1], wave2)

    def test_enemies_create_stages_multi_prefab_group_atomically(self):
        self.tables["BasePrefab/MonsterPrefab"]["m_alpha"]["Property"] = {"race": "Fallen"}
        self.tables["BasePrefab/MonsterPrefab"]["m_beta"]["Property"] = {"race": "Cabal"}
        next_id = [0]

        def create_monster(prefab, pos, yaw, *hp):
            next_id[0] += 1
            return f"g{next_id[0]}".encode()

        session = SimpleNamespace(
            combat=SimpleNamespace(scene="normal", level=1, bullets={}, enemies=[]),
            create_monster=Mock(side_effect=create_monster),
            monsters={}, places={}, guids={}, in_space={},
        )
        mgr = enemies.Enemies(session)
        group = enemies.Group(["m_alpha", "m_beta"], [10.0, 0.0, 10.0], 0.0)
        real_gun = combat.gun

        def flaky_gun(prefab, scene, level):
            if prefab == "m_beta":
                raise IndexError("injected group gun failure")
            return real_gun(prefab, scene, level)

        with patch.object(combat, "gun", side_effect=flaky_gun):
            with self.assertRaises(IndexError):
                mgr.create(group)
        self.assertEqual(group.members, [])
        session.create_monster.assert_not_called()

        mgr.create(group)
        self.assertEqual([e.eid for e in group.members], [b"g1", b"g2"])
        self.assertEqual(session.create_monster.call_count, 2)

    def test_scene_reentry_and_template_isolation(self):
        self.tables["DungeonData"] = {
            "7": {"combatSceneId": "normal"},
            "8": {},
            "9": {"combatSceneId": "empty_diff"},
        }
        self.tables["CombatSceneData"]["目的地江石站"] = {"monsterDifficulty": ["2", "1"], "attackMulti1": [1.0, 1.0]}
        session = SimpleNamespace(dungeon=None, spaceno=100201, avatar={"teamLevel": 2})
        fight = combat.Combat(session)
        self.assertEqual((fight.scene, fight.level), ("目的地江石站", 2))
        self.assertEqual(combat.health("m_alpha", fight.scene, 1), 200.0)
        session.dungeon = 7
        self.assertEqual((fight.scene, fight.level), ("normal", 1))
        self.assertEqual(combat.health("m_alpha", fight.scene, fight.level), 100.0)
        self.assertEqual(combat.health("m_beta", fight.scene, fight.level), 400.0)
        session.dungeon = 8
        self.assertEqual((fight.scene, fight.level), ("目的地江石站", 1))
        session.dungeon = 9
        self.assertEqual((fight.scene, fight.level), ("empty_diff", 1))
        self.assertEqual(combat.health("m_alpha", fight.scene, fight.level), 100.0)
        self.assertEqual(combat.health("m_beta", fight.scene, fight.level), 400.0)
        session.dungeon = None
        self.assertEqual((fight.scene, fight.level), ("目的地江石站", 2))

    def test_gun_normalizes_single_element_inverted_and_zero_burst_ranges(self):
        self.tables["MonsterDifficultyConfigData"]["malformed_ranges"] = {
            "1": {
                "emitNum": [0, 0],
                "warnFireRound": [2, 0],
                "firstEmitInterval": [0.5],
                "emitInterval": [0.2],
                "GlobalCd": None,
            },
        }
        self.tables["SunshineData/MonsterSkillData/s_null_time"] = {
            "skillData": {"totalTime": {"mainTrackList": None}},
            "skillList": [{"Type": "NonPlayerCreateBullet", "frameId": 3, "bulletID": 10}],
        }
        self.tables["BasePrefab/MonsterPrefab"]["m_ranges"] = {
            "numericTier": 1, "DifficultyTemplate": "malformed_ranges",
            "weaponIDList": ["w1"], "Skill": {"shootSkillID": ["s_null_time"]},
        }
        g = combat.gun("m_ranges", "normal", 1)
        self.assertEqual(g.burst, [1, 1])
        self.assertEqual(g.warnings, [0, 2])
        self.assertEqual(g.first, [0.5, 0.5])
        self.assertEqual(g.interval, [0.45, 0.45])
        self.assertEqual(g.pause, 1.5)

        session = SimpleNamespace(
            avatar_id=b"player",
            entity_call=Mock(),
            set_props=Mock(),
            abilities=SimpleNamespace(guard=1.0),
        )
        fight = combat.Combat(session)
        mgr = enemies.Enemies(session)
        group = enemies.Group(["m_ranges"], [0.0, 0.0, 0.0], 0.0)
        e = enemies.Enemy(b"e1", "m_ranges", [0.0, 0.0, 0.0], 0.0, SimpleNamespace(scene="normal", level=1))
        group.members.append(e)
        mgr.notice(group, True)
        self.assertGreaterEqual(e.warnings, 0)
        fight.shoot(e, 5.0, 100.0)
        fight.shoot(e, 5.0, 101.0)
        self.assertEqual((e.shot, e.shots), (1, 1))
        self.assertAlmostEqual(e.shoots, 102.95)

    def test_null_table_entries_and_invalid_session_scene_level_do_not_crash(self):
        self.tables["CombatSceneData"]["null_scene"] = None
        self.tables["MonsterDifficultyConfigData"]["null_tpl"] = None
        self.tables["MonsterLevelGrowthData"]["1"]["9"] = None
        self.tables["BasePrefab/MonsterPrefab"]["m_null"] = {
            "numericTier": 1, "DifficultyTemplate": "null_tpl",
            "Property": None, "weaponIDList": ["w_null"], "Skill": {"shootSkillID": ["s_null"]},
        }
        self.tables["WeaponData"]["w_null"] = None
        self.tables["BulletData"]["99"] = None
        self.tables["SunshineData/MonsterSkillData/s_null"] = {
            "skillData": None,
            "skillList": [{"Type": "NonPlayerCreateBullet", "frameId": 4, "bulletID": 99}],
        }
        self.assertEqual(combat.health("m_null", "null_scene", 9), 100.0)
        g = combat.gun("m_null", "null_scene", 9)
        self.assertEqual((g.reach, g.damage), (50.0, 0.0))

        for bad_level in (None, 0, -5, True, "bad"):
            session = SimpleNamespace(dungeon=None, spaceno=None, avatar={"teamLevel": bad_level})
            fight = combat.Combat(session)
            self.assertEqual(fight.scene, "default")
            self.assertEqual(fight.level, 1)

    def test_lethal_hit_on_boss_skips_dead_wave_spawn_and_completes_death(self):
        session = object.__new__(prologue.Prologue)
        session.prologue_init()
        session.avatar_id = b"player"
        session.combat = SimpleNamespace(scene="normal", level=1, bullets={}, enemies=[])
        session.enemies = enemies.Enemies(session)
        session.set_props = Mock()
        session.entity_call = Mock()
        session.in_space = {}
        session.step = 0
        session.later = Mock()
        next_id = [0]

        def create_monster(prefab, pos, yaw, *hp):
            next_id[0] += 1
            eid = f"m{next_id[0]}".encode()
            session.monsters[eid] = hp[0] if hp else 100.0
            session.full[eid] = session.monsters[eid]
            session.places[eid] = list(pos)
            session.in_space[eid] = True
            return eid

        session.create_monster = create_monster
        boss = session.enemies.add("m_alpha", [0, 0, 0], 0.0, 100.0)
        session.fight = [boss]
        session.to_come = [(0.9, [("m_beta", [1, 0, 0], 0.0, 50.0)])]
        fake_loop = SimpleNamespace(call_later=Mock())

        with patch.object(combat, "gun", side_effect=IndexError("dead boss wave must not run")), \
                patch.object(prologue.asyncio, "get_running_loop", return_value=fake_loop):
            session.damage(boss, {}, 500.0)

        self.assertEqual(session.monsters[boss], 0.0)
        self.assertEqual(session.helpers, [])
        self.assertEqual([e.eid for g in session.enemies.groups for e in g.members], [boss])
        self.assertTrue(any(c.args[0] == "State.Handle" and c.args[1] == prologue.STATE_DIE
                            for c in session.entity_call.call_args_list))
        fake_loop.call_later.assert_called_once_with(6, session.remove_entity, boss)

    def test_enemy_spawn_reuses_validated_gun_without_redundant_lookup(self):
        self.tables["DungeonData"] = {"602201": {"combatSceneId": "normal"}}
        session = SimpleNamespace(
            dungeon=602201, spaceno=100201, avatar={"teamLevel": 1},
            create_monster=Mock(return_value=b"e1"),
            monsters={}, places={}, guids={}, in_space={},
        )
        session.combat = combat.Combat(session)
        mgr = enemies.Enemies(session)
        real_gun = combat.gun
        with patch.object(enemies.combat, "gun", side_effect=real_gun) as spy_gun:
            enemy = mgr.enemy("m_alpha", [0.0, 0.0, 0.0], 0.0, 100.0)
        self.assertEqual(spy_gun.call_count, 1)
        self.assertIsNotNone(enemy.gun)
        # Direct 5-arg Enemy construction remains backwards-compatible.
        direct = enemies.Enemy(b"e2", "m_alpha", [0.0, 0.0, 0.0], 0.0, session.combat)
        self.assertIs(direct.gun, enemy.gun)


if __name__ == "__main__":
    unittest.main()
