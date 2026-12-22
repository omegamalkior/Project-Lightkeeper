"""Compare the optional profile writer to the Haven adapter using only toy data.

Pass the server folder of a separate checkout with the progress package.
No existing profile is used.
"""
import argparse
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace as Obj
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "server"))
import haven_state


class HandoffTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.folder = Path(tmp)
        self.store = Profile(self.folder)
        self.store.register("trial")
        self.definition = Obj(key="demo", steps=("begin", "end"), conversations=((), ()),
                              reward=20, target=30,
                              points=(Obj(xyz=(1, 2, 3), radius=1), Obj(xyz=(5, 6, 7), radius=1)))
        self.old = dict(step=2, position=[5, 6, 7], unlocked=20, equipped=True)
        self.awards = 0

    def credit(self, draft):
        self.awards += 1
        draft.system("rewards")["earned"] = True
        return True

    def transfer(self, previous_claim):
        record = haven_state.checkpoint(self.definition, self.old)
        save_checkpoint(self.store, "trial", self.definition, record, self.credit,
                        imported_claim=previous_claim)
        # Importing the same checkpoint after a process reopens the profile
        # must not repeat the callback or mutate the old save.
        reopened = Profile(self.folder)
        save_checkpoint(reopened, "trial", self.definition, record, self.credit,
                        imported_claim=previous_claim)
        self.assertNotIn("target", self.old)

    def test_paid_legacy_record_does_not_issue_another_reward(self):
        self.transfer(True)
        self.assertEqual(self.awards, 0)

    def test_unpaid_legacy_record_earns_once(self):
        self.transfer(False)
        self.assertEqual(self.awards, 1)

    def test_bad_imports_rejected_by_both_checks(self):
        for change in ({"step": 1}, {"target": 99}, {"position": [0, 0, 0]},
                       {"unlocked": 20.0}, {"equipped": 1}, {"line": 1}):
            with self.subTest(change=change):
                record = {**self.old, **change}
                with self.assertRaises(ValueError):
                    haven_state.checkpoint(self.definition, record)
                with self.assertRaises(ValueError):
                    save_checkpoint(self.store, "trial", self.definition, record, self.credit,
                                    imported_claim=False)
        self.assertEqual(self.awards, 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("server", type=Path)
    directory = parser.parse_args().server.resolve()
    if not (directory / "progress/checkpoint.py").is_file():
        parser.error("Expected the server directory of the progress checkout")
    sys.path.insert(0, str(directory))
    from progress import Profile
    from progress.checkpoint import save_checkpoint
    unittest.main(argv=[sys.argv[0]], verbosity=2)
