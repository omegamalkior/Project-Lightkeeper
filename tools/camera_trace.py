"""Check five measured camera snapshots in a fixed-heading wall test.

Run with --example for the synthetic input, or pass a JSON filename.
This does not attach to a client or compute a camera position.
"""

import argparse
import json
import math
from pathlib import Path
import sys

PHASES = ("open", "wall", "aim", "release", "away")


def vector(v):
    if (not isinstance(v, list) or len(v) != 3
            or not all(type(n) in (float, int) and math.isfinite(n) for n in v)):
        raise ValueError("expected three finite coordinates")
    return v


def intersects(start, end, box, margin):
    """Closed segment vs. a box expanded by a caller-chosen axis margin."""
    if not isinstance(box, list) or len(box) != 2:
        raise ValueError("each box needs two opposite corners")
    lo, hi = map(vector, box)
    if any(a >= b for a, b in zip(lo, hi)):
        raise ValueError("each lower box bound must be below its upper bound")
    enter, leave = 0.0, 1.0
    for a, b, low, high in zip(start, end, lo, hi):
        if a == b:
            if not low - margin <= a <= high + margin:
                return False
            continue
        t1 = (low - margin - a) / (b - a)
        t2 = (high + margin - a) / (b - a)
        enter = max(enter, min(t1, t2))
        leave = min(leave, max(t1, t2))
    return enter <= leave


def check(data):
    if not isinstance(data, dict):
        raise ValueError("expected an object")
    margin, tolerance = data["margin"], data["tolerance"]
    for n in (margin, tolerance):
        if type(n) not in (float, int) or not math.isfinite(n) or n < 0:
            raise ValueError("margin and tolerance must be finite and nonnegative")
    frames = data["frames"]
    if not isinstance(frames, list) or len(frames) != len(PHASES):
        raise ValueError("expected five frames")
    offsets, anchors, failures = {}, {}, []
    for phase, frame in zip(PHASES, frames):
        if not isinstance(frame, dict) or frame["phase"] != phase:
            raise ValueError("expected phase " + phase)
        eye, focus = vector(frame["eye"]), vector(frame["focus"])
        boxes = frame["boxes"]
        if not isinstance(boxes, list) or type(frame["aiming"]) is not bool:
            raise ValueError("expected a list of boxes and a boolean aiming state")
        if frame["aiming"] != (phase == "aim"):
            failures.append(phase + ": unexpected aim state")
        if eye == focus:
            raise ValueError(phase + ": distinct eye and focus required")
        anchors[phase] = focus
        offsets[phase] = vector([e - f for e, f in zip(eye, focus)])
        # Test the measured sightline, then check that the obstacle really
        # challenges the unobstructed offset at each wall position.
        reference = vector([a + b for a, b in zip(focus, offsets["open"])])
        challenged = False
        for i, box in enumerate(boxes):
            if intersects(focus, eye, box, margin):
                failures.append(f"{phase}: blocked sightline or margin at box {i}")
            if intersects(focus, reference, box, 0):
                challenged = True
        if phase in ("wall", "aim", "release") and not challenged:
            failures.append(phase + ": wall does not block the open reference")
        if phase in ("open", "away") and challenged:
            failures.append(phase + ": reference is not clear")
        if phase in ("aim", "release") and math.dist(anchors["wall"], focus) > tolerance:
            failures.append(phase + ": focus moved during stationary check")
    for phase in ("open", "away"):
        if math.dist(anchors[phase], anchors["wall"]) <= tolerance:
            failures.append(phase + ": no measurable walk")
    for before, after in (("wall", "release"), ("open", "away")):
        if math.dist(offsets[before], offsets[after]) > tolerance:
            failures.append(after + ": offset differs from " + before)
    return failures


def example():
    # Synthetic units. Positive Z points back toward the fixed wall.
    wall = [[-3, -2, 0], [3, 4, 0.25]]
    samples = (("open", -6, 4), ("wall", -1, 0.7), ("aim", -1, 0.5),
               ("release", -1, 0.7), ("away", -7, 4))
    return {"margin": 0.1, "tolerance": 0.05, "frames": [
        {"phase": phase, "aiming": phase == "aim", "focus": [0, 1, z],
         "eye": [0, 1, z + distance], "boxes": [wall]}
        for phase, z, distance in samples
    ]}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    opts = parser.add_mutually_exclusive_group(required=True)
    opts.add_argument("--example", action="store_true")
    opts.add_argument("trace", type=Path, nargs="?")
    args = parser.parse_args()
    if args.example:
        print(json.dumps(example(), indent=2))
        return 0
    try:
        failures = check(json.loads(args.trace.read_text(encoding="utf-8-sig")))
    except (KeyError, ValueError, TypeError, OSError, OverflowError) as error:
        print("Invalid trace:", error, file=sys.stderr)
        return 2
    for failure in failures:
        print(failure)
    if failures:
        return 1
    print("Five snapshots passed the supplied wall and recovery checks.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
