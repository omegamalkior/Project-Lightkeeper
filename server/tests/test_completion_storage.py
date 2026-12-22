"""Offline storage contract. Run with python -I server/tests/test_completion_storage.py."""

import ast
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from completion_update import advance, update_completion


def storage_class():
    # Importing gate would open the default database. Isolate only its store.
    source = Path(__file__).resolve().parents[1] / "gate.py"
    tree = ast.parse(source.read_text(encoding="utf-8"))
    store, = (node for node in tree.body
              if isinstance(node, ast.ClassDef) and node.name == "GateDb")
    namespace = dict(json=json, os=os, time=time, LOGIN_STEP_DONE=30)
    if any(isinstance(n, ast.FunctionDef) and n.name == "transact" for n in store.body):
        import team_xp
        namespace.update(copy=copy, team_xp=team_xp)
    exec(compile(ast.Module(body=[store], type_ignores=[]), str(source), "exec"), namespace)
    return namespace["GateDb"]


class CompletionStorageTest(unittest.TestCase):
    def test_partial_update(self):
        original = {"count": 3, "flags": {"earned": True, "claimed": False},
                    "history": ["a", "b"]}
        result = advance(original, {"count": 1, "flags": {"earned": False, "claimed": True}})
        self.assertEqual(result, {"count": 3, "flags": {"earned": True, "claimed": True},
                                  "history": ["a", "b"]})
        self.assertFalse(original["flags"]["claimed"])
        for invalid in ({"count": True}, {"count": -1}, {"flags": {"earned": 1}},
                        {"flags": None}, {"history": []}, {"unknown": True}):
            with self.assertRaises((TypeError, ValueError, KeyError)):
                advance(original, invalid)

    def test_partial_write_across_processes(self):
        sample = {
            "achievement": {"count": 2, "unlocked": True},
            "collection": {"discovered": ["a", "b"], "held": ["b"]},
            "triumph": {"earned": True, "claimed": False},
        }
        with tempfile.TemporaryDirectory() as directory:
            path = str(Path(directory) / "synthetic.json")
            store = storage_class()
            db = store(path)
            db.add_avatar({"roleid": "2"})
            db.add_avatar({"roleid": "1", "name": "initial", "example": sample})

            def read_back():
                result = subprocess.run(
                    [sys.executable, "-I", str(Path(__file__).resolve()), "--read", path],
                    check=True, capture_output=True, text=True, timeout=30)
                return json.loads(result.stdout)

            partial = {"roleid": "1", "name": "replacement"}
            change = {"triumph": {"claimed": True}}
            if not hasattr(db, "transact"):
                with self.assertRaisesRegex(RuntimeError, "transactional"):
                    update_completion(db, "1", "example", change)
                self.assertEqual(read_back()["1"]["example"], sample)
                # Reproduce the legacy replacement hazard only in this fixture.
                db.add_avatar(partial)
                if "example" not in read_back()["1"]:
                    self.skipTest("Legacy replacement lost progress. Transaction tests require transact")
                return

            with self.assertRaises(ValueError):
                db.add_avatar(partial)
            self.assertEqual(read_back()["1"]["example"], sample)
            stale = store(path)
            self.assertTrue(update_completion(db, "1", "example", change))
            self.assertFalse(update_completion(store(path), "1", "example", change))
            with self.assertRaises(RuntimeError):
                update_completion(stale, "1", "example", {"achievement": {"count": 4}})
            restored = read_back()
            expected = copy.deepcopy(sample)
            expected["triumph"]["claimed"] = True
            self.assertEqual(restored["1"]["example"], expected)
            self.assertEqual(restored["1"]["name"], "initial")
            self.assertNotIn("example", restored["2"])



if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--read":
        print(json.dumps(storage_class()(sys.argv[2]).avatars()))
    else:
        unittest.main()
