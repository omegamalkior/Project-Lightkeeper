"""Run through the real GateDb with disposable data only."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


class FishingTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = root / "test.json"
        self.enterContext(patch.dict(os.environ, DRGATE_DB=str(path)))
        self.enterContext(patch.object(sys, "path", [str(Path(__file__).resolve().parents[1]), *sys.path]))
        self.enterContext(patch.dict(sys.modules))
        sys.modules.pop("gate", None)
        import gate
        from fishing import FishingShop
        self.open = lambda: gate.GateDb(path)
        self.db = self.open()
        self.db.add_avatar({"roleid": "a", "fishing": {
            "fish": {"fixture": 9}, "tokens": 0, "makeshift": 0,
            "week": 1, "earned": 0, "bundles": 0, "receipts": {},
        }})
        self.db.add_avatar({"roleid": "b"})
        self.default = FishingShop()
        self.shop = FishingShop({"fixture": 7}, 35)  # synthetic test policy only

    def balances(self, db):
        bag = db.data["avatars"]["a"]["fishing"]
        return bag["fish"]["fixture"], bag["tokens"], bag["makeshift"]

    def test_new_angler(self):
        for receipt in ("first", "second"):
            self.assertTrue(self.shop.record_catch(self.db, "b", receipt, 1, "fixture"))
            self.assertFalse(self.shop.record_catch(self.db, "b", receipt, 1, "fixture"))
        self.shop.sell(self.open(), "b", "sale", 1, "fixture", 2)
        self.default.buy_makeshift(self.open(), "b", "bait", 1)
        bag = self.open().data["avatars"]["b"]["fishing"]
        self.assertEqual((bag["fish"]["fixture"], bag["tokens"], bag["makeshift"]), (0, 4, 5))
        self.assertEqual(self.balances(self.open()), (9, 0, 0))

    def test_restart_and_duplicate(self):
        self.assertTrue(self.shop.sell(self.db, "a", "s", 1, "fixture", 2))
        self.assertEqual(self.balances(self.open()), (7, 14, 0))
        self.assertTrue(self.default.buy_makeshift(self.db, "a", "p", 1))
        db = self.open()
        self.assertFalse(self.shop.sell(db, "a", "s", 1, "fixture", 2))
        self.assertFalse(self.default.buy_makeshift(db, "a", "p", 2))
        with self.assertRaises(ValueError):
            self.shop.sell(db, "a", "p", 2, "fixture")
        self.assertEqual(self.balances(self.open()), (7, 4, 5))

    def test_rejections(self):
        for shop, fish, n in [(self.default, "fixture", 1), (self.shop, "unknown", 1),
                              (self.shop, "fixture", 10), (self.shop, "fixture", True),
                              (self.shop, "fixture", 0), (self.shop, "fixture", -1)]:
            with self.assertRaises(ValueError):
                shop.sell(self.db, "a", "s", 1, fish, n)
        for role in ("a", "b"):
            with self.assertRaises(ValueError):
                self.default.buy_makeshift(self.db, role, "p", 1)
        self.assertNotIn("fishing", self.db.data["avatars"]["b"])
        self.assertEqual(self.balances(self.open()), (9, 0, 0))

    def test_limits(self):
        self.shop.sell(self.db, "a", "s", 1, "fixture", 5)
        for receipt in ("one", "two"):
            self.default.buy_makeshift(self.db, "a", receipt, 1)
        db = self.open()
        with self.assertRaisesRegex(ValueError, "purchase limit"):
            self.default.buy_makeshift(db, "a", "three", 1)
        with self.assertRaisesRegex(ValueError, "token limit"):
            self.shop.sell(db, "a", "more", 1, "fixture")
        self.default.buy_makeshift(db, "a", "three", 2)
        self.shop.sell(db, "a", "more", 2, "fixture")
        with self.assertRaisesRegex(ValueError, "period"):
            self.default.buy_makeshift(db, "a", "old", 1)
        self.assertEqual(self.balances(self.open()), (3, 12, 15))

    def test_failed_writes_and_retry(self):
        for action in (lambda: self.shop.sell(self.db, "a", "s", 1, "fixture", 2),
                       lambda: self.default.buy_makeshift(self.db, "a", "p", 1)):
            before = self.open().data
            with patch.object(os, "replace", side_effect=OSError("disk")), self.assertRaises(OSError):
                action()
            self.assertEqual(self.db.data, before)
            self.assertEqual(self.open().data, before)
            self.assertTrue(action())
            self.assertFalse(action())
        self.assertEqual(self.balances(self.open()), (7, 4, 5))

    def test_stale_buyer(self):
        self.shop.sell(self.db, "a", "s", 1, "fixture", 3)
        stale = self.open()
        self.default.buy_makeshift(self.db, "a", "p", 1)
        with self.assertRaises(RuntimeError):
            self.default.buy_makeshift(stale, "a", "q", 1)
        self.assertEqual(self.balances(self.open()), (6, 11, 5))
