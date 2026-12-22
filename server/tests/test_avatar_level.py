"""Offline regression test. Run with python -I server/tests/test_avatar_level.py."""
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest.mock import patch


class AvatarLevelTest(unittest.TestCase):
    def test_level_across_logins(self):
        with tempfile.TemporaryDirectory() as tmp:
            # Keep gate's import-time file lookups away from the user's runtime.
            server = Path(tmp) / "server"
            server.mkdir()
            for name in ("gate.py", "mpack.py", "team_xp.py"):
                shutil.copyfile(Path(__file__).resolve().parents[1] / name, server / name)
            path = str(Path(tmp) / "avatars.json")
            with patch.dict(os.environ, DRGATE_DB=path, DRGATE_AVATAR="1", DRGATE_SPACENO="0"), \
                    patch.object(sys, "path", [str(server), *sys.path]), patch.dict(sys.modules):
                sys.modules.pop("gate", None)
                sys.modules.pop("mpack", None)
                import gate

                class Observer(gate.GateSession):
                    def __init__(self):
                        self.props = None

                    def area_create(self, cls, props):
                        self.props = props
                        return b"player"

                    def entity_call(self, *args, **kwargs):
                        pass

                player = Observer()
                player.cs_ReqCreateAvatar(b"account", "test", "Trial", {"level": 9})
                uid, avatar = next(iter(gate.DB.avatars().items()))
                with self.subTest(new_character=True):
                    self.assertEqual(player.props["level"], 1)
                    self.assertEqual(avatar.get("level", 1), 1)
                for saved, expected in [(7, 7), (1, 1), (None, 1), (0, 1), (-1, 1),
                                        (True, 1), ("7", 1), (2.5, 1)]:
                    with self.subTest(saved=saved):
                        if saved is None:
                            avatar.pop("level", None)  # old save
                        else:
                            avatar["level"] = saved
                        gate.DB.save()
                        before = Path(path).read_bytes()
                        with patch.object(gate, "DB", gate.GateDb(path)):
                            player.cs_ReqAvatarLogin(b"account", uid)
                        self.assertIs(type(player.props["level"]), int)
                        self.assertEqual(player.props["level"], expected)
                        self.assertEqual(Path(path).read_bytes(), before)


if __name__ == "__main__":
    unittest.main()
