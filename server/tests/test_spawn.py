"""Run with Python 3.14 from the repository root: python -B server/tests/test_spawn.py"""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
with tempfile.TemporaryDirectory() as scratch, patch.dict(os.environ, DRGATE_DB=str(Path(scratch) / "test.json")):
    import gate


class SpawnTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {}, clear=True)
        env.start()
        self.addCleanup(env.stop)
        db = patch.object(gate.DB, "avatars", return_value={})
        db.start()
        self.addCleanup(db.stop)
        self.player = object.__new__(gate.GateSession)
        self.player.area_create = Mock(return_value=77)
        self.player.entity_call = Mock()

    def test_round_trip(self):
        os.environ["DRGATE_SPAWN_100202"] = "1, 2, -3.5"  # synthetic test position
        self.player.avatar_login(1)
        self.assertTrue(self.player._enter_space(100202))
        self.assertTrue(self.player._enter_space(100101))
        calls = self.player.entity_call.call_args_list
        self.assertEqual([(c.args[1], c.args[3]) for c in calls],
                         [(100101, [-31, 6, 110]), (100202, [1, 2, -3.5]), (100101, [-31, 6, 110])])
        for c in calls:
            self.assertEqual(c.args[0], "OnTeleportIn")
            self.assertEqual(c.kwargs["eid"], 77)

    def test_missing_position_skips_login_travel(self):
        os.environ["DRGATE_SPACENO"] = "100202"
        self.player.avatar_login(1)
        self.player.entity_call.assert_not_called()

    def test_legacy_override_is_local_to_start(self):
        os.environ["DRGATE_SPAWN"] = "1,2,3"
        self.assertEqual(gate.spawn_position(100101), [1, 2, 3])
        self.assertFalse(self.player._enter_space(100202))
        self.player.entity_call.assert_not_called()
        os.environ["DRGATE_SPAWN_100101"] = "4,5,6"
        self.assertEqual(gate.spawn_position(100101), [4, 5, 6])

    def test_invalid_overrides_never_fall_back(self):
        for value in ("", "1,2", "1,2,3,4", "1,x,3", "NaN,2,3", "1,inf,3", "1,2,1e39"):
            with self.subTest(value=value):
                os.environ["DRGATE_SPAWN_100101"] = value
                self.player.avatar_login(1)
                self.player.entity_call.assert_not_called()

    def test_disabled_or_invalid_space(self):
        for value in ("0", "-1", "bad", "2147483648"):
            os.environ["DRGATE_SPACENO"] = value
            self.player.avatar_login(1)
            self.player.entity_call.assert_not_called()


if __name__ == "__main__":
    unittest.main()
