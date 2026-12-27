"""Fail closed if the checkout moved, the archive suite did not run in full, or a test file is not run."""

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

WORKFLOW = ROOT / ".github" / "workflows" / "windows.yml"
# Test files that the workflow does not run, each with the reason. Every other one has to be named in the workflow.
GPU = "needs a Vulkan driver, a screen and vulkan-1.lib of the Vulkan SDK"
TABLES = "needs the tables of an installed game (runtime/tables, made by tools/gamedata.py)"
NOT_RUN = {
    "loader/tests/video_silence.c": "no test of its own: the movie part of audio_startup.py --video",
    "loader/tests/frame_dump_test.cpp": GPU,
    "loader/tests/framegen_test.cpp": GPU,
    "loader/tests/fsr1_image_test.c": GPU,
    "loader/tests/fsr3_test.cpp": GPU,
    "loader/tests/pace_test.cpp": GPU,
    "tools/test_chat.py": TABLES,
    "tools/test_commissions.py": TABLES,
    "tools/test_feats.py": TABLES,
    "tools/test_friends.py": TABLES,
    "tools/test_mail.py": TABLES,
    "tools/test_others.py": TABLES,
    "tools/test_perks.py": TABLES,
    "tools/test_rankings.py": TABLES,
    "tools/test_traits.py": TABLES,
    "tools/test_triumphs.py": TABLES,
    "tools/test_wardrobe.py": TABLES,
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


def test_files(root):
    """The test files of the loader and the tools. Those of tools/ci are found by the workflow itself (discover)."""
    tests = root / "loader" / "tests"
    files = [path for pattern in ("*.c", "*.cpp", "*.py") for path in tests.glob(pattern)]
    files += [path for path in (root / "tools").rglob("test_*.py") if path.parent != root / "tools" / "ci"]
    return sorted(path.relative_to(root).as_posix() for path in files)


def check_tests(files, workflow, not_run):
    """Each test file is named in the workflow or has a reason in not_run, and neither list names what is gone."""
    def named(path):
        stem = path.rsplit("/", 1)[-1].rsplit(".", 1)[0]
        return path in workflow or re.search(rf"(?<!\w){re.escape(stem)}(?!\w)", workflow) is not None

    unwired = [path for path in files if path not in not_run and not named(path)]
    if unwired:
        raise ValueError(f"Test files that the workflow does not run: {unwired}")
    stale = sorted(set(not_run).difference(files))
    if stale:
        raise ValueError(f"Listed as not run, but there is no such file: {stale}")
    both = [path for path in files if path in not_run and named(path)]
    if both:
        raise ValueError(f"Listed as not run, but named in the workflow: {both}")
    # The native tests are compiled by name: loader/tests/NAME.c.
    native = re.findall(r"(?m)^\s*\$tests = @\(([^)\n]*)\)$", workflow)
    if len(native) != 1:
        raise ValueError("The workflow has no single list of native tests")
    names = re.findall(r"'([^']*)'", native[0])
    gone = [name for name in names if f"loader/tests/{name}.c" not in files]
    if not names or gone or len(set(names)) != len(names):
        raise ValueError(f"Native tests without a file, or named twice: {gone}")
    for path in re.findall(r"(?:loader/tests|tools)/[\w/]+\.py", workflow):
        is_test = path.startswith("loader/tests/") or path.rsplit("/", 1)[-1].startswith("test_")
        if is_test and path not in files and not path.startswith("tools/ci/"):
            raise ValueError(f"The workflow runs a test that is gone: {path}")
    print(f"{len(files) - len(not_run)} test files are named in the workflow, {len(not_run)} have a reason not to run")


if __name__ == "__main__":
    try:
        if sys.argv[1:] == ["revision"]:
            check_revision(os.environ.get("GITHUB_REF", ""), os.environ.get("GITHUB_SHA", ""))
        elif sys.argv[1:] == ["archive"]:
            run_archive()
        elif sys.argv[1:] == ["tests"]:
            check_tests(test_files(ROOT), WORKFLOW.read_text(encoding="utf-8"), NOT_RUN)
        else:
            raise ValueError("Expected revision, archive or tests")
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"CI check failed: {exc}", file=sys.stderr)
        sys.exit(1)
