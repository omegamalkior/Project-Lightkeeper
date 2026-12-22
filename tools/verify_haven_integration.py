"""Cross-check selection, equipment and reward persistence with a toy mission."""
import argparse
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


SERVER = Path(__file__).resolve().parents[1] / "server"


class MissionLoginTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(tmp) / "trial.json"
        self.enterContext(patch.dict(os.environ, DRGATE_DB=str(self.path), DRGATE_RELIQUARY="10",
                                     DRGATE_SPACENO="100101", DRGATE_AVATAR="1",
                                     DRGATE_AVATAR_CLASS="PlayerAvatar", DRGATE_TELEPORT="OnTeleportIn",
                                     DRGATE_TEAM_XP_PER_LEVEL="100", DRGATE_MISSION_XP="100"))
        for name in ("DRGATE_SPAWN", "DRGATE_SPAWN_100101", "LIGHTKEEPER_HAVEN_TRIAL"):
            os.environ.pop(name, None)
        self.enterContext(patch.object(sys, "path", [str(SERVER), *sys.path]))
        self.enterContext(patch.dict(sys.modules))
        for name in ("gate", "team_xp", "mpack", "mission", "haven_state"):
            sys.modules.pop(name, None)
        import gate
        import mission
        import haven_state
        self.state = haven_state
        self.gate = gate
        points = (mission.Point((1, 2, 3), 1, "Start"), mission.Point((5, 6, 7), 1, "End"))
        self.demo = mission.Mission("demo", "Demo", ("Start", "End"), (), points, 20,
                                    "Companion", ((), ()), 30)

        class Player(mission.session_class(gate, self.demo)):
            def __init__(self):
                pass

        def create(player, cls, props):
            player.props = props
            return b"player"

        def capture(session, method, *args, **kwargs):
            if method == "OnTeleportIn":
                session.entry = args[0], args[2]

        self.enterContext(patch.object(gate.GateSession, "area_create", create))
        self.enterContext(patch.object(gate.GateSession, "entity_call", capture))
        self.Player = Player
        for role in ("11", "22"):
            gate.DB.add_avatar(dict(roleid=role, name="Trial", level=7, prefabID="demo"))
        gate.DB.grant_and_equip_primary(11, 10, "starter", 110)
        gate.DB.grant_and_equip_primary(11, 20, "ally", 120)

    def restart(self, role=11):
        self.gate.DB = self.gate.GateDb(self.path)
        player = self.Player()
        player.avatar_login(role)
        return player

    def test_final_character_selects_weapon_before_creation(self):
        p = self.restart()
        self.assertEqual((p.props["Reliquary_nowReliquaryID"], p.primary_weapon), (10, ("starter", 110)))
        for i, point in enumerate(self.demo.points):
            p.position = point.xyz
            self.assertTrue(p.interact(i))
            p = self.restart()
            self.assertEqual(p.entry, (100101, list(point.xyz)))
            self.assertFalse(p.interact(i))
        self.assertEqual(p.props["Reliquary_nowReliquaryID"], 20)
        self.assertEqual(p.primary_weapon, ("ally", 120))
        self.assertEqual(p.props["level"], 7)
        self.assertTrue(p.equip(False))
        self.assertEqual(self.restart().primary_weapon, ("starter", 110))
        self.assertTrue(self.restart().equip(True))
        self.assertEqual(self.restart().primary_weapon, ("ally", 120))
        self.assertIsNone(self.restart(22).primary_weapon)
        data = self.gate.DB.data
        self.assertEqual(data["team_progress"]["11"]["receipts"], {"mission:demo": 100})
        self.assertEqual(data["avatars"]["11"]["pub_info"]["teamLevel"], 2)
        self.assertNotIn("22", data["team_progress"])

    def completed(self):
        return dict(step=2, position=[5, 6, 7], unlocked=20, equipped=True, target=30)

    def test_only_matching_final_checkpoint_pays(self):
        xp = self.gate.team_xp
        for change in (dict(step=1, position=[1, 2, 3]), dict(step=True), dict(step=3),
                       dict(unlocked=21), dict(unlocked=20.0), dict(target=31), dict(target=30.0),
                       dict(equipped=1), dict(line=1), dict(position=[1, 2, 3]),
                       dict(position=[5, 6, True]), dict(position=[5, 6, float("nan")]),
                       dict(position=[5, 6, 10**400]), dict(position=None)):
            with self.subTest(change=change):
                bad = {**self.completed(), **change}
                with self.assertRaises(ValueError):
                    self.state.checkpoint(self.demo, bad)
                data = dict(avatars={"11": {}}, local_missions={"11": {"demo": bad}})
                self.assertIs(xp.settle(data, self.demo), data)
        data = dict(avatars={"11": {}}, local_missions={"11": {"other": self.completed()}})
        self.assertIs(xp.settle(data, self.demo), data)
        data["local_missions"]["11"]["demo"] = self.completed()
        self.assertIs(xp.settle(data), data)

    def test_legacy_completion_paid_once_on_login_for_that_role(self):
        old = self.completed()
        del old["target"]
        old["equipped"] = False
        self.gate.DB.data["local_missions"] = {k: {"demo": old.copy()} for k in ("11", "22")}
        self.gate.DB.save()
        before = self.path.read_bytes()
        with patch.object(os, "replace", side_effect=OSError("disk unavailable")):
            with self.assertRaises(OSError):
                self.restart()
        self.assertEqual(self.path.read_bytes(), before)
        self.assertNotIn("team_progress", self.gate.DB.data)
        self.assertEqual(self.restart().primary_weapon, ("starter", 110))
        saved = self.path.read_bytes()
        restored = json.loads(saved)
        self.assertEqual(restored["local_missions"]["11"]["demo"], old)
        self.assertEqual(restored["team_progress"]["11"]["receipts"], {"mission:demo": 100})
        self.assertNotIn("22", restored["team_progress"])
        self.restart()
        self.assertEqual(saved, self.path.read_bytes())
        self.restart(22)
        self.assertEqual(self.gate.DB.data["team_progress"]["22"]["receipts"], {"mission:demo": 100})

    def test_failed_final_write_keeps_previous_checkpoint(self):
        p = self.restart()
        p.position = self.demo.points[0].xyz
        self.assertTrue(p.interact(0))
        before = self.path.read_bytes()
        p.position = self.demo.points[1].xyz
        with patch.object(os, "replace", side_effect=OSError("disk unavailable")):
            with self.assertRaises(OSError):
                p.interact(1)
        self.assertEqual(before, self.path.read_bytes())
        self.assertNotIn("team_progress", self.gate.DB.data)
        self.assertEqual(p.progress()["step"], 1)
        self.assertTrue(p.interact(1))
        self.assertEqual(self.restart().primary_weapon, ("ally", 120))
        self.assertEqual(self.gate.DB.data["team_progress"]["11"]["receipts"], {"mission:demo": 100})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run the combined Haven trial against a disposable database.")
    parser.add_argument("server", nargs="?", type=Path, default=SERVER,
                        help="server directory of the assembled local checkout")
    args = parser.parse_args()
    SERVER = args.server.resolve()
    for module in ("gate", "mpack", "mission", "team_xp", "haven_state"):
        if not (SERVER / (module + ".py")).is_file():
            parser.error(f"The supplied server lacks {module}. Use an assembled trial checkout.")
    unittest.main(argv=[sys.argv[0]], verbosity=2)
