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
            monsters={b"e1": 50.0, b"other": 99.0},
            places={b"e1": [1, 2, 3], b"other": [4, 5, 6]},
            guids={b"e1": 11, b"other": 22},
            in_space={b"e1": True, b"other": True},
        )
        mgr = enemies.Enemies(session)
        group = enemies.Group(["m_alpha"], [1, 2, 3], 0.0)
        group.members.append(SimpleNamespace(eid=b"e1"))
        mgr.groups.append(group)
        mgr.leave()
        self.assertEqual(mgr.groups, [])
        self.assertEqual(session.combat.bullets, {})
        self.assertEqual(session.combat.enemies, [])
        self.assertEqual(session.monsters, {b"other": 99.0})
        self.assertEqual(session.places, {b"other": [4, 5, 6]})
        self.assertEqual(session.guids, {b"other": 22})
        self.assertEqual(session.in_space, {b"other": True})


if __name__ == "__main__":
    unittest.main()
