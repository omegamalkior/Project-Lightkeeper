"""Offline regression for the versioned Vulkan list request."""
import hashlib
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch


class ShaderListTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.enterContext(patch.dict(os.environ, DRGATE_DB=str(self.root / "empty.json")))
        self.enterContext(patch.object(sys, "path", [str(Path(__file__).resolve().parents[1]), *sys.path]))
        self.enterContext(patch.dict(sys.modules))
        import drserver
        self.enterContext(patch.object(drserver, "DUMP_PATCH_DIR", str(self.root)))
        self.enterContext(patch.object(drserver, "CONTENT_DIR", str(self.root / "override")))
        self.server = drserver
        self.host = "g108na.gph.easebar.com"
        self.name = "shadercachelist_vlk.txt"
        self.path = "/Global/202501010000/" + self.name
        self.content = b'{"file_list":{}}'
        self.cached = self.root / self.name
        self.cached.write_bytes(self.content)
        self.meta = self.root / "patchmd5_android64_emulator.txt"
        expected = hashlib.md5(self.content, usedforsecurity=False).hexdigest()
        manifest = {"@metadata@": {"@shadercachelistmd5@": {self.name: expected}}}
        self.meta.write_text("202501010000\nother fields\n" + json.dumps(manifest), encoding="ascii")

    def test_match_and_override(self):
        response = self.server.route(self.host, "GET", self.path + "?retry=1", {}, b"")
        self.assertEqual(response, (200, "application/octet-stream", self.content))
        override = self.root / "override" / self.host / self.path.lstrip("/")
        override.parent.mkdir(parents=True)
        override.write_bytes(b"override")
        self.assertEqual(self.server.cdn_file(self.host, self.path), str(override))

    def test_no_cross_build_or_incompatible_fallback(self):
        find = self.server.cdn_file
        self.assertIsNone(find("other.invalid", self.path))
        self.assertIsNone(find(self.host, self.path.replace("2025", "2026")))
        self.assertIsNone(find(self.host, self.path.replace("vlk", "es3")))
        self.cached.write_bytes(b"wrong")
        self.assertIsNone(find(self.host, self.path))
        self.cached.unlink()
        self.assertIsNone(find(self.host, self.path))
        self.cached.write_bytes(self.content)
        for body in ("", "202501010000\n{", "202501010000\n{}", "202501010000\nnot json"):
            self.meta.write_text(body, encoding="ascii")
            self.assertIsNone(find(self.host, self.path))
        self.meta.unlink()
        self.assertIsNone(find(self.host, self.path))
