"""Empty-rank lookup guard, staged spawn recovery, and travel cleanup checks. -G

The real modules and a real session without a transport (see _session_fixture.py); the tables are synthetic."""
import unittest
from unittest.mock import Mock, patch

from _session_fixture import make_session, use_loop, use_server


def bullet_skill(frame, **skill_data):
    """A skill that fires bullet 10 (SunshineData/MonsterSkillData): its frames are listed by phase."""
    return {**skill_data, "skillList": {"mainTrackList": [{"Type": "NonPlayerCreateBullet", "frameId": frame, "bulletID": 10}]}}


def soldier(template, tier=1, weapons=("w1",), skill="s1", **more):
    return {"numericTier": tier, "DifficultyTemplate": template, "Property": {},
            "weaponIDList": list(weapons), "Skill": {"shootSkillID": [skill]}, **more}


def synthetic_tables():
    normal = {"monsterDifficulty": ["1", "2"], "attackMulti1": [1.0, 2.0]}
    return {
        "CombatSceneData": {
            "normal": normal,
            "default": normal,  # where no place says anything else (the open world of the sessions below)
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
            "m_alpha": soldier("alpha"),
            "m_beta": soldier("beta"),
            "m_alpha_r2": soldier("alpha", tier=2),
        },
        "WeaponData": {"w1": {"absoluteDistance": [0.0, 40.0]}},
        "BulletData": {"10": {"maxHitDamage": 10.0}},
        "SunshineData/MonsterSkillData/s1": bullet_skill(1, skillData={"totalTime": {"mainTrackList": 0.25}}),
    }


class DifficultyLookupTests(unittest.TestCase):
    def setUp(self):
        self.tables = synthetic_tables()
        self.gate = use_server(self, tables=self.tables)
        import combat
        import enemies
        import prologue

        self.combat, self.enemies, self.prologue = combat, enemies, prologue
        self.loop = use_loop(self)

    def session(self, **avatar):
        """A player of team level 1 who stands in a place of the open world: scene "default", level 1."""
        s = make_session(self.gate, {"teamLevel": 1, **avatar}, b"player")
        s.position, s.arrived = (0.0, 0.0, 0.0), True
        s.combat.props()
        return s

    def members(self, s):
        return [e.eid for g in s.enemies.groups for e in g.members]

    def boss_with_waves(self, second_row):
        """A boss whose first wave has two rows, as in the story of a mission: (prefab, place, direction[, health])."""
        s = self.session()
        self.assertEqual((s.combat.scene, s.combat.level), ("default", 1))
        existing = s.enemies.add("m_alpha", [0, 0, 0], 0.0, 303.0)
        s.fight = [existing]
        wave1 = [("m_alpha", (1, 0, 0), 0.0, 77.0), second_row]
        wave2 = [("m_alpha", (3, 0, 0), 0.0, 50.0)]
        s.to_come = [(0.9, wave1), (0.2, wave2)]
        return s, existing, wave2

    def expect_nothing_entered(self, s, existing, entities):
        # Unrelated group stays intact and no partial spawn or wave loss occurred.
        self.assertEqual(self.members(s), [existing])
        self.assertEqual(set(s.monsters), {existing})
        self.assertEqual(s.in_space, entities)
        self.assertEqual(s.helpers, [])
        self.assertEqual(len(s.to_come), 2)

    def test_empty_rank_lists_fall_back_without_index_error(self):
        combat = self.combat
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
        s, existing, wave2 = self.boss_with_waves(("m_beta", (2, 0, 0), 0.0))
        entities = dict(s.in_space)

        with patch.object(self.prologue.combat, "health", side_effect=IndexError("injected lookup failure")):
            with self.assertRaises(IndexError):
                s.damage(existing, {}, 100.0)
        self.expect_nothing_entered(s, existing, entities)

        with patch.object(self.prologue.combat, "health", return_value=100.0):
            s.damage(existing, {}, 1.0)
        ids = self.members(s)
        self.assertEqual((len(ids), ids[0]), (3, existing))
        self.assertEqual([s.monsters[eid] for eid in ids[1:]], [77.0, 100.0])
        self.assertEqual(s.helpers, ids[1:])
        self.assertEqual(len(s.to_come), 1)
        self.assertIs(s.to_come[0][1], wave2)

    def test_interrupted_gun_lookup_does_not_allocate_entity(self):
        s = self.session()
        s.create_monster = Mock(return_value=b"orphan")
        entities = dict(s.in_space)
        with patch.object(self.enemies.combat, "gun", side_effect=IndexError("gun lookup failed")):
            with self.assertRaises(IndexError):
                s.enemies.add("m_alpha", [0, 0, 0], 0.0, 77.0)
        s.create_monster.assert_not_called()
        self.assertEqual(s.enemies.groups, [])
        self.assertEqual((s.monsters, s.in_space), ({}, entities))

    def test_leave_clears_map_enemies_and_preserves_unrelated_entities(self):
        s = self.session()
        fight = s.combat
        fight.bullets[1] = object()
        s.monsters.update({b"e1": 50.0, b"direct": 75.0})
        s.full.update({b"e1": 100.0, b"direct": 75.0, b"other": 99.0})
        s.places.update({b"e1": [1, 2, 3], b"direct": [2, 3, 4], b"other": [4, 5, 6]})
        s.guids.update({b"e1": 11, b"direct": 12, b"other": 22})
        s.in_space.update({b"e1": True, b"direct": True, b"other": True})
        mgr = s.enemies
        group = self.enemies.Group(["m_alpha"], [1, 2, 3], 0.0)
        group.members.append(self.enemies.Enemy(b"e1", "m_alpha", [1, 2, 3], 0.0, fight))
        mgr.groups.append(group)
        fight.enemies.append(group.members[0])
        mgr.leave()
        self.assertEqual(mgr.groups, [])
        self.assertEqual(fight.bullets, {})
        self.assertEqual(fight.enemies, [])
        self.assertEqual(s.monsters, {})
        self.assertEqual(s.full, {b"other": 99.0})
        self.assertEqual(s.places, {b"other": [4, 5, 6]})
        self.assertEqual(s.guids, {b"player": 1, b"other": 22})
        self.assertEqual(s.in_space, {b"other": True})

    def test_nonpositive_and_missing_numeric_tier_clamp_to_rank_one(self):
        combat = self.combat
        self.tables["MonsterLevelGrowthData"]["1"]["1"] = {
            "baseHp": [100.0, 500.0],
            "baseSkillAttack": [0.0, 1.0],
        }
        for name, tier in (("m_zero", 0), ("m_neg", -2), ("m_none", None), ("m_bool", True)):
            self.tables["BasePrefab/MonsterPrefab"][name] = soldier("alpha", tier=tier)
            self.assertEqual(combat.health(name, "normal", 1), 100.0)
            self.assertEqual(combat.gun(name, "normal", 1).damage, 10.0)
        # Valid higher tiers still scale and clamp at the final list entry.
        self.tables["BasePrefab/MonsterPrefab"]["m_rank2"] = soldier("alpha", tier=2)
        self.tables["BasePrefab/MonsterPrefab"]["m_rank6"] = soldier("alpha", tier=6)
        self.assertEqual(combat.health("m_rank2", "normal", 1), 1000.0)
        self.assertEqual(combat.health("m_rank6", "normal", 1), 1000.0)
        self.assertEqual(combat.gun("m_rank2", "normal", 1).damage, 120.0)
        self.assertEqual(combat.gun("m_rank6", "normal", 1).damage, 120.0)

    def test_gun_handles_empty_weapon_and_difficulty_config_lists(self):
        combat = self.combat
        self.tables["MonsterDifficultyConfigData"]["empty_cfg"] = {
            "1": {"emitNum": [], "warnFireRound": [], "firstEmitInterval": [], "emitInterval": []},
        }
        self.tables["SunshineData/MonsterSkillData/s_noskilldata"] = bullet_skill(2)
        self.tables["BasePrefab/MonsterPrefab"]["m_empty_cfg"] = soldier("empty_cfg", weapons=(), skill="s_noskilldata")
        self.tables["WeaponData"]["w_single"] = {"absoluteDistance": [15.0]}
        self.tables["BasePrefab/MonsterPrefab"]["m_single_dist"] = soldier("empty_cfg", weapons=("w_single",), skill="s_noskilldata")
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
        combat = self.combat
        s, existing, wave2 = self.boss_with_waves(("m_beta", (2, 0, 0), 0.0, 64.0))
        entities = dict(s.in_space)

        real_gun = combat.gun

        def flaky_gun(prefab, scene, level):
            if prefab == "m_beta":
                raise IndexError("injected gun failure on row 2")
            return real_gun(prefab, scene, level)

        with patch.object(combat, "gun", side_effect=flaky_gun), patch.object(
                combat, "health", side_effect=AssertionError("explicit health must not call health lookup")):
            with self.assertRaises(IndexError):
                s.damage(existing, {}, 100.0)
        self.expect_nothing_entered(s, existing, entities)

        with patch.object(combat, "health", side_effect=AssertionError("explicit health must not call health lookup")):
            s.damage(existing, {}, 1.0)
        ids = self.members(s)
        self.assertEqual((len(ids), ids[0]), (3, existing))
        self.assertEqual([s.monsters[eid] for eid in ids[1:]], [77.0, 64.0])
        self.assertEqual(len(s.to_come), 1)
        self.assertIs(s.to_come[0][1], wave2)

    def test_enemies_create_stages_multi_prefab_group_atomically(self):
        combat, enemies = self.combat, self.enemies
        self.tables["BasePrefab/MonsterPrefab"]["m_alpha"]["Property"] = {"race": "Fallen"}
        self.tables["BasePrefab/MonsterPrefab"]["m_beta"]["Property"] = {"race": "Cabal"}
        s = self.session()
        s.create_monster = Mock(side_effect=s.create_monster)
        entities = dict(s.in_space)
        mgr = s.enemies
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
        s.create_monster.assert_not_called()
        self.assertEqual((s.monsters, s.in_space), ({}, entities))

        mgr.create(group)
        self.assertEqual([e.prefab_id for e in group.members], ["m_alpha", "m_beta"])
        self.assertEqual(s.create_monster.call_count, 2)
        self.assertEqual(set(s.monsters), {e.eid for e in group.members})
        # (prefab, place, direction, health, camp): each one with the health and the camp of its own row
        self.assertEqual([c.args[3:] for c in s.create_monster.call_args_list], [(100.0, 3), (400.0, 4)])

    def test_scene_reentry_and_template_isolation(self):
        combat = self.combat
        self.tables["DungeonData"] = {
            "7": {"combatSceneId": "normal"},
            "8": {},
            "9": {"combatSceneId": "empty_diff"},
        }
        # A mission has the level that its scene says, or that of the player as far as the scene allows it
        self.tables["CombatSceneData"]["normal"] = {**self.tables["CombatSceneData"]["normal"], "dynamicLevel": False, "level": [1]}
        self.tables["CombatSceneData"]["empty_diff"].update(minMonsterLevel=1, maxMonsterLevel=1)
        self.tables["CombatSceneData"]["目的地江石站"] = {"monsterDifficulty": ["2", "1"], "attackMulti1": [1.0, 1.0]}
        session = make_session(self.gate, {"teamLevel": 2})
        session.dungeon, session.spaceno = None, 100201
        fight = session.combat
        self.assertEqual((fight.scene, fight.level), ("目的地江石站", 2))
        self.assertEqual(combat.health("m_alpha", fight.scene, 1), 200.0)
        session.dungeon = 7
        self.assertEqual((fight.scene, fight.level), ("normal", 1))
        self.assertEqual(combat.health("m_alpha", fight.scene, fight.level), 100.0)
        self.assertEqual(combat.health("m_beta", fight.scene, fight.level), 400.0)
        session.dungeon = 8  # it names no scene: that of the place, and the player's level
        self.assertEqual((fight.scene, fight.level), ("目的地江石站", 2))
        session.dungeon = 9
        self.assertEqual((fight.scene, fight.level), ("empty_diff", 1))
        self.assertEqual(combat.health("m_alpha", fight.scene, fight.level), 100.0)
        self.assertEqual(combat.health("m_beta", fight.scene, fight.level), 400.0)
        session.dungeon = None
        self.assertEqual((fight.scene, fight.level), ("目的地江石站", 2))

    def test_gun_normalizes_single_element_inverted_and_zero_burst_ranges(self):
        combat, enemies = self.combat, self.enemies
        self.tables["MonsterDifficultyConfigData"]["malformed_ranges"] = {
            "1": {
                "emitNum": [0, 0],
                "warnFireRound": [2, 0],
                "firstEmitInterval": [0.5],
                "emitInterval": [0.2],
                "GlobalCd": None,
            },
        }
        self.tables["SunshineData/MonsterSkillData/s_null_time"] = bullet_skill(3, skillData={"totalTime": {"mainTrackList": None}})
        self.tables["BasePrefab/MonsterPrefab"]["m_ranges"] = soldier("malformed_ranges", skill="s_null_time")
        g = combat.gun("m_ranges", "normal", 1)
        self.assertEqual(g.burst, [1, 1])
        self.assertEqual(g.warnings, [0, 2])
        self.assertEqual(g.first, [0.5, 0.5])
        self.assertEqual(g.interval, [0.45, 0.45])
        self.assertEqual(g.pause, 1.5)

        s = self.session()
        fight, mgr = s.combat, s.enemies
        group = enemies.Group(["m_ranges"], [0.0, 0.0, 0.0], 0.0)
        e = enemies.Enemy(b"e1", "m_ranges", [0.0, 0.0, 0.0], 0.0, fight)
        s.monsters[b"e1"] = s.full[b"e1"] = 100.0
        group.members.append(e)
        e.warnings = -1
        mgr.notice(group, True)
        self.assertGreaterEqual(e.warnings, 0)
        fight.shoot(e, 5.0, 100.0)
        fight.shoot(e, 5.0, 101.0)
        self.assertEqual((e.shot, e.shots), (1, 1))
        self.assertAlmostEqual(e.shoots, 102.95)
        self.assertEqual(list(fight.bullets.values()), [(e, e.gun.damage, "s_null_time")])

    def test_null_table_entries_and_invalid_session_scene_level_do_not_crash(self):
        combat = self.combat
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
            "skillList": {"mainTrackList": [{"Type": "NonPlayerCreateBullet", "frameId": 4, "bulletID": 99}]},
        }
        self.assertEqual(combat.health("m_null", "null_scene", 9), 100.0)
        g = combat.gun("m_null", "null_scene", 9)
        self.assertEqual((g.reach, g.damage), (50.0, 0.0))

        del self.tables["CombatSceneData"]["default"]
        for bad_level in (None, 0, -5, True, "bad"):
            session = make_session(self.gate, {"teamLevel": bad_level})
            session.dungeon = session.spaceno = None
            fight = session.combat
            self.assertEqual(fight.scene, "default")
            self.assertEqual(fight.level, 1)

    def test_lethal_hit_on_boss_skips_dead_wave_spawn_and_completes_death(self):
        s = self.session()
        boss = s.enemies.add("m_alpha", [0, 0, 0], 0.0, 100.0)
        s.fight = [boss]
        s.to_come = [(0.9, [("m_beta", (1, 0, 0), 0.0, 50.0)])]
        s.sent.clear()

        with patch.object(self.combat, "gun", side_effect=IndexError("dead boss wave must not run")):
            s.damage(boss, {}, 500.0)

        self.assertEqual(s.monsters[boss], 0.0)
        self.assertEqual(s.helpers, [])
        self.assertEqual(len(s.to_come), 1)
        self.assertEqual(self.members(s), [boss])
        self.assertEqual([args[0] for args in s.calls("State.Handle")], [self.prologue.STATE_DIE])
        self.assertEqual(self.loop.scheduled, [(6, s.remove_entity, (boss,))])

    def test_enemy_spawn_looks_its_gun_up_first_and_builds_it_once(self):
        combat, enemies = self.combat, self.enemies
        self.tables["DungeonData"] = {"7": {"combatSceneId": "normal"}}
        s = self.session()
        s.dungeon, s.spaceno = 7, 100201
        self.assertEqual((s.combat.scene, s.combat.level), ("normal", 1))
        order = []
        real_gun, real_create = combat.gun, s.create_monster
        s.create_monster = lambda *args, **more: order.append("create") or real_create(*args, **more)
        with patch.object(enemies.combat, "gun", side_effect=lambda *args: order.append("gun") or real_gun(*args)), \
                patch.object(combat, "Gun", side_effect=combat.Gun) as built:
            enemy = s.enemies.enemy("m_alpha", [0.0, 0.0, 0.0], 0.0, 100.0)
            # The gun is known before the client hears of the enemy: a table that fails leaves no entity behind
            self.assertEqual(order[:2], ["gun", "create"])
            self.assertEqual(order.count("create"), 1)
            self.assertIsNotNone(enemy.gun)
            self.assertIs(enemy.gun, real_gun("m_alpha", "normal", 1))
            # Whoever asks again gets the same gun: the tables are read once for it
            direct = enemies.Enemy(b"e2", "m_alpha", [0.0, 0.0, 0.0], 0.0, s.combat)
            self.assertIs(direct.gun, enemy.gun)
            self.assertEqual(built.call_count, 1)


if __name__ == "__main__":
    unittest.main()
