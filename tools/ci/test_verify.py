import contextlib
import io
import subprocess
import unittest
from unittest.mock import patch

import verify


class RevisionTests(unittest.TestCase):
    """Only fixture refs are used here."""
    ref = "refs/heads/main"
    head = "1" * 40
    other = "2" * 40

    def check(self, listing, checkout=None, ref=None):
        with patch.object(verify, "git", side_effect=["", checkout or self.head, listing]):
            with contextlib.redirect_stdout(io.StringIO()):
                verify.check_revision(ref or self.ref, self.head)

    def test_current_branch_and_pr(self):
        for ref in (self.ref, "refs/pull/42/merge"):
            self.check(f"{self.head}\t{ref}", ref=ref)

    def test_annotated_tag(self):
        self.check(f"{self.other}\trefs/tags/v1\n{self.head}\trefs/tags/v1^{{}}",
                   ref="refs/tags/v1")

    def test_stale_checkout(self):
        with self.assertRaises(ValueError):
            self.check(f"{self.head}\t{self.ref}", checkout=self.other)

    def test_missing_or_moved_ref_and_wrong_branch(self):
        for listing in ("", f"{self.other}\t{self.ref}", f"{self.head}\trefs/heads/peer",
                        f"{self.head}\t{self.ref}\n{self.head}\t{self.ref}"):
            with self.subTest(listing=listing), self.assertRaises(ValueError):
                self.check(listing)

    def test_lookup_failure_is_not_success(self):
        with self.assertRaises(subprocess.CalledProcessError):
            self.check(subprocess.CalledProcessError(2, "git"))

    def test_no_short_or_missing_sha(self):
        for sha in ("", self.head[:8]):
            with self.assertRaises(ValueError):
                verify.check_revision(self.ref, sha)


class ArchiveGateTests(unittest.TestCase):
    def run_fixture(self, replacements=None, omit=None):
        methods = {name: (lambda self: None) for name in verify.ARCHIVE_CASES}
        if omit:
            del methods[omit]
        methods.update(replacements or {})
        fixture = type("ArchiveTests", (unittest.TestCase,),
                       {"__module__": "test_archive_metadata", **methods})
        suite = unittest.TestLoader().loadTestsFromTestCase(fixture)
        with patch.object(unittest.TestLoader, "discover", return_value=suite):
            with contextlib.redirect_stderr(io.StringIO()):
                verify.run_archive()

    def test_complete_or_extended_suite(self):
        self.run_fixture()
        self.run_fixture({"test_extra": lambda self: None})

    def test_missing_test_cannot_hide_behind_an_equal_count(self):
        with self.assertRaises(ValueError):
            self.run_fixture({"test_other": lambda self: None}, omit=min(verify.ARCHIVE_CASES))

    def test_fail_skip_and_expected_failure_are_not_success(self):
        for method in (lambda self: self.fail("broken"),
                       lambda self: self.skipTest("not run"),
                       unittest.expectedFailure(lambda self: self.fail("known issue"))):
            with self.subTest(method=method), self.assertRaises(ValueError):
                self.run_fixture({min(verify.ARCHIVE_CASES): method})
