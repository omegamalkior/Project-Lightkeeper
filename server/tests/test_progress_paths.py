"""Check recovery ownership using only disposable progress files."""
from pathlib import Path
import sys
import tempfile
import unittest


sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from progress import InvalidSave, Profile, store
from progress.game import CharacterStore, GameProfile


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


if __name__ == "__main__":
    unittest.main()
