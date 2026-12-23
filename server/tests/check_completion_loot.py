"""Exercise eligible claim and reward commits with two trusted peer checkouts."""

from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from completion_profile import SharedCompletion


FIELDS = {"triumph": {"group": {"claimed": False}}}
FLAG = ("triumph", "group", "claimed")
CLAIMED = {"triumph": {"group": {"claimed": True}}}


def credit(draft, amount):
    counter = draft.system("synthetic")
    counter["value"] = counter.get("value", 0) + amount
    return True


class JointClaim(unittest.TestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.path = Path(folder) / "fixture.json"
        db = CharacterStore(self.path)
        db.add_avatar({"roleid": "11"})
        db.add_avatar({"roleid": "22"})

    def claim(self, key="first", pay=credit):
        profile = CharacterStore(self.path).profile
        return SharedCompletion(profile, "11", FIELDS).claim_reward(
            FLAG, receipt=key, amount=7, credit=pay, rewards=ProfileRewards)

    def test_one_commit_and_duplicate_ids(self):
        revision = CharacterStore(self.path).profile.revision
        self.assertTrue(self.claim())
        before = self.path.read_bytes()
        self.assertFalse(self.claim())
        self.assertFalse(self.claim("another"))
        self.assertEqual(before, self.path.read_bytes())
        profile = CharacterStore(self.path).profile
        self.assertEqual(profile.revision, revision + 1)
        self.assertEqual(SharedCompletion(profile, "11", FIELDS).read(), CLAIMED)
        self.assertEqual(ProfileRewards(profile, credit).paid("11", "first"), 7)
        self.assertEqual(profile.read("11").system("synthetic"), {"value": 7})
        self.assertTrue(profile.read("11").claimed("completion", "first"))
        self.assertFalse(profile.read("22").claimed("completion", "first"))
        self.assertEqual(profile.read("22").system("synthetic"), {})

    def test_refusal_exception_and_failed_replacement(self):
        def refuse(draft, amount):
            credit(draft, amount)
            return False

        def fail(draft, amount):
            credit(draft, amount)
            raise ValueError("synthetic refusal")

        before = self.path.read_bytes()
        self.assertFalse(self.claim(pay=refuse))
        self.assertEqual(self.path.read_bytes(), before)
        with self.assertRaises(ValueError):
            self.claim(pay=fail)
        self.assertEqual(self.path.read_bytes(), before)
        with patch("progress.store._replace", side_effect=OSError("synthetic")):
            with self.assertRaises(OSError):
                self.claim()
        self.assertEqual(self.path.read_bytes(), before)
        self.assertTrue(self.claim())
        self.assertFalse(self.claim())

    def test_preexisting_claim_is_not_paid_again(self):
        profile = CharacterStore(self.path).profile
        record = SharedCompletion(profile, "11", FIELDS)
        self.assertTrue(record.apply(CLAIMED, receipt="first"))
        before = self.path.read_bytes()
        self.assertFalse(self.claim())
        self.assertEqual(before, self.path.read_bytes())

    def test_malformed_flag_and_empty_id_do_not_pay(self):
        def malformed(draft):
            draft.system("triumph")["group"] = {"claimed": 1}
            return True

        profile = CharacterStore(self.path).profile
        profile.transact("11", malformed)
        before = self.path.read_bytes()
        for key in ("", "first"):
            with self.assertRaises(ValueError):
                self.claim(key)
        self.assertEqual(before, self.path.read_bytes())

    def test_preexisting_credit_is_not_automatically_reconciled(self):
        profile = CharacterStore(self.path).profile
        self.assertTrue(ProfileRewards(profile, credit).award("11", "first", 7))
        before = self.path.read_bytes()
        self.assertFalse(self.claim())
        self.assertEqual(before, self.path.read_bytes())

    def test_collision_with_unrelated_completion_receipt(self):
        profile = CharacterStore(self.path).profile
        record = SharedCompletion(profile, "11", {"collection": {"seen": False}})
        self.assertTrue(record.apply({"collection": {"seen": True}}, receipt="first"))
        before = self.path.read_bytes()
        self.assertFalse(self.claim())
        self.assertEqual(before, self.path.read_bytes())


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("Pass Saves and Loot server source directories")
    saves, loot = (Path(arg).resolve() for arg in sys.argv[1:])
    if not (saves / "progress" / "game.py").is_file() or not (loot / "loot.py").is_file():
        raise SystemExit("Expected progress/game.py in Saves and loot.py in Loot")
    sys.path.insert(0, str(saves))
    from progress.game import CharacterStore

    sys.path.insert(0, str(loot))
    from loot import ProfileRewards

    unittest.main(argv=[sys.argv[0], "-v"])
