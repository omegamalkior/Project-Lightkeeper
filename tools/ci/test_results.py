from copy import deepcopy
import unittest

from ci_results import REPO, STEPS, WORKFLOW, assess, latest, covers_tests


SHA = "a" * 40
OTHER = "b" * 40
RUN = dict(
    repository={"full_name": REPO}, head_repository={"full_name": REPO},
    head_sha=SHA, head_branch="main", path=WORKFLOW, workflow_id=42,
    event="push", id=81, run_number=8, run_attempt=2, status="completed",
    conclusion="success"
)
JOB = dict(
    name="windows", run_id=81, run_attempt=2, head_branch="main",
    head_sha=SHA, status="completed", conclusion="success",
    steps=[dict(name=name, status="completed", conclusion="success") for name in STEPS],
)


class ReportTests(unittest.TestCase):
    def test_other_branch_or_pr_never_proves_main(self):
        for row in (dict(RUN, head_branch="review/test"), dict(RUN, event="pull_request"),
                    dict(RUN, head_sha=OTHER), dict(RUN, path="other.yml"),
                    dict(RUN, head_repository={"full_name": "other/fork"}),
                    dict(RUN, workflow_id=100), dict(RUN, run_attempt=0)):
            with self.subTest(row=row):
                self.assertIsNone(latest([row], 42, "main", SHA))

    def test_red_or_pending_rerun_wins_even_if_old_green_appears_first(self):
        for status, result in (("in_progress", None), ("completed", "failure"),
                               ("completed", "cancelled"), ("completed", "skipped")):
            newer = dict(RUN, run_attempt=3, status=status, conclusion=result)
            for rows in ([newer, RUN], [RUN, newer]):
                winner = latest(rows, 42, "main", SHA)
                self.assertEqual(winner, newer)
                self.assertFalse(covers_tests(winner, [JOB]))

    def test_conflicting_records_and_new_commit(self):
        for row in (dict(RUN, conclusion="failure"), dict(RUN, id=90),
                    dict(RUN, run_number=9), dict(RUN, head_sha=OTHER, run_attempt=3),
                    dict(RUN, id=90, run_number=9, head_sha=OTHER)):
            self.assertIsNone(latest([RUN, row], 42, "main", SHA))

    def test_attempt_identity_and_coverage(self):
        self.assertTrue(covers_tests(RUN, [JOB]))
        self.assertFalse(covers_tests(RUN, [JOB, JOB]))
        for job in (dict(JOB, run_attempt=1), dict(JOB, run_id=82),
                    dict(JOB, head_sha=OTHER), dict(JOB, head_branch="other"),
                    dict(JOB, steps=JOB["steps"][1:])):
            self.assertFalse(covers_tests(RUN, [job]))
        for i in range(len(STEPS)):
            for result in ("failure", "skipped", "cancelled"):
                job = deepcopy(JOB)
                job["steps"][i]["conclusion"] = result
                self.assertFalse(covers_tests(RUN, [job]))

    def evaluate(self, last=RUN, tip=SHA, jobs=None, saved=None, first=RUN):
        replies = iter([first, last])

        def get(path):
            if path.endswith("windows.yml"):
                return {"id": 42, "path": WORKFLOW, "state": "active"}
            if "/attempts/" in path:
                self.assertIsNone(saved)
                self.assertIn("/81/attempts/2/jobs?", path)
                return {"total_count": 1, "jobs": [JOB] if jobs is None else jobs}
            return {"total_count": 1, "workflow_runs": [next(replies)]}

        return assess(get, {"main": SHA}, lambda: {"main": tip}, saved=saved)["main"]

    def test_final_read_requires_unchanged_ref_and_attempt(self):
        self.assertEqual(self.evaluate()[0], "success")
        self.assertEqual(self.evaluate(tip=OTHER)[0], "stale")
        self.assertEqual(self.evaluate(last=dict(RUN, run_attempt=3))[0], "stale")
        self.assertEqual(self.evaluate(jobs=[])[::2], ("coverage unverified", None))

    def test_cached_success_is_bound_to_branch_attempt_and_required_steps(self):
        proof = self.evaluate()[2]
        saved = {"main": proof}
        self.assertEqual(self.evaluate(saved=saved)[0], "success")
        for change in (dict(branch="sibling"), dict(revision=OTHER), dict(attempt=1),
                       dict(run=82), dict(workflow=43), dict(steps=list(STEPS[:-1]))):
            with self.subTest(change=change):
                old = {"main": dict(proof, **change)}
                self.assertEqual(self.evaluate(saved=old)[::2], ("stale", None))
        self.assertEqual(self.evaluate(saved={})[0], "stale")
        self.assertEqual(self.evaluate(saved=saved, tip=OTHER)[0], "stale")
        retry = dict(RUN, run_attempt=3)
        self.assertEqual(self.evaluate(saved=saved, first=retry)[0], "stale")
        self.assertEqual(self.evaluate(saved=saved, last=retry)[0], "stale")
        failed = dict(retry, conclusion="failure")
        self.assertEqual(self.evaluate(saved=saved, first=failed)[0], "failure")

    def test_snapshot_never_falls_back_to_an_older_green_attempt(self):
        for status, result, expected in (("in_progress", None, "pending"),
                                         ("completed", "failure", "failure")):
            retry = dict(RUN, run_attempt=3, status=status, conclusion=result)
            for rows in ([retry, RUN], [RUN, retry]):
                def get(path):
                    if path.endswith("windows.yml"):
                        return {"id": 42, "path": WORKFLOW, "state": "active"}
                    self.assertNotIn("/attempts/", path)
                    return {"total_count": 2, "workflow_runs": rows}

                with self.subTest(status=status, first=rows[0]["run_attempt"]):
                    results = assess(get, {"main": SHA}, lambda: {"main": SHA})
                    self.assertEqual(results["main"][0], expected)

    def test_incomplete_page_is_not_a_pass(self):
        def get(path):
            if path.endswith("windows.yml"):
                return {"id": 42, "path": WORKFLOW, "state": "active"}
            return {"total_count": 2, "workflow_runs": [RUN]}

        with self.assertRaises(ValueError):
            assess(get, {"main": SHA}, lambda: {"main": SHA})

    def test_null_repository_metadata_fails_closed(self):
        for row in (dict(RUN, head_repository=None), dict(RUN, repository=None)):
            with self.subTest(row=row):
                self.assertIsNone(latest([row], 42, "main", SHA))

    def test_boolean_total_count_never_proves_coverage(self):
        def get(path):
            if path.endswith("windows.yml"):
                return {"id": 42, "path": WORKFLOW, "state": "active"}
            if "/attempts/" in path:
                return {"total_count": True, "jobs": [JOB]}
            return {"total_count": 1, "workflow_runs": [RUN]}

        self.assertEqual(assess(get, {"main": SHA}, lambda: {"main": SHA})["main"][::2],
                         ("coverage unverified", None))

    def test_missing_or_malformed_job_steps_fail_closed(self):
        for bad in (dict(JOB, steps=None), dict(JOB, steps=[None]),
                    {k: v for k, v in JOB.items() if k != "steps"}):
            with self.subTest(bad=bad):
                self.assertFalse(covers_tests(RUN, [bad]))
