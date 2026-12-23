"""Exercise the local menu without a game, network, user profile or permanent save."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


class FishingInventoryTests(unittest.TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.save = self.folder / "test.json"
        self.offer = self.folder / "offer.txt"
        self.request = self.folder / "request.txt"
        self.enterContext(patch.dict(os.environ, DRGATE_DB=str(self.save)))
        os.environ.pop("LIGHTKEEPER_FISHING_RATES", None)
        self.enterContext(patch.object(sys, "path", [str(Path(__file__).resolve().parents[1]), *sys.path]))
        self.enterContext(patch.dict(sys.modules))
        for name in ("gate", "abilities", "characters", "combat", "enemies", "prologue", "quests", "rewards"):
            sys.modules.pop(name, None)
        import gate
        from fishing_menu import FishingMenu
        from fishing import FishingShop
        self.Menu = FishingMenu
        self.reload = lambda: gate.GateDb(self.save)
        self.db = self.reload()
        self.shop = FishingShop()
        for key in ("1", "2"):
            self.db.add_avatar({"roleid": key, "name": "Example"})
        self.policy = self.folder / "rates.json"
        self.policy.write_text(json.dumps({"week": 3, "weekly_cap": 24,
                                           "payouts": {"5800998": 7, "5800999": 5}}))

    def seed(self, items, **other):
        self.db.data["equipment_v1"] = {"1": {"items": items, **other}}
        self.db.save()

    def items(self):
        return self.reload().data["equipment_v1"]["1"]["items"]

    def select(self, label):
        ticket, *rows = self.offer.read_text(encoding="utf-8").splitlines()
        choices = [row.split("\t")[0] for row in rows if label in row]
        self.assertEqual(len(choices), 1, label)
        self.assertNotEqual(choices[0], "0", label)
        return (ticket + " " + choices[0] + "\n").encode()

    def submit(self, menu, request):
        self.request.write_bytes(request)
        result = menu.poll()
        self.assertFalse(self.request.exists())
        return result

    def test_pending_basket_and_purchase_reload(self):
        self.seed({"5800998": 2, "5800999": 2, "other": 15},
                  primary={"101": "a"}, weapons={"a": 301})
        menu = self.Menu(self.db, 1, self.folder)
        self.assertEqual(menu.owned_items(), {5800998: 2, 5800999: 2})
        menu.propose_sale({5800998: 2, 5800999: 2})
        request = self.select("Confirm inventory")
        self.assertNotIn("2500017", self.items())
        self.assertEqual(self.submit(menu, request), ("sale", 4))
        self.assertIsNone(self.submit(menu, request))
        self.assertEqual(self.items(), {"2500017": 24, "other": 15})
        menu.propose_purchase(110, 11020, 2)
        buy = self.select("Confirm 10")
        self.assertEqual(self.submit(menu, buy), ("purchase", 2))
        self.assertEqual(self.items(), {"2500017": 4, "5810001": 10, "other": 15})
        restored = self.Menu(self.reload(), "1", self.folder)
        self.assertIsNone(self.submit(restored, buy))
        self.assertEqual(restored.owned_items(), {2500017: 4, 5810001: 10})
        self.assertIn("(0 left)", self.offer.read_text())
        self.assertEqual(self.Menu(self.reload(), "2", self.folder).owned_items(), {})
        equipment = self.reload().data["equipment_v1"]["1"]
        self.assertEqual(equipment["primary"], {"101": "a"})
        self.assertEqual(equipment["weapons"], {"a": 301})

    def test_first_catch_is_a_valid_unequipped_inventory(self):
        menu = self.Menu(self.db, 1, self.folder)
        self.assertEqual(menu.owned_items(), {})
        self.assertNotIn("equipment_v1", self.reload().data)
        for receipt in ("one", "two"):
            self.assertTrue(self.shop.record_catch(self.db, "1", receipt, 3, "5800999"))
        stored = self.reload().data["equipment_v1"]
        self.assertEqual(stored["1"]["weapons"], {})
        self.assertEqual(stored["1"]["primary"], {})
        self.assertNotIn("2", stored)
        menu.propose_sale({5800999: 2})
        self.assertEqual(self.submit(menu, self.select("Confirm inventory")), ("sale", 2))
        self.assertEqual(self.submit(menu, self.select("Buy 5")), ("purchase", 1))
        reopened = self.reload().data["equipment_v1"]["1"]
        self.assertEqual(reopened["items"], {"5810001": 5})
        self.assertEqual(reopened["weapons"], {})
        self.assertEqual(reopened["primary"], {})

    def test_fishing_does_not_replace_invalid_equipment(self):
        # A validating store refuses a malformed save before fishing can run.
        # Persist a valid loadout, then corrupt just the active view for each case.
        valid = {"items": {"2500017": 10}, "weapons": {"a": 301}, "primary": {"101": "a"}}
        self.seed(**valid)
        before = self.save.read_bytes()
        for key in ("weapons", "primary"):
            with self.subTest(key=key):
                db = self.reload()
                db.data["equipment_v1"]["1"][key] = []
                with self.assertRaisesRegex(ValueError, "^Invalid equipment map$"):
                    self.shop.buy_makeshift(db, "1", "buy", 3)
                self.assertEqual(db.data["equipment_v1"]["1"], {**valid, key: []})
                self.assertEqual(self.save.read_bytes(), before)
                self.assertEqual(self.reload().data["equipment_v1"]["1"], valid)
        # A rejected purchase must not consume the receipt.
        self.assertTrue(self.shop.buy_makeshift(self.reload(), "1", "buy", 3))
        self.assertEqual(self.items(), {"5810001": 5})

    def test_partial_loadout_cannot_be_replaced_by_a_purchase(self):
        self.seed({"2500017": 10}, weapons={"a": 301}, primary={"101": "a"})
        before = self.save.read_bytes()
        for missing in ("weapons", "primary"):
            with self.subTest(missing=missing):
                db = self.reload()
                del db.data["equipment_v1"]["1"][missing]
                live = json.dumps(db.data, sort_keys=True)
                with self.assertRaisesRegex(ValueError, "^Invalid equipment map$"):
                    self.shop.buy_makeshift(db, "1", "buy", 3)
                self.assertEqual(json.dumps(db.data, sort_keys=True), live)
                self.assertEqual(self.save.read_bytes(), before)
        self.assertTrue(self.shop.buy_makeshift(self.reload(), "1", "buy", 3))
        self.assertEqual(self.reload().data["equipment_v1"]["1"]["primary"], {"101": "a"})

    def test_rejected_replacement_invalidates_the_previous_confirmation(self):
        self.seed({"2500017": 10, "5800999": 2})
        before = self.save.read_bytes()
        menu = self.Menu(self.db, 1, self.folder)
        menu.propose_sale({5800999: 1})
        sale = self.select("Confirm inventory")
        with self.assertRaisesRegex(ValueError, "Insufficient fish"):
            menu.propose_sale({5800999: 3})
        self.assertIsNone(self.submit(menu, sale))
        self.assertEqual(self.save.read_bytes(), before)

        menu.propose_purchase(110, 11020, 1)
        purchase = self.select("Confirm 5")
        with self.assertRaisesRegex(ValueError, "Unsupported shop"):
            menu.propose_purchase(110, 0, 1)
        self.assertIsNone(self.submit(menu, purchase))
        self.assertEqual(self.save.read_bytes(), before)
        menu.propose_purchase(110, 11020, 1)
        self.assertEqual(self.submit(menu, self.select("Confirm 5")), ("purchase", 1))
        self.assertEqual(self.items(), {"5800999": 2, "5810001": 5})

    def test_reward_stacks_share_one_commit_with_limits_and_gear(self):
        from fishing_inventory import RewardStacks

        self.db.data["avatars"]["1"]["items"] = {"5800999": 1, "900": 7}
        self.db.data["avatars"]["2"]["items"] = {"2500017": 90}
        self.seed({"other": 3}, weapons={"a": 301}, primary={"101": "a"})
        db = RewardStacks(self.db)
        menu = self.Menu(db, 1, self.folder)
        self.assertEqual(menu.owned_items(), {5800999: 1})
        self.assertTrue(self.shop.record_catch(db, 1, "caught", 3, "5800999"))
        menu.propose_sale({5800999: 2})
        self.assertEqual(self.submit(menu, self.select("Confirm inventory")), ("sale", 2))
        self.assertEqual(menu.owned_items(), {2500017: 10})
        saved = self.save.read_bytes()
        with patch.object(os, "replace", side_effect=OSError("test")):
            with self.assertRaises(OSError):
                self.shop.buy_makeshift(db, 1, "buy", 3)
        self.assertEqual(self.save.read_bytes(), saved)
        self.assertEqual(menu.owned_items(), {2500017: 10})
        self.assertTrue(self.shop.buy_makeshift(RewardStacks(self.reload()), 1, "buy", 3))
        reopened = RewardStacks(self.reload())
        self.assertFalse(self.shop.buy_makeshift(reopened, 1, "buy", 3))
        self.assertEqual(reopened.data["avatars"]["1"]["items"], {"5810001": 5, "900": 7})
        self.assertEqual(reopened.data["avatars"]["2"]["items"], {"2500017": 90})
        owner = reopened.data["equipment_v1"]["1"]
        self.assertEqual(owner["items"], {"other": 3})
        self.assertEqual(owner["primary"], {"101": "a"})
        self.assertEqual(owner["fishing"]["earned"], 10)
        self.assertEqual(owner["fishing"]["bundles"], 1)

    def test_no_implicit_reward_import_or_split_inventory(self):
        from fishing_inventory import RewardStacks

        with self.assertRaisesRegex(TypeError, "transactional store"):
            RewardStacks(object())
        self.db.data["avatars"]["1"]["items"] = {"2500017": 10}
        self.db.save()
        saved = self.save.read_bytes()
        with self.assertRaisesRegex(ValueError, "Conflicting inventories"):
            self.shop.record_catch(self.db, 1, "caught", 3, "5800999")
        self.assertEqual(self.save.read_bytes(), saved)
        self.seed({"5800999": 1})
        saved = self.save.read_bytes()
        for db in (self.db, RewardStacks(self.db)):
            with self.assertRaisesRegex(ValueError, "Conflicting inventories"):
                self.Menu(db, 1, self.folder)
            with self.assertRaisesRegex(ValueError, "Conflicting inventories"):
                self.shop.buy_makeshift(db, 1, "buy", 3)
            self.assertEqual(self.save.read_bytes(), saved)

    def test_reward_key_alias_cannot_create_another_balance(self):
        from fishing_inventory import RewardStacks

        self.db.data["avatars"]["1"]["items"] = {"02500017": 10}
        self.db.save()
        saved = self.save.read_bytes()
        for db in (self.db, RewardStacks(self.db)):
            with self.assertRaisesRegex(ValueError, "Invalid reward item ID"):
                self.shop.record_catch(db, 1, "caught", 3, "5800999")
            self.assertEqual(self.save.read_bytes(), saved)

    def test_older_fishing_only_record_changes_only_after_a_commit(self):
        self.seed({"5800999": 2})
        before = self.save.read_bytes()
        menu = self.Menu(self.db, "1", self.folder)
        self.assertEqual(menu.owned_items(), {5800999: 2})
        with self.assertRaises(ValueError):
            self.shop.buy_makeshift(self.db, 1, "buy", 3)
        self.assertEqual(self.save.read_bytes(), before)
        menu.propose_sale({5800999: 2})
        self.submit(menu, self.select("Confirm inventory"))
        saved = self.reload().data["equipment_v1"]["1"]
        self.assertEqual(saved["items"], {"2500017": 10})
        self.assertEqual(saved["weapons"], {})
        self.assertEqual(saved["primary"], {})

    def test_wrong_offer_quantity_price_or_inventory(self):
        self.seed({"5800998": 1, "2500017": 10})
        menu = self.Menu(self.db, "1", self.folder)
        saved = self.save.read_bytes()
        for arg in ({}, {"5800998": 1}, {5800998: True}, {5800998: 0}, {5800998: -1},
                    {5800998: 1, 5800999: 1}, {5800998: 2}, {2500017: 1}, [5800998, 1]):
            with self.assertRaises(ValueError):
                menu.propose_sale(arg)
        for args in ((110, 11020, 2), (110, 11008, 1), (110, 11009, 1), (999, 11020, 1),
                     (110, 11020, True), (110, 11020, -1), (110.0, 11020, 1)):
            with self.assertRaises(ValueError):
                menu.propose_purchase(*args)
        self.assertNotIn("Confirm", self.offer.read_text())
        self.assertEqual(self.save.read_bytes(), saved)

    def test_failed_purchase_then_retry(self):
        self.seed({"2500017": 10})
        menu = self.Menu(self.db, 1, self.folder)
        saved = self.save.read_bytes()
        replace = os.replace

        def fail(source, target):
            if Path(target).resolve() == self.save.resolve():
                raise OSError("test")
            return replace(source, target)

        with patch.object(os, "replace", fail):
            self.assertIsNone(self.submit(menu, self.select("Buy 5")))
        self.assertEqual(self.save.read_bytes(), saved)
        self.assertEqual(menu.owned_items(), {2500017: 10})
        self.assertEqual(self.submit(menu, self.select("Buy 5")), ("purchase", 1))
        self.assertEqual(self.items(), {"5810001": 5})

    def test_same_name_missing_label_and_external_rates(self):
        self.seed({"5800998": 1, "5800999": 1, "5800997": 1})
        path = self.folder / "external.json"
        path.write_text(json.dumps({"payouts": {"5800998": 7, "5800999": 5, "5800997": 8}}))
        os.environ["LIGHTKEEPER_FISHING_RATES"] = str(path)
        catalog = self.folder / "names.json"
        labels = {f"TID_CA.ItemData.{item}.useTypeDescription": "Sell"
                  for item in ("5800997", "5800998", "5800999")}
        for item in ("5800998", "5800999"):
            labels[f"TID_CA.ClanFishData.{item}.name"] = "Shared label"
        catalog.write_text(json.dumps(labels))
        menu = self.Menu(self.db, 1, self.folder, catalog)
        self.assertEqual(self.offer.read_text().count("Shared label"), 2)
        self.assertNotIn("local limit", self.offer.read_text())
        self.submit(menu, self.select("#5800999"))
        self.submit(menu, self.select("#5800997"))
        self.assertEqual(self.items(), {"5800998": 1, "2500017": 13})

    def test_stale_selection_and_bad_request(self):
        self.shop.record_catch(self.db, "1", "first", 3, "5800998")
        menu = self.Menu(self.db, 1, self.folder)
        request = self.select("#5800998")
        self.shop.record_catch(self.db, "1", "second", 3, "5800999")
        self.assertIsNone(self.submit(menu, request))
        self.assertIsNone(self.submit(menu, (menu.ticket + " -1\n").encode()))
        self.assertEqual(self.items(), {"5800998": 1, "5800999": 1})

    def test_save_succeeded_but_offer_could_not_refresh(self):
        self.seed({"2500017": 20})
        menu = self.Menu(self.db, "1", self.folder)
        self.request.write_bytes(self.select("Buy 5"))
        with patch.object(menu, "publish", side_effect=OSError("interrupted")), self.assertRaises(OSError):
            menu.poll()
        self.assertEqual(self.items(), {"2500017": 10, "5810001": 5})
        restarted = self.Menu(self.reload(), "1", self.folder)
        self.assertIsNone(restarted.poll())
        self.assertEqual(self.items(), {"2500017": 10, "5810001": 5})

    def test_order_independent_replay_and_limit(self):
        self.seed({"5800998": 2, "5800999": 2})
        shop = self.Menu(self.db, "1", self.folder).shop
        self.assertTrue(shop.sell_stacks(self.db, 1, "mix", 3, {"5800998": 1, "5800999": 1}))
        self.assertFalse(shop.sell_stacks(self.reload(), 1, "mix", 4, {"5800999": 1, "5800998": 1}))
        self.assertEqual(self.items(), {"2500017": 12, "5800998": 1, "5800999": 1})
        with self.assertRaises(ValueError):
            shop.sell_stacks(self.reload(), 1, "mix", 4, {"5800998": 1})
        self.assertEqual(self.reload().data["equipment_v1"]["1"]["fishing"]["week"], 3)

    def test_token_holding_limit_is_not_the_earnings_limit(self):
        self.seed({"2500017": 999994, "5800999": 2})
        menu = self.Menu(self.db, 1, self.folder)
        self.submit(menu, self.select("#5800999"))
        self.assertEqual(self.items(), {"2500017": 999999, "5800999": 1})
        with self.assertRaisesRegex(ValueError, "inventory full"):
            menu.propose_sale({5800999: 1})
        self.submit(menu, self.select("Buy 5"))
        menu.propose_sale({5800999: 1})
        self.submit(menu, self.select("Confirm inventory"))
        self.assertEqual(self.items(), {"2500017": 999994, "5810001": 5})

    def test_malformed_legacy_stacks_are_not_imported(self):
        self.db.data["avatars"]["1"]["fishing"] = {
            "fish": {"5810002": 20}, "tokens": 10, "makeshift": 0,
            "week": 0, "bundles": 0, "earned": 10, "receipts": {}}
        self.db.save()
        saved = self.save.read_bytes()
        with self.assertRaisesRegex(ValueError, "legacy fish"):
            self.shop.buy_makeshift(self.db, 1, "buy", 3)
        self.assertEqual(self.save.read_bytes(), saved)

    def test_conflicting_balances_fail_closed(self):
        self.db.data["avatars"]["1"]["fishing"] = {
            "fish": {}, "tokens": 7, "makeshift": 0, "week": 2, "bundles": 0,
            "earned": 7, "receipts": {}}
        self.seed({"2500017": 8})
        with self.assertRaises(ValueError):
            self.Menu(self.db, 1, self.folder)
        self.assertEqual(self.items(), {"2500017": 8})

    def test_no_rates_or_invalid_policy(self):
        self.seed({"5800999": 2})
        self.policy.unlink()
        menu = self.Menu(self.db, 1, self.folder)
        self.assertIn("Sales unavailable", self.offer.read_text())
        self.assertFalse(menu.choices)
        self.policy.write_text('{"payouts":{"5800998":true}}')
        with self.assertRaises(ValueError):
            self.Menu(self.db, 1, self.folder)

    def test_cap_reached_and_period_change(self):
        self.seed({"5800998": 3, "5800999": 1})
        menu = self.Menu(self.db, "1", self.folder)
        menu.propose_sale({5800998: 3})
        self.submit(menu, self.select("Confirm inventory"))
        self.submit(menu, self.select("Buy 5"))
        self.assertIn("Over weekly limit", self.offer.read_text())
        with self.assertRaises(ValueError):
            menu.propose_sale({5800999: 1})
        policy = json.loads(self.policy.read_text())
        policy["week"] += 1
        self.policy.write_text(json.dumps(policy))
        menu = self.Menu(self.reload(), "1", self.folder)
        self.submit(menu, self.select("#5800999"))
        self.assertEqual(self.items(), {"2500017": 16, "5810001": 5})

    def test_failed_offer_replace_cleans_up_pending_file(self):
        menu = self.Menu(self.db, "1", self.folder)
        before = self.offer.read_bytes()
        with patch.object(os, "replace", side_effect=OSError("disk full")), self.assertRaises(OSError):
            menu.publish("retry")
        self.assertFalse((self.folder / "offer.next").exists())
        self.assertEqual(self.offer.read_bytes(), before)

    def test_non_dict_catalog_rejected_as_value_error(self):
        bad = self.folder / "bad_catalog.json"
        bad.write_text("[]", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "Invalid fishing catalog"):
            self.Menu(self.db, "1", self.folder, bad)
