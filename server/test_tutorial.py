"""Offline gate regression tests. Run with Python 3.14 from the repository root."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import tutorial_mission

try:
    import mission
except ModuleNotFoundError as error:
    if error.name != "mission":
        raise
    mission = None

with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, DRGATE_DB=str(Path(tmp) / "empty.json")):
    import gate


class TutorialTest(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = str(Path(folder.name) / "players.json")
        env = patch.dict(os.environ, DRGATE_TUTORIAL="1", DRGATE_SKIP_INTRO="0",
                         DRGATE_AVATAR="1", DRGATE_SPACENO="100101", DRGATE_TELEPORT="OnTeleportIn")
        env.start()
        self.addCleanup(env.stop)
        db = patch.object(gate, "DB", gate.GateDb(self.path))
        db.start()
        self.addCleanup(db.stop)
        self.restart()

    def restart(self):
        gate.DB = gate.GateDb(self.path)
        self.client = object.__new__(gate.GateSession)
        self.client.entity_call = Mock()
        self.client.area_create = Mock(return_value=b"avatar")

    def create(self):
        self.client.cs_ReqCreateAvatar(None, "hero", "sample", {})
        return next(reversed(gate.DB.avatars()))

    def test_creation_and_duplicate_login(self):
        role = self.create()
        self.client.cs_ReqAvatarLogin(None, role)
        calls = self.client.entity_call.call_args_list
        self.assertEqual([c.args[0] for c in calls],
                         ["OnCreateAvatarResult", "GameDBAvatarsRet", "OnLoginAvatarResult"])
        self.assertEqual(calls[1].args[1][role]["login_step"], 10)
        self.client.area_create.assert_not_called()

    def test_disk_resume_and_completion(self):
        role = self.create()
        for stage in (10, 20, 29):
            self.restart()
            self.client.login_reply()
            self.assertEqual(self.client.entity_call.call_args.args[1][role]["login_step"], stage)
            self.client.cs_ReqAvatarLogin(None, role)
            self.client.area_create.assert_not_called()
            self.assertTrue(gate.DB.complete_tutorial_stage(role, stage))
            self.assertFalse(gate.DB.complete_tutorial_stage(role, stage))
        self.restart()
        player = gate.DB.avatars()[role]
        self.assertEqual(player["login_step"], 30)
        self.assertTrue(player["tutorial_complete"])
        self.assertFalse(player["first_game"])
        self.client.cs_ReqAvatarLogin(None, role)
        self.assertEqual(self.client.entity_call.call_args.args[:2], ("OnTeleportIn", 100101))

    def test_wrong_stage_and_other_character(self):
        first, second = self.create(), self.create()
        self.assertFalse(gate.DB.complete_tutorial_stage(first, 29))
        self.assertFalse(gate.DB.complete_tutorial_stage("missing", 10))
        self.assertTrue(gate.DB.complete_tutorial_stage(first, 10))
        self.restart()
        self.assertEqual(gate.DB.avatars()[second]["login_step"], 10)

    def test_confirmations_handoff_only_once(self):
        role = self.create()
        for stage, expected in ((10, 20), (20, 29)):
            self.assertTrue(self.client.tutorial_stage_confirmed(role, stage))
            self.assertEqual(self.client.entity_call.call_args.args[1][role]["login_step"], expected)
            self.client.area_create.assert_not_called()
        self.assertTrue(self.client.tutorial_stage_confirmed(role, 29))
        self.assertFalse(self.client.tutorial_stage_confirmed(role, 29))
        self.client.area_create.assert_called_once()

    def test_interrupted_save(self):
        role = self.create()
        with patch.object(gate.os, "replace", side_effect=OSError), self.assertRaises(OSError):
            gate.DB.complete_tutorial_stage(role, 10)
        self.assertEqual(gate.DB.avatars()[role]["login_step"], 10)
        self.restart()
        self.assertEqual(gate.DB.avatars()[role]["login_step"], 10)

    def test_legacy_and_zero(self):
        gate.DB.add_avatar(dict(roleid="1", first_game=True, login_step=30, tutorial_complete=False))
        gate.DB.add_avatar(dict(roleid="2", first_game=True, login_step=0))
        gate.DB.add_avatar(dict(roleid="3", first_game=False))
        self.restart()
        self.assertEqual([gate.DB.avatars()[k]["login_step"] for k in ("1", "2", "3")], [30, 10, 30])

    def test_escape_does_not_overwrite_checkpoint(self):
        role = self.create()
        os.environ["DRGATE_SKIP_INTRO"] = "1"
        self.client.login_reply()
        self.assertEqual(self.client.entity_call.call_args.args[1][role]["login_step"], 30)
        self.client.cs_ReqAvatarLogin(None, role)
        self.assertEqual(self.client.entity_call.call_args.args[0], "OnTeleportIn")
        self.restart()
        self.assertEqual(gate.DB.avatars()[role]["login_step"], 10)

    def test_default_creation_compatible(self):
        del os.environ["DRGATE_TUTORIAL"]
        self.create()
        self.assertEqual(self.client.entity_call.call_args.args[0], "OnTeleportIn")


@unittest.skipIf(mission is None, "Requires the local mission adapter on the import path")
class MissionHandoffTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = str(Path(self.tmp.name) / "players.json")
        self.enterContext(patch.dict(os.environ, DRGATE_SKIP_INTRO="0"))
        self.enterContext(patch.object(gate, "DB", gate.GateDb(self.path)))
        gate.DB.add_avatar(dict(roleid="42", login_step=10, first_game=True))
        self.bindings = {10: "first", 20: "second"}
        self.start("first")

    def start(self, key, *, select=True):
        gate.DB = gate.GateDb(self.path)
        point = mission.Point((1, 2, 3), 1, "test")
        spec = mission.Mission(key, "sample", ("a", "b"), ("", ""), (point, point),
                               7, "fixture", ((), ("line",)), 9)
        cls = tutorial_mission.session_class(gate, mission, spec, self.bindings)
        self.client = object.__new__(cls)
        self.client.entity_call = Mock()
        self.client.area_create = Mock()
        if select:
            self.client.avatar_login(42)
            self.client.position = point.xyz

    def stage(self):
        return gate.DB.avatars()["42"]["login_step"]

    def before_last_action(self):
        self.assertTrue(self.client.accept())
        self.assertFalse(self.client.interact(1))
        self.assertTrue(self.client.interact(0))
        self.assertTrue(self.client.interact(1))  # dialogue only

    def test_restart_before_completion(self):
        self.before_last_action()
        self.start("first")
        self.assertEqual(self.stage(), 10)
        self.assertEqual(self.client.progress()["line"], 1)
        self.assertTrue(self.client.interact(1))
        self.assertEqual(self.stage(), 20)
        self.start("first")
        self.assertEqual(self.stage(), 20)
        self.start("second")
        self.before_last_action()
        self.assertTrue(self.client.interact(1))
        self.assertEqual(self.stage(), 29)
        self.client.area_create.assert_not_called()

    def test_unrelated_mission(self):
        self.start("other")
        self.before_last_action()
        self.assertTrue(self.client.interact(1))
        self.assertEqual(self.stage(), 10)

    def test_future_mission_and_temporary_skip(self):
        self.start("second")
        self.assertFalse(self.client.accept())
        self.start("first")
        self.before_last_action()
        with patch.dict(os.environ, DRGATE_SKIP_INTRO="1"):
            self.assertFalse(self.client.interact(1))
        self.assertEqual(self.stage(), 10)
        self.assertTrue(self.client.interact(1))
        self.assertEqual(self.stage(), 20)

    def test_recover_between_writes(self):
        self.before_last_action()
        save = gate.DB.save
        def fail_stage_write():
            if self.stage() == 20:
                raise OSError("simulated interruption")
            save()
        with patch.object(gate.DB, "save", fail_stage_write), self.assertRaises(OSError):
            self.client.interact(1)
        self.assertEqual(self.stage(), 10)
        self.start("first", select=False)
        self.client.login_reply()
        self.assertEqual(self.client.entity_call.call_args.args[1]["42"]["login_step"], 20)
        self.assertIsNone(self.client.role)
        self.client.area_create.assert_not_called()
        self.client.avatar_login(42)
        self.assertEqual(self.stage(), 20)
        self.assertEqual(self.client.progress()["step"], 2)
        self.start("first")
        self.assertEqual(self.stage(), 20)

    def test_reconnect_after_second_mission_stops_at_role_screen(self):
        self.before_last_action()
        self.assertTrue(self.client.interact(1))
        self.start("second")
        self.before_last_action()
        with patch.object(gate.DB, "complete_tutorial_stage", return_value=False):
            self.assertTrue(self.client.interact(1))
        self.assertEqual(self.stage(), 20)
        gate.DB.add_avatar(dict(roleid="43", login_step=20, first_game=True))
        gate.DB.data["local_missions"]["43"] = {"second": {"step": 2}}
        gate.DB.save()
        self.start("second", select=False)
        with patch.dict(os.environ, DRGATE_SKIP_INTRO="1"):
            self.client.login_reply()
            self.assertEqual(self.stage(), 20)
        self.client.login_reply()
        roles = self.client.entity_call.call_args.args[1]
        self.assertEqual(roles["42"]["login_step"], 29)
        self.assertFalse(roles["42"]["tutorial_complete"])
        self.assertEqual(roles["43"]["login_step"], 20)
        self.assertIsNone(self.client.role)
        self.client.area_create.assert_not_called()
        self.start("second", select=False)
        self.assertEqual(self.stage(), 29)

    def test_reject_ambiguous_or_role_screen_mapping(self):
        for bindings in ({10: "first", 20: "first"}, {29: "first"}, {10: ""}):
            self.bindings = bindings
            with self.assertRaises(ValueError):
                self.start("first")


if __name__ == "__main__":
    unittest.main()
