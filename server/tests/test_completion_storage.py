"""Offline storage contract. Run with python -I server/tests/test_completion_storage.py."""

import ast
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest


def storage_class():
    # Importing gate would open the default database. Isolate only its store.
    source = Path(__file__).resolve().parents[1] / "gate.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    store, = (node for node in tree.body
              if isinstance(node, ast.ClassDef) and node.name == "GateDb")
    namespace = dict(json=json, os=os, time=time, LOGIN_STEP_DONE=30)
    exec(compile(ast.Module(body=[store], type_ignores=[]), str(source), "exec"), namespace)
    return namespace["GateDb"]


class CompletionStorageTest(unittest.TestCase):
    def test_repeated_snapshot_across_processes(self):
        sample = {
            "achievement": {"count": 2, "unlocked": True},
            "collection": {"discovered": ["a", "b"], "held": ["b"]},
            "triumph": {"earned": True, "claimed": True},
        }
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "synthetic.json")
            db = storage_class()(path)
            db.add_avatar({"roleid": "2"})
            for _ in range(2):
                db.add_avatar({"roleid": "1", "example": sample})

            def read_back():
                result = subprocess.run(
                    [sys.executable, "-I", str(Path(__file__).resolve()), "--read", path],
                    check=True, capture_output=True, text=True, timeout=30)
                return json.loads(result.stdout)

            restored = read_back()
            self.assertEqual(restored["1"]["example"], sample)
            self.assertNotIn("example", restored["2"])

            # A caller preserving existing fields should not lose the snapshot.
            updated = restored["1"]
            updated["name"] = "updated"
            storage_class()(path).add_avatar(updated)
            after = read_back()
            self.assertEqual(after["1"]["name"], "updated")
            self.assertEqual(after["1"]["example"], sample)
            self.assertNotIn("example", after["2"])


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--read":
        print(json.dumps(storage_class()(sys.argv[2]).avatars()))
    else:
        unittest.main()
