"""Run with python -I -B server/tests/test_installed_patch.py. Uses synthetic files only."""
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from installed_patch import restore_shader_driver


class InstalledPatchTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name)
        self.source, self.dump, self.runtime = base / "original", base / "dump", base / "runtime"
        self.upper = self.runtime / "external" / "files" / "LocalData" / "Patch"
        self.marker = self.upper / "shaderDriver"
        for folder in (self.source, self.dump):
            folder.mkdir()
            for name in ("pkgversion", "patchlistMd5", "patchmd5_android64_emulator.txt"):
                (folder / name).write_bytes(b"same-build")
        (self.source / "shaderDriver").write_bytes(b"gpu")

    def restore(self):
        return restore_shader_driver(self.source, self.dump, self.runtime)

    def test_only_missing_record_restored_once(self):
        self.assertTrue(self.restore())
        self.assertEqual(self.marker.read_bytes(), b"gpu")
        self.assertFalse(self.restore())
        self.assertEqual(list(self.upper.iterdir()), [self.marker])
        self.assertFalse((self.dump / "shaderDriver").exists())
        self.assertEqual((self.source / "shaderDriver").read_bytes(), b"gpu")

    def test_complete_dump_needs_no_overlay(self):
        (self.dump / "shaderDriver").write_bytes(b"gpu")
        self.assertFalse(self.restore())
        self.assertFalse(self.runtime.exists())

    def test_different_package_or_list(self):
        for name in ("pkgversion", "patchlistMd5", "patchmd5_android64_emulator.txt"):
            with self.subTest(name=name):
                record = self.dump / name
                record.write_bytes(b"different")
                with self.assertRaisesRegex(ValueError, name):
                    self.restore()
                self.assertFalse(self.marker.exists())
                record.write_bytes(b"same-build")

    def test_foreign_runtime_preserved(self):
        self.upper.mkdir(parents=True)
        self.marker.write_bytes(b"other")
        with self.assertRaisesRegex(ValueError, "preserved"):
            self.restore()
        self.assertEqual(self.marker.read_bytes(), b"other")

    def test_package_change_in_progress(self):
        self.upper.mkdir(parents=True)
        (self.upper / "NewPackageTag").touch()
        with self.assertRaisesRegex(ValueError, "fresh runtime"):
            self.restore()
        self.assertFalse(self.marker.exists())

    def test_missing_or_invalid_record(self):
        record = self.source / "shaderDriver"
        record.unlink()
        with self.assertRaises(FileNotFoundError):
            self.restore()
        for content in (b"", b"\x00", b"A" * 65):
            record.write_bytes(content)
            with self.assertRaises(ValueError):
                self.restore()
        self.assertFalse(self.runtime.exists())

    def test_no_writes_to_source_or_dump(self):
        for runtime in (self.source, self.dump):
            with self.assertRaisesRegex(ValueError, "separate runtime"):
                restore_shader_driver(self.source, self.dump, runtime)
            self.assertFalse((runtime / "external").exists())


if __name__ == "__main__":
    unittest.main()
