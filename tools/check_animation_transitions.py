"""Review manually annotated action transitions offline. No game access.

Use a CSV with case, expected, observed, pose_ok, recovery_ms and budget_ms.
Record milestones separated by |, without repeating a state on every frame.
Use yes or no for pose_ok. Measure the time to regain control after the final
action signal. Use a known-good run to set the recovery budget in milliseconds.
"""
# Original checks -AA. CSV validation and exact timing comparisons -A.
import argparse
from collections import Counter
import csv
from decimal import Decimal, InvalidOperation
from io import StringIO
from pathlib import Path


REQUIRED = ("case", "expected", "observed", "pose_ok", "recovery_ms", "budget_ms")


def read_rows(stream):
    """Reject ambiguous evidence before printing any case results."""
    reader = csv.reader(stream, strict=True)
    header = [field.strip().lower() for field in next(reader, [])]
    if "" in header or len(header) != len(set(header)):
        raise ValueError("Column names must be unique and nonempty.")
    missing = [name for name in REQUIRED if name not in header]
    if missing:
        raise ValueError("Missing columns: " + ", ".join(missing))
    rows = []
    for fields in reader:
        if not fields:
            continue
        if len(fields) != len(header):
            raise ValueError(
                f"Line {reader.line_num} has {len(fields)} cells, expected {len(header)}."
            )
        rows.append(dict(zip(header, fields)))
    if not rows:
        raise ValueError("No observations in the worksheet.")
    return rows


def in_order(shorter, longer):
    """Check whether skipping entries in longer can produce shorter."""
    remaining = iter(longer)
    return all(step in remaining for step in shorter)


def judge(row):
    def get(key):
        return (row.get(key) or "").strip().lower()

    observed = get("observed")
    pose = get("pose_ok")
    if not observed:
        return "INCOMPLETE" if pose or get("recovery_ms") else "NOT RUN"
    expected = get("expected")
    truth = [x.strip() for x in expected.split("|")]
    seen = truth if observed == expected else [x.strip() for x in observed.split("|")]
    if not get("case") or not all(truth) or (seen is not truth and not all(seen)):
        return "INVALID"

    findings = []
    if truth != seen:
        target, actual = Counter(truth), Counter(seen)
        extra, missing = actual - target, target - actual
        if extra.keys() & target.keys():
            findings.append("EXTRA EVENT")
        if missing:
            findings.append("MISSING EVENT")
        # When both insertions and deletions occurred, order can be ambiguous.
        if (actual.keys() - target.keys()
                or (not extra and not in_order(seen, truth))
                or (not missing and not in_order(truth, seen))):
            findings.append("ORDER OR UNEXPECTED STATE")
    if pose == "no":
        findings.append("POSE MISMATCH")
    elif pose != "yes":
        findings.append("POSE UNVERIFIED")

    times = []
    for col in ("recovery_ms", "budget_ms"):
        raw = get(col)
        if not raw:
            continue
        # Decimal silently removes even misplaced underscores in strings.
        if "_" in raw:
            return "INVALID"
        try:
            value = Decimal(raw)
        except InvalidOperation:
            return "INVALID"
        if not value.is_finite() or value < 0:
            return "INVALID"
        times.append(value)
    if len(times) != 2:
        findings.append("TIME UNVERIFIED")
    elif times[0] > times[1]:
        findings.append("LATE RECOVERY")
    return ", ".join(findings) or "PASS"


def test():
    base = dict(case="A", expected="start|finish|ready", observed="start|finish|ready",
                pose_ok="yes", recovery_ms="20", budget_ms="20")
    cases = [
        ({}, "PASS"),
        (dict(observed="start|ready"), "MISSING EVENT"),
        (dict(observed="start|finish|finish|ready"), "EXTRA EVENT"),
        (dict(observed="start|ready|finish"), "ORDER OR UNEXPECTED STATE"),
        (dict(observed="start|finish|ready|stale"), "ORDER OR UNEXPECTED STATE"),
        (dict(pose_ok="no"), "POSE MISMATCH"),
        (dict(pose_ok=""), "POSE UNVERIFIED"),
        (dict(budget_ms=""), "TIME UNVERIFIED"),
        (dict(recovery_ms="21"), "LATE RECOVERY"),
        (dict(recovery_ms="-1"), "INVALID"),
        (dict(recovery_ms="nan"), "INVALID"),
        (dict(recovery_ms="_2__0_"), "INVALID"),
        (dict(budget_ms="2__0"), "INVALID"),
        (dict(recovery_ms="2e1", budget_ms="20.0"), "PASS"),
        (dict(observed="", recovery_ms="", pose_ok=""), "NOT RUN"),
        (dict(observed=""), "INCOMPLETE"),
        (dict(expected="start|cancel|ready", observed="start|cancel|ready"), "PASS"),
        (dict(expected="start|cancel|ready", observed="start|cancel|finish|ready"),
         "ORDER OR UNEXPECTED STATE"),
        (dict(recovery_ms="-1e-400"), "INVALID"),
        (dict(recovery_ms="20.000000000000001"), "LATE RECOVERY"),
        (dict(observed="ready|start"), "MISSING EVENT, ORDER OR UNEXPECTED STATE"),
        (dict(observed="finish|start|ready|ready"), "EXTRA EVENT, ORDER OR UNEXPECTED STATE"),
        (dict(expected="move|stop|move", observed="move|stop|move"), "PASS"),
    ]
    for patch, expected in cases:
        result = judge({**base, **patch})
        if result != expected:
            raise AssertionError((patch, result, expected))
    header = ",".join(REQUIRED)
    sample = ",".join(base[key] for key in REQUIRED)
    bad = [
        (header + ",observed", sample + ",start|finish|ready"),
        (header + ", POSE_OK ", sample + ",yes"),
        (header + ",", sample + ",yes"),
        (header, sample + ",extra"),
        (header, sample.rsplit(",", 1)[0]),
        (header, sample + '\n"unterminated'),
        (header, ""),
    ]
    for names, values in bad:
        try:
            read_rows(StringIO(names + "\n" + values))
        except (ValueError, csv.Error):
            continue
        raise AssertionError("Invalid worksheet was accepted.")
    valid = read_rows(StringIO(header + ',notes\n' + sample + ',"one, two"\n'))
    if len(valid) != 1 or judge(valid[0]) != "PASS":
        raise AssertionError("Valid worksheet rejected.")
    print(len(cases) + len(bad) + 1, "synthetic checker tests passed. No gameplay tested.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--self-test", action="store_true")
    parser.add_argument("file", nargs="?", type=Path)
    args = parser.parse_args()
    if args.self_test:
        test()
    if args.file:
        try:
            with args.file.open(encoding="utf-8-sig", newline="") as stream:
                rows = read_rows(stream)
        except (csv.Error, ValueError, OSError) as error:
            parser.error(str(error))
        passed = True
        for row in rows:
            state = judge(row)
            print(row["case"], state)
            if state != "PASS":
                passed = False
        return 0 if passed else 1
    if not args.self_test:
        parser.error("Pass a CSV path or --self-test.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
