"""Compare an already observed room outcome with a declared QA expectation. -AA"""

import json
import sys
from pathlib import Path


def check(case):
    """One independent trial, two controls and one nominated barrier."""
    fields = {"target", "other", "expect_open", "expect_credits", "coop", "seen"}
    if not isinstance(case, dict) or set(case) != fields:
        raise ValueError("missing or unexpected trial fields")
    target = case["target"]
    other = case["other"]
    if not all(isinstance(x, str) and x and x.strip() == x for x in (target, other)):
        raise ValueError("need two nonempty control labels")
    if target == other:
        raise ValueError("controls must be distinct")
    opened = case["expect_open"]
    count = case["expect_credits"]
    coop = case["coop"]
    if type(opened) is not bool or type(coop) is not bool:
        raise ValueError("expect_open and coop must be booleans")
    if type(count) is not int or count not in (0, 1):
        raise ValueError("expect_credits must be 0 or 1")
    expected = {
        "open_visual": opened,
        "collision_clear": opened,
        "crossed": opened,
        "other_changed": False,
        "credits": [target] * count,
    }
    if coop:
        expected["peer_open"] = opened
    seen = case["seen"]
    if not isinstance(seen, dict) or set(seen) - set(expected):
        raise ValueError("unexpected observation fields")
    missing, conflicts = [], []
    for name, want in expected.items():
        actual = seen.get(name)
        if actual is None:
            missing.append(name)
        elif type(actual) is not type(want) or actual != want:
            conflicts.append(name)
    verdict = "FAIL" if conflicts else "UNKNOWN" if missing else "PASS"
    return verdict, conflicts, missing


def parse_observation(text):
    def unique_fields(pairs):
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ValueError("duplicate JSON field")
        return fields

    def reject_constant(_):
        raise ValueError("invalid JSON number")

    return json.loads(text, object_pairs_hook=unique_fields, parse_constant=reject_constant)


def self_test():
    base = dict(target="A1", other="A10", expect_open=True, expect_credits=1, coop=True)
    good = dict(open_visual=True, collision_clear=True, crossed=True,
                other_changed=False, credits=["A1"], peer_open=True)
    shut = dict(open_visual=False, collision_clear=False, crossed=False,
                other_changed=False, credits=[], peer_open=False)
    blocked = dict(base, expect_open=False, expect_credits=0)
    trials = [
        ("accepted", base, good, "PASS"),
        ("closed without activation", blocked, shut, "PASS"),
        ("prompt alone", base, {}, "UNKNOWN"),
        ("no crossing attempt", base, dict(good, crossed=None), "UNKNOWN"),
        ("visual only", base, dict(good, collision_clear=False, crossed=False), "FAIL"),
        ("wrong control", base, dict(good, credits=["A10"]), "FAIL"),
        ("duplicate credit", base, dict(good, credits=["A1", "A1"]), "FAIL"),
        ("two targets credited", base, dict(good, credits=["A1", "A10"]), "FAIL"),
        ("cancelled but credited", blocked, dict(shut, credits=["A1"]), "FAIL"),
        ("other group moved", base, dict(good, other_changed=True), "FAIL"),
        ("peer missing", base, dict(good, peer_open=None), "UNKNOWN"),
        ("peer disagrees", base, dict(good, peer_open=False), "FAIL"),
        ("left plate early", blocked, dict(shut, collision_clear=True), "FAIL"),
        ("replay after reset", blocked, dict(shut, open_visual=True), "FAIL"),
        ("persistent, no second credit", dict(base, expect_credits=0),
         dict(good, credits=[]), "PASS"),
        ("wrong and incomplete", base, dict(good, crossed=None, credits=[]), "FAIL"),
        ("bad boolean", base, dict(good, crossed=1), "FAIL"),
        ("solo", dict(base, coop=False),
         {k: v for k, v in good.items() if k != "peer_open"}, "PASS"),
    ]
    for label, spec, observed, want in trials:
        got, conflicts, missing = check(dict(spec, seen=observed))
        if got != want:
            raise AssertionError((label, want, got, conflicts, missing))
    valid = json.dumps(dict(base, seen=good))
    if check(parse_observation(valid))[0] != "PASS":
        raise AssertionError("valid JSON")
    invalid_inputs = (
        json.dumps(dict(base, seen=good, exploratory=True)),
        json.dumps(dict(base, seen=dict(good, unexpected=True))),
        valid.replace('"crossed": true', '"crossed": NaN'),
        valid.replace('"crossed": true', '"crossed": Infinity'),
        valid.replace('"crossed": true', '"crossed": -Infinity'),
        valid.replace('"crossed": true', '"crossed": false, "crossed": true'),
        valid.replace('"crossed": true', '"crossed": true, "crossed": null'),
        valid.replace('"coop": true', '"coop": false, "coop": true'),
    )
    for invalid in invalid_inputs:
        try:
            check(parse_observation(invalid))
        except ValueError:
            continue
        raise AssertionError("accepted invalid observation")
    print(f"{len(trials)} verdict and {len(invalid_inputs) + 1} input checks passed. No client was run.")


def main(args):
    if args == ["--self-test"]:
        self_test()
        return 0
    if len(args) != 1:
        raise ValueError("pass an observation JSON file or --self-test")
    result, conflicts, missing = check(parse_observation(Path(args[0]).read_text(encoding="utf-8-sig")))
    print(json.dumps(dict(result=result, conflicts=conflicts, missing=missing)))
    return {"PASS": 0, "FAIL": 1, "UNKNOWN": 2}[result]


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (ValueError, KeyError, TypeError, OSError, RecursionError) as exc:
        print(f"Invalid observation: {exc}", file=sys.stderr)
        sys.exit(3)
