"""Exercise the actual gate dispatch and parsed outbound messages without sockets."""
import json
import os
from pathlib import Path
import struct
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
with tempfile.TemporaryDirectory() as tmp:
    with patch.dict(os.environ, DRGATE_DB=str(Path(tmp) / "empty.json")):
        import gate
        import mpack

field, parse = gate.pb_field, gate.pb_parse


class MapTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        layout = Path(folder.name) / "layout.json"
        props = dict(position=[5, 4, 1], patrolPath="p", initHpRatio=1,
                     initShieldRatio=1, initSkillAttackRatio=1)
        mob = dict(Type="Monster", PrefabID="test_warbeast", Property=props,
                   Perception=True, TargetSelect=True, AI=dict(AIType=1, defaultTickInterval=.5))
        nodes = [dict(Property=dict(node=p)) for p in ([5, 4, 1], [5, 4, 4], [7, 4, 4])]
        path = dict(Type="MonsterAIPath", Property=dict(nodeList=nodes))
        layout.write_text(json.dumps(dict(Entities=dict(mob=mob, p=path))))
        with_path = os.environ.get("TEST_PATROL_LAYOUT") or str(layout)
        self.enterContext(patch.dict(os.environ, DRGATE_PATROL_LAYOUT=with_path,
                                     DRGATE_PATROL_HIT_METHOD="Test.TargetHit",
                                     DRGATE_AVATAR="1", DRGATE_SPACENO="100101"))
        self.enterContext(patch.object(gate.DB, "avatars", return_value={}))
        self.events = []
        self.s = s = gate.GateSession(None, None, bytes(6))
        s.log = lambda msg: None
        def receive(frame):
            size, idx = struct.unpack_from("<IH", frame)
            self.assertEqual(size, len(frame) - 4)
            method = next(k for k, v in gate.CLIENT.items() if v == idx)
            self.events.append((method, parse(frame[6:])))

        s.send_message = receive
        s.avatar_login(1)

    def send_position(self, xyz, game=True):
        s = self.s
        info = gate.position_info(s.guids[s.avatar_id], xyz)
        body = field(1, s.avatar_id) + field(2, info)
        if game:
            idx = gate.GAME_SERVICE.index("update_pos_info")
            s.game_message(struct.pack("<IH", len(body)+2, idx) + body)
        else:
            s.rpc(gate.SERVICE.index("update_pos_info"), body)

    def weapon(self, who, target, name=b"Test.TargetHit"):
        msg = field(1, who) + field(3, field(1, name)) + field(11, mpack.pack([target, 999]))
        self.s.on_game_entity_method(parse(msg))

    def contact(self):
        os.environ.pop("DRGATE_PATROL_HIT_METHOD")
        self.send_position((30, 4, 10))
        w = self.s.battle.world
        return dict(attackerID=self.s.avatar_id.decode(), bulletuid="sample-1",
                    bulletID=7, harmID="sample", harmType=1, groupID=2, emitTime=1.,
                    startPos=list(w.player.position), harmPos=list(w.enemy.position),
                    direction=[-1, 0, 0], crossShields=[], hitSwordDefendShield=False)

    def test_direct_hit_and_repeat(self):
        record = self.contact()
        s, b = self.s, self.s.battle
        record["damage"] = 99999
        self.weapon(s.avatar_id, [record, record], b"Fixture.Contact")
        self.assertEqual(self.events[-1][0], "update_aoi_props")
        self.assertEqual(self.events[-1][1][1], [s.guids[b.enemy]])
        self.assertEqual(b.world.enemy.hp, 95)
        for _ in range(4):
            b.tick(b.last + .101)
        record["harmPos"] = list(b.world.enemy.position)
        self.weapon(s.avatar_id, record)
        self.assertEqual(b.world.last_shot, 1)
        self.weapon(s.avatar_id, dict(record, bulletuid="sample-2"))
        self.assertEqual(b.world.enemy.hp, 65)

    def test_unrelated_contacts(self):
        record = self.contact()
        s, b = self.s, self.s.battle
        explosion = dict(record)
        for key in ("direction", "emitTime", "hitSwordDefendShield"):
            del explosion[key]
        self.weapon(s.avatar_id, explosion)
        self.weapon(b.enemy, record)
        for change in (dict(attackerID="other"), dict(harmPos=[100, 1, 1]),
                       dict(startPos=[0, 0, 0]), dict(direction=[1, 0, 0]),
                       dict(crossShields=[1]), dict(hitSwordDefendShield=True),
                       dict(harmPos=[0, None, 0]), dict(bulletuid="")):
            self.weapon(s.avatar_id, dict(record, **change))
        self.assertEqual(b.world.last_shot, 0)

    def test_default_off(self):
        os.environ.pop("DRGATE_PATROL_LAYOUT")
        self.s.avatar_login(1)
        self.send_position((0, 1, 2))
        self.assertIsNone(self.s.battle)

    def test_no_assumed_weapon_method(self):
        os.environ.pop("DRGATE_PATROL_HIT_METHOD")
        self.send_position((30, 4, 10))
        b = self.s.battle
        self.weapon(self.s.avatar_id, b.enemy)
        self.assertEqual(b.world.last_shot, 0)

    def test_evade_melee(self):
        self.send_position((30, 4, 10))
        b = self.s.battle
        for _ in range(30):
            self.send_position(b.world.enemy.position)
            b.tick(b.last + .101)
            if b.world.state == "windup":
                break
        self.assertEqual(b.world.state, "windup")
        self.send_position((60, 4, 10))
        for _ in range(7):
            b.tick(b.last + .101)
        self.assertEqual(b.world.last_event, "Dodged")
        self.assertEqual(b.world.player.shield, 100)

    def test_wait_and_scope(self):
        s = self.s
        s.on_update_pos_info({1: [s.avatar_id], 2: [field(3, b"packed")]})
        s.on_update_pos_info({1: [s.avatar_id], 2: [gate.position_info(0, (1, 2, 3))]})
        self.send_position((float("nan"), 0, 0))
        self.assertIsNone(s.battle)
        self.send_position((30, 4, 10), False)
        self.send_position((31, 4, 10))
        self.assertEqual(len(self.events), 3)
        _, teleport = self.events[1]
        name, create = self.events[2]
        self.assertEqual((name, create[1], create[4], create[11]),
                         ("area_create_entity", [b"Monster"], [0], [0]))
        self.assertEqual(create[12], [mpack.unpack(teleport[11][0])[1].encode()])
        props = parse(create[6][0])
        xyz = parse(parse(props[2][0])[4][0])
        actual = [struct.unpack("<f", xyz[i][0])[0] for i in (1, 2, 3)]
        self.assertLessEqual(actual[0], 19.5)
        self.assertEqual(actual[1:], [4, 10])
        self.assertAlmostEqual(actual[0], s.battle.world.enemy.position[0], places=4)
        old = s.avatar_id
        s.avatar_login(1)
        s.on_update_pos_info({1: [old], 2: [gate.position_info(s.guids[old], (1, 2, 3))]})
        self.assertIsNone(s.battle)

    def test_patrol_damage_both_directions(self):
        s = self.s
        self.send_position((30, 4, 10))
        b = s.battle
        w = b.world
        for _ in range(600):
            if w.visited >= len(w.patrol.route):
                break
            b.tick(b.last + .101)
        self.assertGreaterEqual(w.visited, len(w.patrol.route))
        self.assertEqual(w.state, "patrol")
        moves = [parse(f[1][0]) for name, f in self.events if name == "update_aoi_info"]
        self.assertGreater(len(moves), 1)
        self.assertEqual(moves[-1][1], [s.guids[b.enemy]])
        x, y, z = w.enemy.position
        self.send_position((x+4, y, z))
        states = set()
        for _ in range(180):
            b.tick(b.last + .101)
            states.add(w.state)
            if w.player.hp < 100:
                break
        self.assertTrue({"chase", "windup", "recover"} <= states)
        self.assertLess(w.player.hp, 100)
        self.assertEqual(self.events[-1][1][1], [s.guids[s.avatar_id]])
        values = {}
        for item in self.events[-1][1][3]:
            prop = parse(item)
            key = parse(prop[2][0])[4][0]
            values[key] = struct.unpack("<d", parse(prop[3][0])[3][0])[0]
        self.assertEqual(values, {b"hp": w.player.hp, b"shield": 0})
        self.weapon(b.enemy, b.enemy)
        self.weapon(s.avatar_id, s.avatar_id)
        self.weapon(s.avatar_id, b.enemy, b"Other.Method")
        self.assertEqual(w.last_shot, 0)
        for _ in range(5):
            self.weapon(s.avatar_id, b.enemy.decode())
            self.assertEqual(self.events[-1][0], "update_aoi_props")
            self.assertEqual(self.events[-1][1][1], [s.guids[b.enemy]])
            for _ in range(3):
                b.tick(b.last + .101)
        self.assertEqual(w.state, "victory")
        count = len(self.events)
        b.tick(b.last + 2)
        self.assertEqual(len(self.events), count)


if __name__ == "__main__":
    unittest.main()
