"""Synthetic CLI checks. Run with python -I tools/tests/test_language_coverage.py."""

import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


TOOL = Path(__file__).resolve().parents[1] / "check_language_coverage.py"


def _load_tool():
    spec = importlib.util.spec_from_file_location("check_language_coverage", TOOL)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


CHECKER = _load_tool()


def records():
    return {
        f"GameConfig/LangExData/{code}/{stem}{code}.json": [1, 0, "0" * 32, 0, 0, 0]
        for code in ("en", "ja", "cn", "hk", "es_la")
        for stem in ("", "patch_", "patchGame_")
    }


class LanguageIndexTest(unittest.TestCase):
    def run_check(self, payload, expected, *args, packs=None, use_subprocess=False):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "loadJson.txt"
            raw = payload if isinstance(payload, str) else json.dumps(payload)
            path.write_bytes(raw.encode("utf-8-sig"))
            files = {path: path.read_bytes()}
            for name, content in (packs or {}).items():
                pack = path.parent / name
                pack.write_bytes(content)
                files[pack] = content
            if use_subprocess:
                run = subprocess.run([sys.executable, "-I", "-B", TOOL, directory, *args],
                                     capture_output=True, text=True, timeout=60)
                returncode, stdout, stderr = run.returncode, run.stdout, run.stderr
            else:
                out_buf, err_buf = io.StringIO(), io.StringIO()
                with contextlib.redirect_stdout(out_buf), contextlib.redirect_stderr(err_buf):
                    returncode = CHECKER.main([directory, *args])
                stdout, stderr = out_buf.getvalue(), err_buf.getvalue()
            self.assertEqual(returncode, expected, stderr)
            self.assertEqual({p: p.read_bytes() for p in path.parent.iterdir()}, files)
            self.assertNotIn(directory, stdout + stderr)
            return stdout

    def test_complete(self):
        self.run_check(records(), 0)

    def test_startup_only(self):
        index = records()
        del index["GameConfig/LangExData/ja/ja.json"]
        output = self.run_check(index, 1)
        self.assertRegex(output, r"ja\s+yes\s+yes\s+no")
        self.run_check(index, 0, "--language", "en")
        self.run_check(index, 1, "--language", "ja")

    def test_no_cross_language_substitution(self):
        index = records()
        index["GameConfig/LangExData/cn/ts.json"] = index.pop("GameConfig/LangExData/hk/hk.json")
        self.run_check(index, 1, "--language", "hk")

    def test_placeholder_and_missing_startup(self):
        index = records()
        index["GameConfig/LangExData/es_la/es_la.json"][0] = 0
        del index["GameConfig/LangExData/cn/patchGame_cn.json"]
        output = self.run_check(index, 1)
        self.assertRegex(output, r"es_la\s+yes\s+yes\s+no")
        self.assertRegex(output, r"cn\s+yes\s+no\s+yes")

    def test_verify_ranges(self):
        index = records()
        blob = b"synthetic"
        digest = hashlib.md5(blob, usedforsecurity=False).hexdigest()
        for name in index:
            if "/en/" in name or "/ja/" in name:
                index[name] = [len(blob), int("/ja/" in name), digest.upper(), 0, 0, 2]
        packs = {"Patch.mpk": b".." + blob + b"tail", "Patch1.mpk": b".." + blob}
        self.assertEqual(self.run_check(index, 0, "--verified-codes", packs=packs), "en,ja\n")
        for invalid in (b".." + blob[:-1], b".." + blob[:-1] + b"!"):
            packs["Patch1.mpk"] = invalid
            self.assertEqual(self.run_check(index, 0, "--verified-codes", packs=packs), "en\n")
        packs["Patch1.mpk"] = b".." + blob
        del index["GameConfig/LangExData/ja/patchGame_ja.json"]
        self.assertEqual(self.run_check(index, 0, "--verified-codes", packs=packs), "en\n")

    def test_no_matching_pack(self):
        self.assertEqual(self.run_check(records(), 1, "--verified-codes"), "")

    def test_invalid_range_stops_verification(self):
        for field, value in [(1, True), (1, -1), (2, "bad"), (5, -1), (5, 2**63)]:
            index = records()
            index["GameConfig/LangExData/en/en.json"][field] = value
            self.assertEqual(self.run_check(index, 2, "--verified-codes"), "")

    def test_reject_ambiguous_or_malformed_data(self):
        for data in ('{"x":1,"x":2}', "[", "[]", {"GameConfig/LangExData/en/en.json": []}):
            self.run_check(data, 2)

    def test_cli_subprocess(self):
        index = records()
        blob = b"synthetic"
        digest = hashlib.md5(blob, usedforsecurity=False).hexdigest()
        for name in index:
            if "/en/" in name:
                index[name] = [len(blob), 0, digest, 0, 0, 0]
        output = self.run_check(index, 0, "--verified-codes",
                                packs={"Patch.mpk": blob}, use_subprocess=True)
        self.assertEqual(output, "en\n")

    def test_utf8_cjk_paths_and_invalid_encodings(self):
        blob = b"synthetic-cjk-\xe6\x97\xa5\xe6\x9c\xac\xe8\xaa\x9e"
        digest = hashlib.md5(blob, usedforsecurity=False).hexdigest()
        index = {
            f"GameConfig/LangExData/{code}/{stem}{code}.json": [len(blob), 0, digest, 0, 0, 0]
            for code in ("en", "ja", "cn", "hk", "es_la")
            for stem in ("", "patch_", "patchGame_")
        }
        with tempfile.TemporaryDirectory(prefix="lk_日本語_中文_") as directory:
            root = Path(directory)
            (root / "loadJson.txt").write_bytes(json.dumps(index, ensure_ascii=False).encode("utf-8-sig"))
            (root / "Patch.mpk").write_bytes(blob)
            run = subprocess.run([sys.executable, "-I", TOOL, directory, "--verified-codes"],
                                 capture_output=True, text=True, timeout=15)
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertEqual(run.stdout, "en,ja,cn,hk,es_la\n")
            self.assertNotIn(directory, run.stdout + run.stderr)
        dup_raw = json.dumps(records())[:-1] + r', "GameConfig/LangExData/ja/\u006aa.json": [1,0,"' + ("0" * 32) + r'",0,0,0]}'
        self.run_check(dup_raw, 2)
        fw_index = records()
        fw_index["GameConfig/LangExData/ja/ja.json"][2] = "\uff10" * 32
        self.run_check(fw_index, 2, "--verified-codes")
        with tempfile.TemporaryDirectory() as directory:
            (Path(directory) / "loadJson.txt").write_bytes('{"日本語":1}'.encode("cp932"))
            run = subprocess.run([sys.executable, "-I", TOOL, directory],
                                 capture_output=True, text=True, timeout=15)
            self.assertEqual(run.returncode, 2)
            self.assertNotIn("Traceback", run.stderr)


if __name__ == "__main__":
    unittest.main()
