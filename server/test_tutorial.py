"""Offline gate regression tests. Run with Python 3.14 from the repository root."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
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


if __name__ == "__main__":
    unittest.main()
