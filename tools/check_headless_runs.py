"""Check the consistency of a local gameplay report. See docs/headless-runs.md."""

import argparse
import json
import sys


# Entering Haven can precede a campaign mission or follow the optional prologue.
ROUTES = {
    "campaign": ("selection", "haven", "movement", "mission"),
    "fresh": ("creation", "haven", "movement", "last_haven"),
    "returning": ("haven", "movement", "last_haven"),
    "prologue": ("mission", "creation", "haven", "movement", "last_haven"),
}
RESOURCES = ("profile", "overlay", "state", "log", "endpoint", "marker")


def label(value):
    return isinstance(value, str) and bool(value) and value == value.strip()


def unique_fields(pairs):
    result = dict(pairs)
    if len(pairs) != len(result):
        raise ValueError("duplicate report field")
    return result


def check(report, expected):
    """Return the concurrent client count, or raise ValueError at the first gap."""
    if not label(expected) or not isinstance(report, dict):
        raise ValueError("expected a build label and report object")
    route = report.get("route", "campaign")
    if not label(route) or route not in ROUTES:
        raise ValueError("unknown route")
    path = ROUTES[route]
    group = report.get("parallel", [])
    if not isinstance(group, list) or len(group) == 1:
        raise ValueError("parallel needs at least two clients or an empty list")
    seen = {}
    baseline = report.get("baseline")
    for i, run in enumerate([baseline, *group]):
        name = f"client {i}" if i else "baseline"
        if not isinstance(run, dict) or run.get("source") != "local-client":
            raise ValueError(f"{name}: missing local client evidence")
        if run.get("platform") != "windows":
            raise ValueError(f"{name}: expected a Windows client")
        if run.get("build") != expected:
            raise ValueError(f"{name}: unexpected build")
        for key in ("offline", "hidden", "silent", "disposable"):
            if run.get(key) is not True:
                raise ValueError(f"{name}: unconfirmed {key}")
        last = -1
        for step in ("frame", "updated", *path, "closed"):
            stamp = run.get(step)
            if type(stamp) is not int or stamp <= last:
                raise ValueError(f"{name}: missing or unordered {step}")
            last = stamp
        if i and run["frame"] <= baseline["closed"]:
            raise ValueError(f"{name}: baseline still active")
        if run.get("clean_exit") is not True:
            raise ValueError(f"{name}: unconfirmed clean exit")
        for key in RESOURCES:
            value = run.get(key)
            if key == "endpoint" and key in run and value is None:
                continue
            space = key if key in ("endpoint", "marker") else "storage"
            if not label(value):
                raise ValueError(f"{name}: missing {key}")
            resource = (space, value.casefold())
            if resource in seen and seen[resource] != i:
                raise ValueError(f"{name}: missing or reused {key}")
            seen[resource] = i
        if run.get("observed") != [run["marker"]]:
            raise ValueError(f"{name}: missing or foreign state marker")

    if group:
        if report.get("headroom") is not True:
            raise ValueError("unconfirmed capacity for the additional clients")
        start = max(run["haven"] for run in group)
        end = min(run[path[-1]] for run in group)
        if not all(start < run["movement"] < end for run in group):
            raise ValueError("movement outside the shared time in Haven")
    return len(group) or 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("expected", help="independently verified build label")
    args = parser.parse_args()
    try:
        report = json.load(sys.stdin, object_pairs_hook=unique_fields)
        count = check(report, args.expected)
    except ValueError as error:
        print(f"Incomplete report: {error}", file=sys.stderr)
        return 1
    print(f"Consistent report for {count} client(s) on the {report.get('route', 'campaign')} route."
          " Review the original evidence separately.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
