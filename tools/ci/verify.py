"""Fail closed if the checkout moved or the archive suite did not run in full."""

import os
from pathlib import Path
import re
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[2]
ARCHIVE_CASES = {
    "test_precise_span_in_both_byte_orders",
    "test_clean_record_boundary_can_still_have_a_clipped_record",
    "test_matching_headers_do_not_mean_matching_bodies",
    "test_prefix_in_each_direction",
    "test_same_counts_and_duration_can_hide_a_different_record_header",
    "test_extra_records_do_not_override_different_file_header",
    "test_invalid_input_reports_no_partial_result",
    "test_unreadable_path_stays_private",
    "test_detects_changed_input",
    "test_reads_only_headers_with_buffering_disabled",
}


def git(*args):
    return subprocess.check_output(
        ["git", *args], cwd=ROOT, text=True, timeout=60,
        env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
    ).strip()


def check_revision(ref, sha):
    """Compare the event to both the actual checkout and the exact remote ref."""
    if not re.fullmatch(r"[0-9a-f]{40}", sha) or not ref.startswith("refs/"):
        raise ValueError("Missing or invalid CI revision")
    git("check-ref-format", ref)
    if git("rev-parse", "--verify", "HEAD") != sha:
        raise ValueError("Checkout does not match the triggering commit")
    # A manual dispatch may point at an annotated tag. Use its peeled commit.
    lines = git("ls-remote", "--exit-code", "origin", ref, ref + "^{}").splitlines()
    tips = {}
    for line in lines:
        oid, name = line.split("\t")
        if name not in (ref, ref + "^{}") or name in tips:
            raise ValueError("Ambiguous remote ref")
        tips[name] = oid
    if ref not in tips or tips.get(ref + "^{}", tips[ref]) != sha:
        raise ValueError("The remote ref moved. This run cannot certify its tip.")
    print(f"Verified current revision {sha}")


def cases(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from cases(test)
        else:
            yield test


def run_archive():
    suite = unittest.TestLoader().discover(
        str(ROOT / "tools" / "tests"), pattern="test_archive_metadata.py"
    )
    names = [test.id() for test in cases(suite)]
    required = {"test_archive_metadata.ArchiveTests." + name for name in ARCHIVE_CASES}
    missing = required.difference(names)
    if missing or len(set(names)) != len(names):
        raise ValueError(f"Missing or duplicate archive tests. Missing: {sorted(missing)}")
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if (not result.wasSuccessful() or result.testsRun != len(names)
            or result.skipped or result.expectedFailures):
        raise ValueError("Not every archive test passed")


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["revision"]:
            check_revision(os.environ.get("GITHUB_REF", ""), os.environ.get("GITHUB_SHA", ""))
        elif sys.argv[1:] == ["archive"]:
            run_archive()
        else:
            raise ValueError("Expected revision or archive")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"CI check failed: {exc}", file=sys.stderr)
        sys.exit(1)
