import contextlib
import io
import subprocess
import unittest
from unittest.mock import patch

import verify


class TestListTests(unittest.TestCase):
    """A made-up workflow and made-up files, then the real ones."""
    workflow = """
          $tests = @('one_test','two_test')
          python -I -B loader/tests/three.py build/drloader.exe
          python -E -s -B -m unittest tools.test_four
          python -I -B -m unittest discover -s tools -p test_five.py
          cmake --build build --target six_test
    """
    files = ["loader/tests/gpu_test.cpp", "loader/tests/one_test.c", "loader/tests/six_test.c", "loader/tests/three.py",
             "loader/tests/two_test.c", "tools/sub/test_five.py", "tools/test_four.py"]
    not_run = {"loader/tests/gpu_test.cpp": "needs a card"}

    def check(self, files=None, workflow=None, not_run=None):
        with contextlib.redirect_stdout(io.StringIO()):
            verify.check_tests(self.files if files is None else files, workflow or self.workflow,
                               self.not_run if not_run is None else not_run)

    def test_every_way_to_name_a_test(self):
        self.check()

    def test_new_file_must_be_wired_or_have_a_reason(self):
        for new in ("loader/tests/seven_test.c", "loader/tests/seven_test.cpp", "tools/test_seven.py"):
            with self.subTest(new=new):
                with self.assertRaises(ValueError):
                    self.check(sorted(self.files + [new]))
                self.check(sorted(self.files + [new]), not_run={**self.not_run, new: "a reason"})

    def test_part_of_another_name_does_not_count(self):
        # one_test is in the workflow, e_test and test_fo are only parts of names there.
        for new in ("loader/tests/e_test.c", "tools/test_fo.py"):
            with self.subTest(new=new), self.assertRaises(ValueError):
                self.check(sorted(self.files + [new]))

    def test_reason_for_a_file_that_is_gone_or_run(self):
        for path in ("loader/tests/removed_test.c", "loader/tests/one_test.c"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.check(not_run={**self.not_run, path: "a reason"})

    def test_workflow_names_a_test_that_is_gone(self):
        for path in ("loader/tests/two_test.c", "loader/tests/three.py"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                self.check([name for name in self.files if name != path])
        for workflow in (self.workflow.replace("'two_test'", "'one_test'"), self.workflow.replace("$tests", "$other")):
            with self.subTest(workflow=workflow), self.assertRaises(ValueError):
                self.check(workflow=workflow)

    def test_this_repository(self):
        files = verify.test_files(verify.ROOT)
        self.assertIn("loader/tests/libc_test.c", files)
        self.assertNotIn("tools/ci/test_verify.py", files)
        self.check(files, verify.WORKFLOW.read_text(encoding="utf-8"), verify.NOT_RUN)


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
