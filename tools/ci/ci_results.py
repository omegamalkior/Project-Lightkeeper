"""Decide which Windows checks cover a branch tip, using public metadata only."""

import re
from collections import defaultdict

REPO = "omegamalkior/Project-Lightkeeper"
WORKFLOW = ".github/workflows/windows.yml"
API = f"repos/{REPO}/actions"
STEPS = (
    "Check triggering revision",
    "Test CI checks",
    "Run archive metadata regressions",
    "Build Windows x64 loader",
    "Run offline native tests",
    "Run libc regression tests",
    "Check Python and run offline regressions",
    "Verify current revision",
    "Save tested loader",
)


def successful(record):
    return record.get("status") == "completed" and record.get("conclusion") == "success"


def latest(runs, workflow_id, branch, sha):
    """Never search backwards for a successful run. A PR is a different checkout."""
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        return None
    matches = {}
    numbers, identities = {}, {}
    for run in runs:
        if run["head_branch"] != branch or run["event"] not in ("push", "workflow_dispatch"):
            continue
        repo_name = (run.get("repository") or {}).get("full_name")
        head_repo_name = (run.get("head_repository") or {}).get("full_name")
        if (repo_name != REPO or head_repo_name != REPO
                or run["path"] != WORKFLOW or run["workflow_id"] != workflow_id):
            return None
        number, attempt, run_id = run["run_number"], run["run_attempt"], run["id"]
        if any(type(n) is not int or n <= 0 for n in (number, attempt, run_id)):
            return None
        identity = number, run["head_sha"], run["event"]
        if (numbers.setdefault(number, run_id) != run_id
                or identities.setdefault(run_id, identity) != identity):
            return None
        key = number, attempt
        if key in matches and matches[key] != run:
            return None
        matches[key] = run
    if not matches:
        return None
    run = matches[max(matches)]
    return run if run["head_sha"] == sha else None


def covers_tests(run, jobs):
    """A successful old workflow or a skipped step cannot certify the QA suite."""
    if not successful(run):
        return False
    windows = [job for job in jobs if job.get("name") == "windows"]
    if len(windows) != 1:
        return False
    job = windows[0]
    if not successful(job) or job.get("run_id") != run["id"]:
        return False
    if any(job.get(k) != run[k] for k in ("run_attempt", "head_branch", "head_sha")):
        return False
    raw_steps = job.get("steps")
    if not isinstance(raw_steps, list) or any(not isinstance(s, dict) for s in raw_steps):
        return False
    steps = [step for step in raw_steps if step.get("name") in STEPS]
    return [s["name"] for s in steps] == list(STEPS) and all(map(successful, steps))


def snapshot(get, tips):
    """Take a complete snapshot of the Windows workflow rather than mixing workflows."""
    path = f"{API}/workflows/windows.yml"
    workflow = get(path)
    workflow_id = workflow["id"]
    if (workflow["path"] != WORKFLOW or workflow["state"] != "active"
            or type(workflow_id) is not int or workflow_id <= 0):
        raise ValueError("Invalid workflow identity")
    rows = defaultdict(list)
    seen = set()
    owners = {}
    page = 1
    while True:
        batch = get(f"{path}/runs?per_page=100&page={page}")
        for row in batch["workflow_runs"]:
            key = row["id"], row["run_attempt"]
            if key in seen or owners.setdefault(row["id"], row["head_branch"]) != row["head_branch"]:
                raise ValueError("Ambiguous run in the workflow listing")
            seen.add(key)
            if row["head_branch"] in tips:
                rows[row["head_branch"]].append(row)
        if type(batch["total_count"]) is not int or len(seen) > batch["total_count"]:
            raise ValueError("Invalid run count")
        if len(seen) == batch["total_count"]:
            break
        if len(batch["workflow_runs"]) < 100 or page * 100 > len(seen):
            raise ValueError("Incomplete or changing run list")
        page += 1
    return {b: latest(rows[b], workflow_id, b, sha) for b, sha in tips.items()}


def evidence(run):
    """Bind saved coverage to one specific successful workflow attempt."""
    return {
        "branch": run["head_branch"], "revision": run["head_sha"],
        "workflow": run["workflow_id"], "run": run["id"],
        "attempt": run["run_attempt"], "steps": list(STEPS),
    }


def assess(get, tips, current_tips, *, saved=None):
    """Bind job evidence to the latest attempt and recheck both inputs before success."""
    initial = snapshot(get, tips)
    results = {}
    passed = set()
    for branch, run in initial.items():
        if not run:
            continue
        rid, attempt = run["id"], run["run_attempt"]
        url = f"https://github.com/{REPO}/actions/runs/{rid}"
        if not successful(run):
            outcome = "failure" if run.get("status") == "completed" else "pending"
        elif saved is not None:
            # Only a previously verified job on this exact attempt is reusable.
            outcome = "stale"
            if saved.get(branch) == evidence(run):
                passed.add(branch)
        else:
            data = get(f"{API}/runs/{rid}/attempts/{attempt}/jobs?per_page=100")
            outcome = "coverage unverified"
            jobs = data.get("jobs")
            if (isinstance(jobs, list) and type(data.get("total_count")) is int
                    and len(jobs) == data["total_count"] and covers_tests(run, jobs)):
                passed.add(branch)
        results[branch] = (outcome, url, None)
    if passed:
        final = snapshot(get, tips)
        live = current_tips()
        for branch in passed:
            if live.get(branch) == tips[branch] and final[branch] == initial[branch]:
                results[branch] = ("success", results[branch][1], evidence(initial[branch]))
            else:
                results[branch] = ("stale", results[branch][1], None)
    return results
