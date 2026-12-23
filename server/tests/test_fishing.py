"""Run through the real GateDb with disposable data only."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


class FishingTests(unittest.TestCase):
    def setUp(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        path = root / "test.json"
        self.enterContext(patch.dict(os.environ, DRGATE_DB=str(path)))
        self.enterContext(patch.object(sys, "path", [str(Path(__file__).resolve().parents[1]), *sys.path]))
        self.enterContext(patch.dict(sys.modules))
        for name in ("gate", "abilities", "characters", "combat", "enemies", "prologue", "quests", "rewards"):
            sys.modules.pop(name, None)
        import gate
        from fishing import FishingShop
        self.open = lambda: gate.GateDb(path)
        self.db = self.open()
        self.db.add_avatar({"roleid": "a", "fishing": {
            "fish": {"5800999": 9}, "tokens": 0, "makeshift": 0,
            "week": 1, "earned": 0, "bundles": 0, "receipts": {},
        }})
        self.db.add_avatar({"roleid": "b"})
        self.default = FishingShop()
        self.shop = FishingShop({"5800999": 7}, 35)  # synthetic test policy only

    def balances(self, db):
        import fishing_inventory as inventory
        bag = inventory.snapshot(db, "a", 2)
        return tuple(inventory.quantity(bag, item) for item in
                     ("5800999", inventory.ANGLER_TOKEN, inventory.MAKESHIFT_BAIT))

    def test_new_angler(self):
        for receipt in ("first", "second"):
            self.assertTrue(self.shop.record_catch(self.db, "b", receipt, 1, "5800999"))
            self.assertFalse(self.shop.record_catch(self.db, "b", receipt, 1, "5800999"))
        self.shop.sell(self.open(), "b", "sale", 1, "5800999", 2)
        self.default.buy_makeshift(self.open(), "b", "bait", 1)
        bag = self.open().data["equipment_v1"]["b"]
        self.assertEqual(bag["items"], {"2500017": 4, "5810001": 5})
        self.assertEqual(self.balances(self.open()), (9, 0, 0))

    def test_restart_and_duplicate(self):
        self.assertTrue(self.shop.sell(self.db, "a", "s", 1, "5800999", 2))
        self.assertEqual(self.balances(self.open()), (7, 14, 0))
        self.assertTrue(self.default.buy_makeshift(self.db, "a", "p", 1))
        db = self.open()
        self.assertFalse(self.shop.sell(db, "a", "s", 1, "5800999", 2))
        self.assertFalse(self.default.buy_makeshift(db, "a", "p", 2))
        with self.assertRaises(ValueError):
            self.shop.sell(db, "a", "p", 2, "5800999")
        self.assertEqual(self.balances(self.open()), (7, 4, 5))

    def test_rejections(self):
        for shop, fish, n in [(self.default, "5800999", 1), (self.shop, "unknown", 1),
                              (self.shop, "5800999", 10), (self.shop, "5800999", True),
                              (self.shop, "5800999", 0), (self.shop, "5800999", -1)]:
            with self.assertRaises(ValueError):
                shop.sell(self.db, "a", "s", 1, fish, n)
        for role in ("a", "b"):
            with self.assertRaises(ValueError):
                self.default.buy_makeshift(self.db, role, "p", 1)
        self.assertNotIn("fishing", self.db.data["avatars"]["b"])
        self.assertNotIn("equipment_v1", self.db.data)
        self.assertEqual(self.balances(self.open()), (9, 0, 0))

    def test_invalid_costs_preserve_balance_and_receipt(self):
        # The vendor sets the price. Exercise bad numeric costs with enough
        # tokens that insufficient funds cannot mask the validation failure.
        self.shop.sell(self.db, "a", "sale", 1, "5800999", 2)
        path = Path(self.db.path)
        before = path.read_bytes()
        for cost in (0, -1, 1.5, True, "10", None):
            with self.subTest(cost=cost), patch("fishing.TOKEN_PRICE", cost):
                with self.assertRaisesRegex(ValueError, "Invalid inventory quantity"):
                    self.default.buy_makeshift(self.db, "a", "buy", 1)
                self.assertEqual(self.balances(self.db), (7, 14, 0))
                self.assertEqual(path.read_bytes(), before)
        self.assertTrue(self.default.buy_makeshift(self.open(), "a", "buy", 1))
        self.assertEqual(self.balances(self.open()), (7, 4, 5))

    def test_limits(self):
        self.shop.sell(self.db, "a", "s", 1, "5800999", 5)
        self.assertTrue(self.default.buy_makeshift(self.db, "a", "one", 1))
        path = Path(self.db.path)
        before = path.read_bytes()
        replace = os.replace

        def interrupt(source, target):
            if Path(target).resolve() == path.resolve():
                raise OSError("interrupted final bundle")
            return replace(source, target)

        with patch.object(os, "replace", interrupt), self.assertRaisesRegex(OSError, "final bundle"):
            self.default.buy_makeshift(self.db, "a", "two", 1)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.balances(self.open()), (4, 25, 5))
        self.assertTrue(self.default.buy_makeshift(self.open(), "a", "two", 1))
        db = self.open()
        capped = path.read_bytes()
        self.assertFalse(self.default.buy_makeshift(db, "a", "two", 1))
        self.assertFalse(self.shop.sell(db, "a", "s", 1, "5800999", 5))
        with self.assertRaisesRegex(ValueError, "purchase limit"):
            self.default.buy_makeshift(db, "a", "three", 1)
        with self.assertRaisesRegex(ValueError, "token limit"):
            self.shop.sell(db, "a", "more", 1, "5800999")
        self.assertEqual(path.read_bytes(), capped)
        self.assertEqual(self.balances(self.open()), (4, 15, 10))
        self.default.buy_makeshift(db, "a", "three", 2)
        self.shop.sell(db, "a", "more", 2, "5800999")
        with self.assertRaisesRegex(ValueError, "period"):
            self.default.buy_makeshift(db, "a", "old", 1)
        self.assertEqual(self.balances(self.open()), (3, 12, 15))

    def test_failed_writes_and_retry(self):
        for action in (lambda: self.shop.sell(self.db, "a", "s", 1, "5800999", 2),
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
        self.shop.sell(self.db, "a", "s", 1, "5800999", 3)
        stale = self.open()
        self.default.buy_makeshift(self.db, "a", "p", 1)
        with self.assertRaises(RuntimeError):
            self.default.buy_makeshift(stale, "a", "q", 1)
        self.assertEqual(self.balances(self.open()), (6, 11, 5))

    def test_unknown_role_and_truncated_records_raise_value_error(self):
        import fishing_inventory as inventory
        with self.assertRaisesRegex(ValueError, "Unknown role"):
            self.shop.record_catch(self.db, "missing", "c1", 1, "5800999")
        self.db.data["equipment_v1"] = {"b": {"items": {}, "weapons": {}, "primary": {}, "fishing": {"receipts": {}}}}
        with self.assertRaisesRegex(ValueError, "Invalid fishing counters"):
            inventory.snapshot(self.db, "b", 1)
        self.db.add_avatar({"roleid": "c", "fishing": {"fish": {}}})
        with self.assertRaisesRegex(ValueError, "Invalid legacy inventory"):
            inventory.snapshot(self.db, "c", 1)

    def test_pr58_shop_ledger_preservation_and_makeshift_conflict_guard(self):
        import fishing_inventory as inventory
        self.db.add_avatar({
            "roleid": "shoprole",
            "items": {"2500017": 30},
            "bought": {"10001": [1, 2972]},
            "wardrobe": {"99001": 1766500000},
        })
        wrapped = inventory.RewardStacks(self.db)
        # Unrelated vendor purchases and wardrobe records survive fishing trades intact.
        self.assertTrue(self.default.buy_makeshift(wrapped, "shoprole", "b1", 1, 1))
        reopened = self.open()
        av = reopened.data["avatars"]["shoprole"]
        self.assertEqual(av["bought"], {"10001": [1, 2972]})
        self.assertEqual(av["wardrobe"], {"99001": 1766500000})
        self.assertEqual(av["items"], {"2500017": 20, "5810001": 5})
        # If native shops.py already tracks Makeshift Bait (offer 11020), refuse split-ledger spend.
        av["bought"]["11020"] = [2, 2972]
        reopened.save()
        before = Path(self.db.path).read_bytes()
        with self.assertRaisesRegex(ValueError, "Conflicting shop purchase ledger"):
            self.default.buy_makeshift(inventory.RewardStacks(self.open()), "shoprole", "b2", 1, 1)
        self.assertEqual(Path(self.db.path).read_bytes(), before)
        # Exact replay of an earlier committed receipt remains idempotent.
        self.assertFalse(self.default.buy_makeshift(inventory.RewardStacks(self.open()), "shoprole", "b1", 1, 1))
