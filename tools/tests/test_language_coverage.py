"""Synthetic CLI checks. Run with python -I tools/tests/test_language_coverage.py."""

import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest


TOOL = Path(__file__).resolve().parents[1] / "check_language_coverage.py"


def records():
    return {
        f"GameConfig/LangExData/{code}/{stem}{code}.json": [1, 0, "0" * 32, 0, 0, 0]
        for code in ("en", "ja", "cn", "hk", "es_la")
        for stem in ("", "patch_", "patchGame_")
    }


class LanguageIndexTest(unittest.TestCase):
    def run_check(self, payload, expected, *args):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "loadJson.txt"
            raw = payload if isinstance(payload, str) else json.dumps(payload)
            path.write_bytes(raw.encode("utf-8-sig"))
            run = subprocess.run([sys.executable, "-I", TOOL, directory, *args],
                                 capture_output=True, text=True, timeout=10)
            self.assertEqual(run.returncode, expected, run.stderr)
            self.assertEqual(path.read_bytes(), raw.encode("utf-8-sig"))
            self.assertEqual(list(path.parent.iterdir()), [path])
            self.assertNotIn(directory, run.stdout + run.stderr)
            return run.stdout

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

    def test_reject_ambiguous_or_malformed_data(self):
        for data in ('{"x":1,"x":2}', "[", "[]", {"GameConfig/LangExData/en/en.json": []}):
            self.run_check(data, 2)


if __name__ == "__main__":
    unittest.main()
