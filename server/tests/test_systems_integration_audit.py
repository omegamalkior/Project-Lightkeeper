"""Systems-integration stability, path containment, table cache, and prior-AI guard tests. -G"""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


SERVER = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(SERVER), *sys.path]):
    import drserver
    import gate


class CdnContainmentTests(unittest.TestCase):
    def test_blocks_host_traversal_drive_and_backslash_escapes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            content = root / "content"
            dump = root / "dump"
            secret = root / "secret.txt"
            (content / "g108na.update.easebar.com").mkdir(parents=True)
            dump.mkdir(parents=True)
            secret.write_text("private", encoding="utf-8")
            (content / "g108na.update.easebar.com" / "ok.txt").write_text("ok", encoding="utf-8")
            (dump / "patch.txt").write_text("patch", encoding="utf-8")

            secret_posix = secret.as_posix()
            with patch.object(drserver, "CONTENT_DIR", str(content)), \
                 patch.object(drserver, "DUMP_PATCH_DIR", str(dump)):
                self.assertIsNone(drserver.cdn_file("..", "/secret.txt"))
                self.assertIsNone(drserver.cdn_file("..\\..", "/secret.txt"))
                self.assertIsNone(drserver.cdn_file("g108na.update.easebar.com", f"/{secret_posix}"))
                self.assertIsNone(drserver.cdn_file("g108na.update.easebar.com", f"/pl/Global_{secret_posix}"))
                self.assertIsNone(drserver.cdn_file("g108na.update.easebar.com", "\\secret.txt"))
                self.assertIsNone(drserver.cdn_file("g108na.update.easebar.com", "/..\\secret.txt"))
                self.assertIsNone(drserver.cdn_file("C:", "/secret.txt"))
                self.assertIsNone(drserver.cdn_file("", "/ok.txt"))
                # Legitimate overrides and dump patch lookups stay intact.
                self.assertEqual(
                    Path(drserver.cdn_file("g108na.update.easebar.com", "/ok.txt")).resolve(),
                    (content / "g108na.update.easebar.com" / "ok.txt").resolve(),
                )
                self.assertEqual(
                    Path(drserver.cdn_file("g108na.update.easebar.com", "/pl/Global_patch.txt")).resolve(),
                    (dump / "patch.txt").resolve(),
                )


class GameTableCacheAndConsoleTests(unittest.TestCase):
    def test_stat_keyed_cache_hits_and_invalidates_on_edit_or_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            table_file = Path(tmp) / "SpaceData.json"
            table_file.write_text(json.dumps({"100101": {"name": "Haven"}}), encoding="utf-8")
            with patch.object(gate, "TABLES", tmp), patch.dict(gate._TABLE_CACHE, {}, clear=True):
                first = gate.game_table("SpaceData")
                second = gate.game_table("SpaceData")
                self.assertIs(first, second)
                self.assertEqual(first["100101"]["name"], "Haven")

                # Update size/mtime: cache invalidates automatically.
                table_file.write_text(json.dumps({"100101": {"name": "Haven Updated"}}), encoding="utf-8")
                third = gate.game_table("SpaceData")
                self.assertIsNot(first, third)
                self.assertEqual(third["100101"]["name"], "Haven Updated")

                # Delete file: cache evicts and returns empty dict.
                table_file.unlink()
                self.assertEqual(gate.game_table("SpaceData"), {})

    def test_drgate_console_recovers_after_truncation_and_bad_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            console_path = Path(tmp) / "console.jsonl"
            console_path.write_text('["quest", 10001]\n', encoding="utf-8")
            seen = []
            logs = []

            class FakeSession:
                avatar_id = b"avatar1"
                console_at = 0

                def console(self, kind, args):
                    seen.append((kind, args))

                def log(self, msg):
                    logs.append(msg)

            sess = FakeSession()
            with patch.dict(os.environ, {"DRGATE_CONSOLE": str(console_path)}):
                gate.GateSession.cs_System__ClientKeepAlive(sess, b"avatar1")
                self.assertEqual(seen, [("quest", [10001])])
                self.assertGreater(sess.console_at, 0)

                # Overwrite with a shorter command (simulating `>` instead of `>>`).
                console_path.write_text('["q", 1]\n', encoding="utf-8")
                gate.GateSession.cs_System__ClientKeepAlive(sess, b"avatar1")
                self.assertEqual(seen, [("quest", [10001]), ("q", [1])])

                # Malformed JSON line is logged without raising.
                with console_path.open("a", encoding="utf-8") as fh:
                    fh.write("{bad json\n")
                gate.GateSession.cs_System__ClientKeepAlive(sess, b"avatar1")
                self.assertTrue(any("console:" in m for m in logs))


class PriorAiRegressionGuardsTests(unittest.TestCase):
    def test_legacy_partial_pub_info_defaults_and_team_xp_persist_across_reopen(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "gate_db.json"
            db_path.write_text(json.dumps({
                "avatars": {
                    "1000000001": {
                        "roleid": "1000000001",
                        "name": "Wolf",
                        "login_step": 30,
                        "pub_info": {"teamLevel": 1},
                    }
                }
            }), encoding="utf-8")
            db = gate.GateDb(str(db_path))
            avatars = db.avatars()
            info = avatars["1000000001"]["pub_info"]
            self.assertEqual(info["name"], "Wolf")
            self.assertEqual(info["region"], 0)
            self.assertIn("lastOnline", info)
            self.assertEqual(info["teamLevel"], 1)

            levels = {1: {"exp": 100}, 2: {"exp": 200}}
            with patch.object(gate.rewards, "team_levels", return_value=levels):
                self.assertTrue(db.award_team_xp("1000000001", "audit-xp-1", 120))
                self.assertFalse(db.award_team_xp("1000000001", "audit-xp-1", 120))
            reopened = gate.GateDb(str(db_path))
            reopened_avatars = reopened.avatars()
            self.assertEqual(reopened_avatars["1000000001"]["pub_info"]["name"], "Wolf")
            self.assertEqual(reopened_avatars["1000000001"]["teamLevel"], 2)
            self.assertEqual(reopened_avatars["1000000001"]["teamExp"], 20)

    def test_independent_equipment_copy_swap_rejects_unowned_without_mutation(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "gate_db.json"
            db_path.write_text(json.dumps({
                "avatars": {
                    "1000000002": {
                        "roleid": "1000000002",
                        "name": "Quineth",
                        "login_step": 30,
                    }
                }
            }), encoding="utf-8")
            db = gate.GateDb(str(db_path))
            self.assertTrue(db.grant_and_equip_primary("1000000002", 308, "copy-alpha", 9001))
            before = db_path.read_bytes()
            with self.assertRaises(ValueError):
                db.equip_primary("1000000002", 308, "copy-missing")
            self.assertEqual(db_path.read_bytes(), before)
            reopened = gate.GateDb(str(db_path))
            self.assertEqual(reopened.primary_weapon("1000000002", 308), ("copy-alpha", 9001))


if __name__ == "__main__":
    unittest.main()
