"""Offline gameplay handlers with real local serialization and temporary profiles."""
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

SERVER = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SERVER))


def player_for(gate):
    class Player(gate.GateSession):
        def __init__(self):
            self.entity_id = b"account"
            self.guids = {self.entity_id: 1}
            self.calls = []
            self.outgoing = []
            self.messages = []

        def log(self, text):
            self.messages.append(text)

        def call(self, name, body=b""):
            self.outgoing.append((name, gate.pb_parse(body)))

        def entity_call(self, name, *args, eid=None):
            self.calls.append((name, args))
            return super().entity_call(name, *args, eid=eid)

        def area_create(self, kind, props):
            self.props = props.copy()
            return super().area_create(kind, props)

        def move(self, xyz, *, avatar=None, embedded=None):
            f = gate.pb_field
            vector = b"".join(struct.pack("<Bf", 8 * i + 5, value) for i, value in enumerate(xyz, 1))
            info = f(4, vector) + (f(9, embedded) if embedded else b"")
            body = f(1, avatar or self.avatar_id) + f(2, info)
            header = struct.pack("<IH", len(body) + 2, gate.GAME_SERVICE.index("update_pos_info"))
            self.game_message(header + body)

        def teleport(self):
            packet = [fields for name, fields in self.outgoing if name == "entity_method"][-1]
            args = gate.mpack.unpack(packet[11][0])
            return args[0], args[2]

    return Player()


class GameplayTest(unittest.TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.file = self.directory / "characters.json"
        self.enterContext(patch.dict(os.environ))
        for key in list(os.environ):
            if key.startswith(("LIGHTKEEPER_", "DRGATE_")):
                del os.environ[key]
        os.environ["DRGATE_DB"] = str(self.file)
        self.enterContext(patch.dict(sys.modules))
        for module in ("gate", "mission", "walk", "drserver", "mpack"):
            sys.modules.pop(module, None)
        import gate
        self.gate = gate
        self.db = gate.DB
        self.assertEqual(Path(self.db.path), self.file.resolve())

    def restart(self):
        self.db = self.gate.DB = self.gate.GateDb(self.file)

    def add(self, role="11"):
        self.db.add_avatar({"roleid": role, "name": "Trial", "level": 7})

    def install_trial(self):
        import mission
        import walk
        points = tuple(mission.Point((10 * i, 2, 3), 1, "sample") for i in range(5))
        script = ((), (), (("speaker", "test"),), (), ())
        spec = mission.Mission("demo", "Sample", tuple("abcde"), (), points, 20, "sample", script, 9)
        os.environ["LIGHTKEEPER_HAVEN_TRIAL"] = "synthetic"
        with patch.object(walk, "load_archive", return_value=spec):
            import drserver
        self.assertIs(drserver.gate.DB, self.db)
        return spec

    def test_creation_login_and_roster_use_the_same_file(self):
        player = player_for(self.gate)
        player.cs_ReqCreateAvatar(None, "sample", "Test", {
            "bodyType": 2, "level": 500, "pub_info": {"teamLevel": 99}, "fishing": {"tokens": 100},
        })
        role = str(player.props["uid"])
        self.assertEqual(player.props["level"], 1)
        self.assertNotIn("fishing", self.db.avatars()[role])
        self.assertEqual(self.db.profile.roles(), (role,))

        def stage(draft):
            draft.system("avatar").update(level=9, fishing={"tokens": 25})
            draft.character(108)["vitals"] = {"hp": 43, "maxhp": 81, "shield": 8, "maxshield": 30}
            draft.settings["captions"] = True
            return True

        self.db.profile.transact(role, stage)
        self.db.award_team_xp(role, "verified", 100)
        self.restart()
        fresh = player_for(self.gate)
        fresh.login_reply()
        roster = fresh.calls[-1][1][0][role]
        self.assertEqual(roster["pub_info"]["teamLevel"], 2)
        self.assertEqual(roster["bodyType"], 2)
        self.assertEqual(self.db.avatars()[role]["pub_info"]["name"], "Test")
        self.assertNotIn("fishing", roster)
        self.assertNotIn("receipts", json.dumps(roster))
        before = self.file.read_bytes()
        fresh.cs_ReqAvatarLogin(None, int(role))
        self.assertEqual(fresh.props["level"], 9)
        self.assertEqual(fresh.props["hp"], 43)
        self.assertEqual(fresh.props["shield"], 8)
        self.assertEqual(before, self.file.read_bytes())
        self.assertFalse((self.directory / "lightkeeper-progress.json").exists())

    def test_first_slot_survives_restart_and_finishes_without_losing_progress(self):
        self.assertEqual(self.db.roster(), {})
        self.assertFalse(self.file.exists())
        player = player_for(self.gate)
        player.login_reply()
        roster = player.calls[-1][1][0]
        role, = roster
        self.assertEqual(len(role), 10)
        self.assertEqual(roster[role]["login_step"], 29)
        public = roster[role]["pub_info"]
        self.assertEqual([public[key] for key in ("bodyType", "voice", "pronoun")], [0, 2, 2])
        before = self.file.read_bytes()
        self.restart()
        self.assertEqual(list(self.db.roster(offer=True)), [role])
        self.assertEqual(self.file.read_bytes(), before)

        def prepare(draft):
            draft.system("play")["character"] = 23
            draft.system("avatar").update(level=6, fishing={"tokens": 7})
            draft.settings["captions"] = True
            return True

        self.db.profile.transact(role, prepare)
        self.db.award_team_xp(role, "old", 100)
        self.db.grant_and_equip_primary(role, 23, "selected", 321)
        self.db.grant_and_equip_primary(role, 108, "default", 111)
        self.restart()
        args = {"uid": int(role), "bodyType": 1, "voice": 3, "level": 90,
                "roleid": "44", "pub_info": {"teamLevel": 99}, "fishing": {}}
        old_revision = self.db.profile.revision
        player.cs_ReqCreateAvatar(None, "sample", "Named", args)
        self.assertIn(("OnCreateAvatarResult", (0, int(role))), player.calls)
        self.assertEqual(args["uid"], int(role))
        self.assertEqual(player.props["uid"], int(role))
        self.assertEqual(player.props["Role_roleID"], "h23")
        self.assertEqual(player.props["Reliquary_nowReliquaryID"], 23)
        self.assertEqual(player.primary_weapon, ("selected", 321))
        self.restart()
        self.assertEqual(self.db.profile.roles(), (role,))
        self.assertEqual(self.db.profile.revision, old_revision + 1)
        avatar = self.db.avatars()[role]
        self.assertEqual((avatar["level"], avatar["name"], avatar["login_step"]), (6, "Named", 30))
        self.assertNotIn("uid", avatar)
        self.assertEqual(avatar["fishing"], {"tokens": 7})
        self.assertTrue(self.db.profile.read(role).settings["captions"])
        info = self.db.roster(offer=True)[role]["pub_info"]
        self.assertEqual((info["teamLevel"], info["voice"], info["bodyType"]), (2, 3, 1))
        self.assertEqual(info["name"], "Named")
        self.assertEqual(info["region"], 0)
        self.assertIsInstance(info["lastOnline"], int)
        self.assertEqual(avatar["pub_info"], info)

    def test_finish_is_retryable_only_while_pending(self):
        role, = self.db.roster(offer=True)
        before = self.file.read_bytes()
        player = player_for(self.gate)
        with patch.object(os, "replace", side_effect=OSError("unavailable")):
            player.cs_ReqCreateAvatar(None, "sample", "Test", {"uid": role})
        self.assertEqual(player.calls[-1], ("OnCreateAvatarResult", (1, 0)))
        self.assertFalse(hasattr(player, "props"))
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(self.db.avatars()[role]["login_step"], 29)
        self.restart()
        player.cs_ReqCreateAvatar(None, "sample", "Test", {"uid": role})
        self.assertEqual(player.props["uid"], int(role))
        before = self.file.read_bytes()
        for uid in (int(role), "0" + role, "11", False, 1.5):
            player.cs_ReqCreateAvatar(None, "sample", "Duplicate", {"uid": uid})
            self.assertEqual(player.calls[-1], ("OnCreateAvatarResult", (1, 0)))
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(self.db.profile.roles(), (role,))

    def test_unknown_role_and_create_failure_never_report_success(self):
        self.add()
        player = player_for(self.gate)
        before = self.file.read_bytes()
        for unknown in (True, -1, "011", 99, "bad"):
            player.cs_ReqAvatarLogin(None, unknown)
            self.assertEqual(player.calls[-1][0], "OnLoginAvatarResult")
            self.assertNotEqual(player.calls[-1][1][0], 0)
        with self.assertRaises(ValueError):
            player.avatar_login(99)
        with patch.object(os, "replace", side_effect=OSError("test failure")):
            player.cs_ReqCreateAvatar(None, "sample", "test", {})
        self.assertEqual(player.calls[-1][0], "OnCreateAvatarResult")
        self.assertNotEqual(player.calls[-1][1][0], 0)
        self.assertFalse(hasattr(player, "props"))
        self.assertEqual(self.file.read_bytes(), before)
        self.assertEqual(self.db.profile.roles(), ("11",))

    def test_login_refresh_picks_up_external_writes_and_rejects_damage(self):
        self.add()
        other = self.gate.GateDb(self.file)
        other.add_avatar({"roleid": "22", "level": 17})
        player = player_for(self.gate)
        player.cs_ReqAvatarLogin(None, "22")
        self.assertEqual(player.props["level"], 17)
        other.avatars()["22"]["level"] = False
        other.save()
        self.assertEqual(self.db.roster()["22"]["level"], 1)
        player.cs_ReqAvatarLogin(None, "22")
        self.assertEqual(player.props["level"], 1)
        self.file.write_bytes(b"{")
        player.cs_ReqAvatarLogin(None, "22")
        self.assertNotEqual(player.calls[-1][1][0], 0)
        self.assertEqual(self.file.read_bytes(), b"{")
        self.assertEqual(self.db.profile.roles(), ("11", "22"))

    def test_movement_to_disk_to_real_teleport_across_processes(self):
        self.add()
        self.add("22")
        player = player_for(self.gate)
        player.cs_ReqAvatarLogin(None, "11")
        start = player.teleport()
        before = self.file.read_bytes()
        with patch("progress.world.time.monotonic", return_value=100):
            player.move([3, 4, 5])
            player.move([float("nan"), 0, 1])
            player.move([3, 4, 5], embedded=b"other")
            player.move([3, 4, 5], avatar=b"other")
            player.move([3, 4])
        self.assertEqual(before, self.file.read_bytes())
        with patch("progress.world.time.monotonic", return_value=102):
            player.move([3, 4, 5])
        self.assertEqual(before, self.file.read_bytes())
        with patch("progress.world.time.monotonic", return_value=103):
            player.move([3, 4, 5])
        self.assertNotEqual(before, self.file.read_bytes())
        player.cs_ReqAvatarLogin(None, 22)
        self.assertEqual(player.teleport(), start)
        after = self.file.read_bytes()
        code = """
import sys
sys.path.insert(0, sys.argv[1])
from test_gameplay_saves import player_for
import gate
player = player_for(gate)
player.cs_ReqAvatarLogin(None, 11)
assert player.props["level"] == 7
assert player.teleport() == (100101, [3, 4, 5])
"""
        subprocess.run([sys.executable, "-IB", "-c", code, str(Path(__file__).resolve().parent)],
                       check=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self.assertEqual(after, self.file.read_bytes())
        with patch.dict(os.environ, DRGATE_SPAWN="7,8,9"):
            player.avatar_login(11)
            self.assertEqual(player.teleport(), (100101, [7, 8, 9]))
        with patch.dict(os.environ, DRGATE_SPACENO="222"):
            player.calls.clear()
            player.avatar_login(11)
            self.assertFalse(player.calls)

    def test_failed_autosave_then_retry_and_external_change(self):
        self.add()
        player = player_for(self.gate)
        player.avatar_login(11)
        before = self.file.read_bytes()
        with patch("progress.world.time.monotonic", side_effect=[100, 102]), \
                patch.object(os, "replace", side_effect=OSError("busy")):
            player.move([5, 2, 7])
            player.move([5, 2, 7])
        self.assertEqual(self.file.read_bytes(), before)
        self.assertIn("checkpoint failed", player.messages[-1])
        with patch("progress.world.time.monotonic", side_effect=[113, 115]):
            player.move([5, 2, 7])
            player.move([5, 2, 7])
        other = self.gate.GateDb(self.file)
        other.award_team_xp(11, "other", 25)
        current = self.file.read_bytes()
        with patch("progress.world.time.monotonic", side_effect=[130, 132]):
            player.move([9, 8, 3])
            player.move([9, 8, 3])
        self.assertIn("checkpoint paused", player.messages[-1])
        self.assertEqual(self.file.read_bytes(), current)
        self.restart()
        player.avatar_login(11)
        self.assertEqual(player.teleport(), (100101, [5, 2, 7]))
        self.assertEqual(self.db.profile.read(11).system("team")["xp"], 25)

    def test_walk_dwell_dialogue_restart_and_single_completion_credit(self):
        self.add()
        self.add("22")
        self.db.grant_and_equip_primary(11, 108, "a", 101)
        self.db.grant_and_equip_primary(11, 20, "b", 202)
        spec = self.install_trial()
        player = player_for(self.gate)
        player.cs_ReqAvatarLogin(None, 11)
        self.assertEqual(player.primary_weapon, ("a", 101))
        self.assertTrue(player.accept())
        for step, point in enumerate(spec.points):
            if step == 2:
                player.move(point.xyz)
                self.assertTrue(player.interact(step, read_line=True))
                self.restart()
                player = player_for(self.gate)
                player.cs_ReqAvatarLogin(None, 11)
                self.assertEqual(player.progress()["line"], 1)
                self.assertEqual(player.teleport(), (100101, list(point.xyz)))
            with patch("walk.time.monotonic", side_effect=[100, 103]):
                player.move(point.xyz)
                player.move(point.xyz)
            self.assertEqual(player.progress()["step"], step + 1)
            if step < len(spec.steps) - 1:
                self.assertNotIn("team_progress", self.db.data)
        self.restart()
        player = player_for(self.gate)
        player.cs_ReqAvatarLogin(None, 11)
        self.assertEqual(player.props["Reliquary_nowReliquaryID"], 20)
        self.assertEqual(player.props["Role_roleID"], "h20")
        self.assertEqual(player.primary_weapon, ("b", 202))
        self.assertEqual(self.db.avatars()["11"]["pub_info"]["teamLevel"], 2)
        completion = player.progress()
        self.assertTrue(player.equip(False))
        before = self.file.read_bytes()
        for _ in range(2):
            self.restart()
            self.assertFalse(self.db.save_mission("11", spec, completion))
        self.assertEqual(before, self.file.read_bytes())
        self.restart()
        player.cs_ReqAvatarLogin(None, 11)
        self.assertEqual(player.primary_weapon, ("a", 101))
        self.assertEqual(player.props["Role_roleID"], "h108")
        self.assertTrue(player.equip(True))
        self.restart()
        player.cs_ReqAvatarLogin(None, 11)
        self.assertEqual(player.primary_weapon, ("b", 202))
        self.assertEqual(self.db.data["team_progress"]["11"]["receipts"], {"mission:demo": 100})
        player.cs_ReqAvatarLogin(None, 22)
        self.assertEqual(player.progress(), {})
        self.assertIsNone(player.primary_weapon)

    def test_invalid_trial_resume_is_rejected_before_success(self):
        self.add()
        self.db.data["local_missions"] = {"11": {"demo": {
            "step": 1, "position": [0, 2, 3], "unlocked": 20, "equipped": True, "target": 9}}}
        self.db.save()
        self.install_trial()
        before = self.file.read_bytes()
        player = player_for(self.gate)
        player.cs_ReqAvatarLogin(None, "11")
        self.assertNotEqual(player.calls[0][1][0], 0)
        self.assertFalse(hasattr(player, "props"))
        self.assertNotIn("team_progress", self.db.data)
        self.assertEqual(before, self.file.read_bytes())


if __name__ == "__main__":
    unittest.main()
