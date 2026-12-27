"""Offline synthetic regression tests for tools/gamedata.py. Zero process access or game data. -G"""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import unittest


GAMEDATA_PATH = Path(__file__).resolve().parents[1] / "gamedata.py"


def load_gamedata():
    spec = importlib.util.spec_from_file_location("gamedata_tested", str(GAMEDATA_PATH))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class GamedataTests(unittest.TestCase):
    def test_import_has_no_side_effects(self):
        with patch.object(subprocess, "run", side_effect=AssertionError("subprocess called on import")):
            mod = load_gamedata()
        self.assertTrue(callable(mod.main))
        self.assertTrue(mod.TABLES)

    def test_table_inventory_structure_and_live_keys(self):
        mod = load_gamedata()
        all_names = [name for group in mod.TABLES.values() for name in group.split()]
        self.assertEqual(len(all_names), len(set(all_names)), "Duplicate entries in TABLES")
        for live_name in mod.LIVE:
            self.assertIn(live_name, all_names)
        for required in ("SpaceData", "VendorType", "VendorItem", "TargetListenData", "UPropertyPath"):
            self.assertIn(required, all_names)
        # The quest scripts are no longer one named table: livetable.py reads all of them.
        self.assertEqual(mod.QUESTS, "Universal.UData.TaskFlowData.*")
        self.assertNotIn("taskData_10001", all_names)

    def test_find_pid_uses_create_no_window_and_filters_rows(self):
        mod = load_gamedata()
        captured = {}

        def fake_run(cmd, **kwargs):
            captured["cmd"] = cmd
            captured["kwargs"] = kwargs
            return SimpleNamespace(
                returncode=0,
                stdout='"INFO: extra, comma text"\n"other.exe","999","Console","1","10 K"\n"drloader.exe","4321","Console","1","500 K"\n',
            )

        with patch.object(mod.subprocess, "run", side_effect=fake_run):
            self.assertEqual(mod.find_pid(), "4321")
        if sys.platform == "win32":
            self.assertEqual(captured["kwargs"].get("creationflags"), subprocess.CREATE_NO_WINDOW)

        # Zero matches or multiple matches exit cleanly
        for stdout in (
            '"INFO: No tasks are running, none found."\n',
            '"drloader.exe","111","Console","1","1 K"\n"drloader.exe","222","Console","1","1 K"\n',
        ):
            with patch.object(mod.subprocess, "run", return_value=SimpleNamespace(returncode=0, stdout=stdout)):
                with self.assertRaises(SystemExit):
                    mod.find_pid()

        # Non-zero tasklist returncode exits cleanly
        with patch.object(mod.subprocess, "run", return_value=SimpleNamespace(returncode=1, stdout="")):
            with self.assertRaises(SystemExit):
                mod.find_pid()

    def test_cli_validation_rejects_bad_pid(self):
        mod = load_gamedata()
        for bad in (["abc"], ["0"], ["-5"], ["123", "456"]):
            with self.subTest(bad=bad):
                with self.assertRaises(SystemExit) as ctx:
                    mod.main(bad)
                self.assertIn("usage:", str(ctx.exception))

    def test_tool_passes_isolated_no_bytecode_and_no_window(self):
        mod = load_gamedata()
        captured = {}

        def fake_run(cmd, **kwargs):
            captured["cmd"] = cmd
            captured["kwargs"] = kwargs
            return SimpleNamespace(returncode=0)

        with patch.object(mod.subprocess, "run", side_effect=fake_run), patch("sys.stdout", new_callable=io.StringIO):
            self.assertTrue(mod.tool("Test", "tables.py", "a", 2))
        self.assertEqual(captured["cmd"][:3], [sys.executable, "-I", "-B"])
        if sys.platform == "win32":
            self.assertEqual(captured["kwargs"].get("creationflags"), subprocess.CREATE_NO_WINDOW)

    def test_dump_removed_on_success_and_zero_byte_tables_flagged_missing(self):
        mod = load_gamedata()
        with tempfile.TemporaryDirectory() as tmp:
            dump_path = Path(tmp) / "gamedata_dump.json"

            def fake_tool(what, name, *args):
                if name == "pydump.py":
                    dump_path.write_text("[]", encoding="utf-8")
                elif name == "tables.py":
                    # Write one valid non-empty table and one 0-byte truncated table
                    tdir = Path(tmp) / "tables"
                    (tdir / "VendorType.json").write_text('{"1":{}}\n', encoding="utf-8")
                    (tdir / "VendorItem.json").write_bytes(b"")
                return True

            buf = io.StringIO()
            with patch.object(mod, "RUNTIME", tmp), patch.object(mod, "tool", side_effect=fake_tool), patch("sys.stdout", buf):
                rc = mod.main(["4321"])
            self.assertEqual(rc, 0)
            self.assertFalse(dump_path.exists(), "Temp dump should be deleted on success")
            out = buf.getvalue()
            self.assertIn("shops: still missing: VendorItem", out)
            self.assertNotIn("VendorType", out.split("shops:")[1].splitlines()[0])

    def test_dump_preserved_when_tables_or_rpcnames_fails(self):
        mod = load_gamedata()
        for fail_tool in ("tables.py", "rpcnames.py"):
            with self.subTest(fail_tool=fail_tool), tempfile.TemporaryDirectory() as tmp:
                dump_path = Path(tmp) / "gamedata_dump.json"

                def fake_tool(what, name, *args):
                    if name == "pydump.py":
                        dump_path.write_text('[{"ok":1}]', encoding="utf-8")
                        return True
                    return name != fail_tool

                err = io.StringIO()
                with patch.object(mod, "RUNTIME", tmp), patch.object(mod, "tool", side_effect=fake_tool), \
                        patch("sys.stdout", new_callable=io.StringIO), patch("sys.stderr", err):
                    rc = mod.main(["4321"])
                self.assertEqual(rc, 1)
                self.assertTrue(dump_path.exists(), f"Dump must be preserved when {fail_tool} fails")
                self.assertIn(fail_tool, err.getvalue())

    def test_partial_dump_cleaned_up_on_pydump_failure_and_interrupt(self):
        mod = load_gamedata()
        # 1. pydump failure leaves no partial dump
        with tempfile.TemporaryDirectory() as tmp:
            dump_path = Path(tmp) / "gamedata_dump.json"

            def fake_pydump_fail(what, name, *args):
                dump_path.write_text("partial", encoding="utf-8")
                return False

            with patch.object(mod, "RUNTIME", tmp), patch.object(mod, "tool", side_effect=fake_pydump_fail):
                with self.assertRaises(SystemExit):
                    mod.main(["4321"])
            self.assertFalse(dump_path.exists(), "Partial dump must be cleaned up when pydump fails")

        # 2. KeyboardInterrupt during tables.py cleans up dump via finally
        with tempfile.TemporaryDirectory() as tmp:
            dump_path = Path(tmp) / "gamedata_dump.json"

            def fake_interrupt(what, name, *args):
                if name == "pydump.py":
                    dump_path.write_text("[]", encoding="utf-8")
                    return True
                raise KeyboardInterrupt

            with patch.object(mod, "RUNTIME", tmp), patch.object(mod, "tool", side_effect=fake_interrupt):
                with self.assertRaises(KeyboardInterrupt):
                    mod.main(["4321"])
            self.assertFalse(dump_path.exists(), "Dump must be cleaned up on interrupt")


if __name__ == "__main__":
    unittest.main()
