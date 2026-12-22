import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from enemy import Encounter, Patrol, approach, load_patrol
from enemy_check import offline_world
import mpack


class EnemyTests(unittest.TestCase):
    def setUp(self):
        self.route = ((0, 0, 0), (2, 0, 0), (2, 0, 2))
        self.patrol = Patrol("test_warbeast", self.route[0], self.route, .5, 1, 1, 1, 1)
        self.world = Encounter(self.patrol)

    def test_layout_link(self):
        props = dict(position=list(self.route[0]), patrolPath="route", initHpRatio=1,
                     initShieldRatio=1, initSkillAttackRatio=1)
        mob = dict(Type="Monster", PrefabID=self.patrol.prefab, Property=props,
                   Perception=True, TargetSelect=True, AI=dict(AIType=1, defaultTickInterval=.5))
        nodes = [dict(Property=dict(node=list(p))) for p in self.route]
        route = dict(Type="MonsterAIPath", Property=dict(nodeList=nodes))
        data = dict(Entities=dict(mob=mob, route=route))
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.json"
            path.write_text(json.dumps(data))
            self.assertEqual(load_patrol(path), self.patrol)
            path = path.with_suffix(".etsb")
            path.write_bytes(mpack.pack(data))
            self.assertEqual(load_patrol(path), self.patrol)
            for link in ("absent", "route"):
                props["patrolPath"] = link
                if link == "route":
                    nodes[:] = nodes[:1]
                path.write_bytes(mpack.pack(data))
                with self.assertRaises(ValueError):
                    load_patrol(path)

    def test_patrol_and_detection_interval(self):
        w = self.world
        reached = []
        for _ in range(90):
            w.step()
            if w.visited > len(reached):
                reached.append(w.enemy.position)
            self.assertEqual(w.state, "patrol")
        self.assertEqual(tuple(reached), self.route + self.route[:1])
        w.player.position = (6, 0, 0)
        for _ in range(14):
            w.step()
        self.assertEqual(w.state, "patrol")
        w.step()
        self.assertEqual(w.state, "chase")

    def windup(self):
        for _ in range(200):
            self.world.step(approach(self.world))
            if self.world.state == "windup":
                return
        self.fail("No attack")

    def test_dodge(self):
        self.windup()
        w = self.world
        for _ in range(18):
            w.step((1, 0))
        self.assertEqual((w.state, w.last_event, w.player.shield), ("recover", "Dodged", 25))

    def test_melee_and_defeat(self):
        self.windup()
        w = self.world
        for _ in range(18):
            w.step()
        self.assertEqual((w.player.shield, w.player.hp), (10, 100))
        for _ in range(32):
            w.step()
            self.assertEqual(w.state, "recover")
        for _ in range(500):
            w.step()
        self.assertEqual((w.state, w.player.hp), ("defeat", 0))
        self.assertEqual(w.shoot(1, w.enemy.position[::2]), ("over", 0))

    def test_cancel_attack(self):
        self.windup()
        w = self.world
        w.enemy.hp, w.enemy.shield = 5, 0
        self.assertEqual(w.shoot(1, w.enemy.position[::2]), ("hit", 5))
        before = w.snapshot()
        for _ in range(90):
            w.step()
        self.assertEqual(w.snapshot(), before)
        self.assertEqual((w.state, w.player.shield), ("victory", 25))

    def test_shot_checks(self):
        w = self.world
        with self.assertRaises(ValueError):
            w.shoot(1, (float("nan"), 0))
        self.assertEqual(w.shoot(1, (9, 9)), ("miss", 0))
        self.assertEqual(w.shoot(1, (0, 0)), ("duplicate", 0))
        self.assertEqual(w.shoot(2, (0, 0)), ("cooldown", 0))
        self.assertEqual((w.enemy.hp, w.enemy.shield, w.state), (100, 25, "patrol"))

    def test_local_entities(self):
        battle = offline_world(self.patrol)
        self.assertEqual(len(battle.outbox), 2)
        self.assertNotEqual(battle.player_id, battle.enemy_id)
        event, damage, state = battle.fire(1, [0, 0])
        self.assertEqual((event, damage, state["enemy"]["hp"], state["state"]),
                         ("hit", 30, 95, "chase"))


if __name__ == "__main__":
    unittest.main()
