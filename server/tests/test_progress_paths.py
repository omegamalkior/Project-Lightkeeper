"""Check recovery ownership using only disposable progress files."""
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from progress import InvalidSave, Profile, store
from progress.game import CharacterStore, GameProfile, _credit


class RecoveryPaths(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def test_same_role_in_two_files_recovers_its_own_generation_in_both_orders(self):
        for names in (("slot.json", "slot.sav"), (store.FILENAME, Path(store.FILENAME).stem)):
            for order in ((0, 1), (1, 0)):
                with self.subTest(names=names, order=order):
                    folder = Path(self.enterContext(tempfile.TemporaryDirectory(dir=self.root)))
                    paths = [folder / name for name in names]
                    writers = [CharacterStore(path) for path in paths]
                    for i, writer in enumerate(writers):
                        writer.add_avatar({"roleid": "11", "owner": i})
                    generations = [path.read_bytes() for path in paths]
                    for i in order:
                        writers[i].avatars()["11"]["guides"] = [i + 1]
                        writers[i].save()
                    for i, path in enumerate(paths):
                        exported = folder / f"recovery-{i}.json"
                        GameProfile.recover_to(path, exported)
                        self.assertEqual(exported.read_bytes(), generations[i])
                        self.assertEqual(CharacterStore(exported).avatars()["11"]["owner"], i)
                        self.assertEqual(CharacterStore(path).avatars()["11"]["guides"], [i + 1])

    def test_directory_profile_retains_its_existing_history_path(self):
        profile = Profile(self.root)
        profile.register("first")
        original = profile.path.read_bytes()
        profile.register("second")
        self.assertEqual(profile.path.with_suffix(".previous").read_bytes(), original)
        self.assertEqual(Profile.recover_to(self.root, self.root / "export").roles(), ("first",))

    def test_ambiguous_history_is_neither_claimed_nor_overwritten(self):
        # Older file writers used the same previous name for both inputs.
        paths = [self.root / store.FILENAME, self.root / Path(store.FILENAME).stem]
        for i, path in enumerate(paths):
            CharacterStore(path).add_avatar({"roleid": "11", "owner": i})
        ambiguous = paths[0].with_suffix(".previous")
        original = paths[1].read_bytes()
        ambiguous.write_bytes(original)
        for i, path in enumerate(paths):
            with self.subTest(path=path.name):
                out = self.root / f"export-{i}.json"
                with self.assertRaises(InvalidSave):
                    GameProfile.recover_to(path, out)
                self.assertFalse(out.exists())
                writer = CharacterStore(path)
                writer.avatars()["11"]["guides"] = [i + 1]
                writer.save()
                self.assertEqual(ambiguous.read_bytes(), original)

    def test_missing_primary_never_restarts_over_old_or_new_history(self):
        names = (store.FILENAME, Path(store.FILENAME).stem)
        for name in names:
            for legacy in (False, True):
                with self.subTest(name=name, legacy=legacy):
                    folder = Path(self.enterContext(tempfile.TemporaryDirectory(dir=self.root)))
                    path = folder / name
                    if legacy:
                        path.with_suffix(".previous").write_bytes(b"unresolved")
                    else:
                        writer = CharacterStore(path)
                        writer.add_avatar({"roleid": "11"})
                        writer.award_team_xp("11", "fixture", 1)
                        path.unlink()
                    with self.assertRaises(InvalidSave):
                        CharacterStore(path)
                    self.assertFalse(path.exists())

    def test_select_primary_does_not_mutate_legacy_avatar_or_break_refresh(self):
        class PopulatingStore(CharacterStore):
            def avatars(self):
                for avatar in self.data["avatars"].values():
                    avatar.setdefault("pub_info", {"teamLevel": 1, "lastOnline": 1})
                    avatar.setdefault("login_step", 30)
                return self.data["avatars"]

        path = self.root / "legacy-equip.json"
        path.write_text(json.dumps({"avatars": {"11": {"roleid": "11", "name": "Wolf"}}}), encoding="utf-8")
        db = PopulatingStore(path)
        with self.assertRaises(InvalidSave):
            db.equip_primary("11", 308, "missing")
        self.assertNotIn("pub_info", db.data["avatars"]["11"])
        CharacterStore(path).award_team_xp("11", "peer", 15)
        self.assertTrue(db.profile.refresh())
        self.assertTrue(db.grant_and_equip_primary("11", 308, "copy1", 1001))
        saved = json.loads(path.read_bytes())["avatars"]["11"]
        self.assertNotIn("login_step", saved)
        self.assertEqual(db.primary_weapon("11", 308), ("copy1", 1001))

    def test_parse_rejects_overflow_and_nonfinite_numbers(self):
        for payload in (b'{"a": 1e400}', b'{"a": -1e400}', b'{"a": NaN}',
                        b'{"a": Infinity}', b'{"a": -Infinity}'):
            with self.subTest(payload=payload), self.assertRaises(InvalidSave):
                store.parse(payload)

    def test_same_json_preserves_exact_json_type_semantics(self):
        self.assertTrue(store.same_json({"a": 1, "b": [True, -0.0, None]},
                                        {"b": [True, -0.0, None], "a": 1}))
        for left, right in ((True, 1), (False, 0), (1, 1.0), (-0.0, 0.0),
                            ({"a": True}, {"a": 1}), ([0], [False]), ([1], [1.0])):
            with self.subTest(left=left, right=right):
                self.assertFalse(store.same_json(left, right))

    def test_cross_domain_equipment_fishing_completion_and_sidecar_isolation(self):
        import completion_profile
        import fishing
        import fishing_inventory
        import fishing_menu

        with patch.dict(os.environ, {"DRGATE_TEAM_XP_PER_LEVEL": "100"}):
            os.environ.pop("DRGATE_TEAM_XP_CURVE", None)
            primary = self.root / store.FILENAME
            noext = self.root / Path(store.FILENAME).stem
            for file_path, label in ((primary, "main"), (noext, "noext")):
                writer = CharacterStore(file_path)
                writer.add_avatar({"roleid": "11", "name": f"Wolf-{label}", "showedSeasonID": 0})
            db = CharacterStore(primary)
            peer = CharacterStore(primary)
            other = CharacterStore(noext)

            shop = fishing.FishingShop(payouts={"5800001": 15}, weekly_cap=100)
            self.assertTrue(shop.record_catch(db, "11", "catch-1", 1, "5800001"))
            self.assertFalse(shop.record_catch(db, "11", "catch-1", 1, "5800001"))
            self.assertTrue(db.grant_and_equip_primary("11", 308, "w1", 30001))
            self.assertTrue(shop.sell(db, "11", "sell-1", 1, "5800001", 1))

            menu = fishing_menu.FishingMenu(db, "11", self.root / "fish-ui")
            sc = completion_profile.SharedCompletion(
                db.profile, "11", {"achievements": {"cleared": False, "kills": 0}}
            )
            self.assertTrue(sc.apply({"achievements": {"kills": 4}}, receipt="k4"))
            self.assertFalse(sc.apply({"achievements": {"kills": 2}}, receipt="k2"))
            self.assertIsNot(menu.version, db.data)
            self.assertTrue(sc.claim_reward(
                ("achievements", "cleared"),
                receipt="ach-1",
                amount=25,
                credit=lambda draft, val: _credit(draft, "ach:ach-1", val),
            ))
            self.assertFalse(sc.claim_reward(
                ("achievements", "cleared"),
                receipt="ach-1",
                amount=25,
                credit=lambda draft, val: _credit(draft, "ach:ach-1", val),
            ))

            # Stale season bump from peer must preserve fishing, equip, completion, and XP.
            peer.avatars()["11"]["showedSeasonID"] = 6
            self.assertTrue(peer.save())
            other.avatars()["11"]["guides"] = [7]
            self.assertTrue(other.save())

            reopened = CharacterStore(primary)
            self.assertEqual(reopened.primary_weapon("11", 308), ("w1", 30001))
            self.assertEqual(fishing_inventory.snapshot(reopened, "11", 1)["items"]["2500017"], 15)
            self.assertEqual(reopened.profile.read("11").system("achievements"),
                             {"cleared": True, "kills": 4})
            self.assertEqual(reopened.avatars()["11"]["teamExp"], 25)
            self.assertEqual(reopened.avatars()["11"]["showedSeasonID"], 6)

            exp_main, exp_noext = self.root / "exp-main.json", self.root / "exp-noext.json"
            GameProfile.recover_to(primary, exp_main)
            GameProfile.recover_to(noext, exp_noext)
            self.assertEqual(CharacterStore(exp_main).avatars()["11"]["name"], "Wolf-main")
            self.assertEqual(CharacterStore(exp_noext).avatars()["11"]["name"], "Wolf-noext")

    def test_bought_and_wardrobe_round_trip_and_reject_corrupted_shapes(self):
        path = self.root / "shop-wardrobe.json"
        db = CharacterStore(path)
        db.add_avatar({
            "roleid": "11",
            "bought": {"10001": [2, 20445], "11020": [1, 0]},
            "wardrobe": {"99001": 1766500000, "999999": 2500000000},
        })
        reopened = CharacterStore(path)
        av = reopened.avatars()["11"]
        self.assertEqual(av["bought"], {"10001": [2, 20445], "11020": [1, 0]})
        self.assertEqual(av["wardrobe"], {"99001": 1766500000, "999999": 2500000000})

        before = path.read_bytes()
        bad_bought = (
            [], None, {"bad": [1, 0]}, {"0": [1, 0]}, {"01001": [1, 0]},
            {"10001": 1}, {"10001": [1]}, {"10001": [1, 2, 3]},
            {"10001": [True, 0]}, {"10001": [1, False]},
            {"10001": [-1, 0]}, {"10001": [1, -1]},
        )
        for bad in bad_bought:
            with self.subTest(bought=bad):
                reopened.avatars()["11"]["bought"] = bad
                with self.assertRaises(InvalidSave):
                    reopened.save()
                self.assertEqual(path.read_bytes(), before)
                self.assertEqual(reopened.avatars()["11"]["bought"],
                                 {"10001": [2, 20445], "11020": [1, 0]})
                corrupt = self.root / "corrupt-bought.json"
                corrupt.write_text(json.dumps({"avatars": {"11": {"roleid": "11", "bought": bad}}}),
                                   encoding="utf-8")
                with self.assertRaises(InvalidSave):
                    CharacterStore(corrupt)

        bad_wardrobe = (
            [], None, {"bad": 1}, {"0": 1}, {"099001": 1},
            {"99001": True}, {"99001": -1}, {"99001": "1766500000"}, {"99001": [1]},
        )
        for bad in bad_wardrobe:
            with self.subTest(wardrobe=bad):
                reopened.avatars()["11"]["wardrobe"] = bad
                with self.assertRaises(InvalidSave):
                    reopened.save()
                self.assertEqual(path.read_bytes(), before)
                self.assertEqual(reopened.avatars()["11"]["wardrobe"],
                                 {"99001": 1766500000, "999999": 2500000000})
                corrupt = self.root / "corrupt-wardrobe.json"
                corrupt.write_text(json.dumps({"avatars": {"11": {"roleid": "11", "wardrobe": bad}}}),
                                   encoding="utf-8")
                with self.assertRaises(InvalidSave):
                    CharacterStore(corrupt)


if __name__ == "__main__":
    unittest.main()
