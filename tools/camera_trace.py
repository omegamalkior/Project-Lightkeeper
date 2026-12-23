"""Check five measured camera snapshots in a fixed-heading wall test.

Run with --example for the synthetic input, or pass a JSON filename.
This does not attach to a client or compute a camera position.
"""

import argparse
from decimal import Decimal, InvalidOperation
from fractions import Fraction
import json
import math
from pathlib import Path
import sys

PHASES = ("open", "wall", "aim", "release", "away")


def _exact(v):
    return Fraction(v) if type(v) is int else Fraction(Decimal(str(v)))


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate trace field")
    return fields


def _number(text):
    value = float(text)
    if not math.isfinite(value):
        raise ValueError("expected a finite JSON number")
    exact = Decimal(text)
    if exact == exact.to_integral_value():
        return int(exact)
    if Decimal(str(value)) != exact:
        raise ValueError("number loses decimal precision")
    return value


def parse_trace(text):
    return json.loads(text, object_pairs_hook=_unique_fields,
                      parse_float=_number, parse_constant=_number)


def vector(v):
    if not isinstance(v, list) or len(v) != 3:
        raise ValueError("expected three finite coordinates")
    x, y, z = v
    if (type(x) not in (float, int) or type(y) not in (float, int)
            or type(z) not in (float, int)
            or not (math.isfinite(x) and math.isfinite(y) and math.isfinite(z))):
        raise ValueError("expected three finite coordinates")
    return v


def intersects(start, end, box, margin):
    """Closed segment vs. a box expanded by a caller-chosen axis margin."""
    return _intersects(start, end, _box(box), margin)


def _box(box):
    if not isinstance(box, list) or len(box) != 2:
        raise ValueError("each box needs two opposite corners")
    lo = vector(box[0])
    hi = vector(box[1])
    if lo[0] >= hi[0] or lo[1] >= hi[1] or lo[2] >= hi[2]:
        raise ValueError("each lower box bound must be below its upper bound")
    return tuple(lo), tuple(hi)


def _intersects(start, end, box, margin):
    lo, hi = box
    enter, leave, eps = 0.0, 1.0, 1e-14
    for i in range(3):
        a, b, low, high = start[i], end[i], lo[i], hi[i]
        if a == b:
            if low - margin < a < high + margin:
                continue
            pad = 1e-12 * max(1.0, abs(low), abs(high), abs(a), margin)
            if abs((low - a) - margin) <= pad or abs((a - high) - margin) <= pad:
                return _contact(start, end, lo, hi, margin)
            return False
        d = b - a
        t1 = (low - margin - a) / d
        t2 = (high + margin - a) / d
        if t1 > t2:
            t1, t2 = t2, t1
        axis_eps = 1e-11 * max(1.0, abs(low), abs(high), abs(a), abs(b), margin) / abs(d)
        if axis_eps > eps:
            eps = axis_eps
        if t1 > enter:
            enter = t1
        if t2 < leave:
            leave = t2
        if enter - leave > eps:
            return False
    if abs(enter - leave) <= eps:
        return _contact(start, end, lo, hi, margin)
    return enter <= leave


def _contact(start, end, lo, hi, margin):
    """Resolve a borderline hit on a common integer grid, without rounding a gap shut."""
    ratios = [Decimal(str(v)).as_integer_ratio() for v in (*start, *end, *lo, *hi, margin)]
    scale = math.lcm(*(den for _, den in ratios))
    coords = [num * (scale // den) for num, den in ratios]
    pad = coords[-1]
    # Entry and exit are rational times, compared by cross multiplication.
    enter, den_in, leave, den_out = 0, 1, 1, 1
    for i in range(3):
        a, b = coords[i], coords[i + 3]
        low, high = coords[i + 6] - pad, coords[i + 9] + pad
        if a == b:
            if not low <= a <= high:
                return False
            continue
        first, last = (low - a, high - a) if a < b else (a - high, a - low)
        distance = abs(b - a)
        if first * den_in > enter * distance:
            enter, den_in = first, distance
        if last * den_out < leave * distance:
            leave, den_out = last, distance
    return enter * den_out <= leave * den_in


def outside(a, b, tolerance, *measurements):
    distance = math.dist(a, b)
    if distance <= tolerance:
        if not measurements and a != b and any(
                type(v) is int and abs(v) > 9007199254740992 for p in (a, b) for v in p):
            dx, dy, dz = _exact(a[0]) - _exact(b[0]), _exact(a[1]) - _exact(b[1]), _exact(a[2]) - _exact(b[2])
            tol = _exact(tolerance)
            if dx * dx + dy * dy + dz * dz > tol * tol:
                return True
        return False
    # Bound rounding at an inclusive boundary. Relative offsets can inherit
    # error from subtracting larger measured coordinates on the same axis.
    rounding = math.ulp(distance)
    for axis in range(3):
        x, y = a[axis], b[axis]
        if x != y:
            rounding += math.ulp(x) + math.ulp(y)
            for v in measurements:
                rounding += math.ulp(v[axis])
    return distance - tolerance > rounding


def _insufficient_retreat(open_anchor, wall_anchor, away_anchor, approach, tolerance):
    length = math.hypot(*approach)
    if length == 0:
        return False
    retreat = (wall_anchor[0] - away_anchor[0],
               wall_anchor[1] - away_anchor[1],
               wall_anchor[2] - away_anchor[2])
    progress = math.fsum((v / length) * d for v, d in zip(approach, retreat))
    term_err = 0.0
    for i in range(3):
        u = approach[i] / length
        term_err += (math.ulp(u * retreat[i])
                     + abs(u) * (math.ulp(wall_anchor[i]) + math.ulp(away_anchor[i]))
                     + (abs(retreat[i]) / length)
                     * (math.ulp(open_anchor[i]) + math.ulp(wall_anchor[i])))
    bound = 8.0 * (math.ulp(max(1.0, abs(progress), tolerance)) + term_err)
    if abs(progress - tolerance) > bound:
        return progress <= tolerance
    # Exact rational check without square root or division:
    # dot / ||approach|| <= tolerance <=> dot <= 0 or dot^2 <= tolerance^2 * ||approach||^2
    app_q = [_exact(w) - _exact(o) for o, w in zip(open_anchor, wall_anchor)]
    ret_q = [_exact(w) - _exact(a) for w, a in zip(wall_anchor, away_anchor)]
    dot = app_q[0] * ret_q[0] + app_q[1] * ret_q[1] + app_q[2] * ret_q[2]
    if dot <= 0:
        return True
    norm2 = app_q[0] * app_q[0] + app_q[1] * app_q[1] + app_q[2] * app_q[2]
    tol_q = _exact(tolerance)
    return dot * dot <= tol_q * tol_q * norm2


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
    offsets, anchors, eyes, failures = {}, {}, {}, []
    candidates = None
    missing_challenge = False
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
        anchors[phase], eyes[phase] = focus, eye
        offsets[phase] = vector([eye[0] - focus[0], eye[1] - focus[1], eye[2] - focus[2]])
        # Test the measured sightline, then check that the obstacle really
        # challenges the unobstructed offset at each wall position.
        if phase == "open":
            reference = eye
        else:
            open_off = offsets["open"]
            reference = vector([focus[0] + open_off[0],
                                focus[1] + open_off[1],
                                focus[2] + open_off[2]])
        challenged = False
        walls = set()
        for i, raw_box in enumerate(boxes):
            box = _box(raw_box)
            blocked = _intersects(focus, eye, box, margin)
            if blocked:
                failures.append(f"{phase}: blocked sightline or margin at box {i}")
            blocks = (blocked or reference != eye) and _intersects(focus, reference, box, 0)
            if blocks:
                challenged = True
            if blocks or phase in ("open", "away"):
                walls.add(box)
        # A moving prop may enter or leave the scene. The fixed test wall
        # must be present throughout and challenge all three middle views.
        candidates = walls if candidates is None else candidates & walls
        if phase in ("wall", "aim", "release") and not challenged:
            missing_challenge = True
            failures.append(phase + ": wall does not block the open reference")
        if phase in ("open", "away") and challenged:
            failures.append(phase + ": reference is not clear")
        if phase in ("aim", "release") and outside(anchors["wall"], focus, tolerance):
            failures.append(phase + ": focus moved during stationary check")
    if not candidates:
        if not missing_challenge:
            failures.append("no consistent fixed wall across the five views")
    else:
        for phase in ("open", "away"):
            if any(_intersects(anchors[phase], anchors["wall"], box, 0)
                   for box in candidates):
                failures.append(phase + ": straight walk crosses the fixed wall")
    approach = [anchors["wall"][0] - anchors["open"][0],
                anchors["wall"][1] - anchors["open"][1],
                anchors["wall"][2] - anchors["open"][2]]
    for phase, offset in offsets.items():
        dot = math.fsum(a * b for a, b in zip(approach, offset))
        if dot < 0:
            if abs(dot) <= 1e-9 * (math.hypot(*approach) * math.hypot(*offset) + 1.0):
                app_q = [_exact(w) - _exact(o) for o, w in zip(anchors["open"], anchors["wall"])]
                off_q = [_exact(e) - _exact(f) for e, f in zip(eyes[phase], anchors[phase])]
                if app_q[0] * off_q[0] + app_q[1] * off_q[1] + app_q[2] * off_q[2] >= 0:
                    continue
            failures.append(phase + ": eye moved ahead of the fixed-heading player")
    open_moved = outside(anchors["open"], anchors["wall"], tolerance)
    if not open_moved:
        failures.append("open: no measurable walk")
    if not outside(anchors["away"], anchors["wall"], tolerance):
        failures.append("away: no measurable walk")
    # A lateral step can clear the end of a wall without testing recovery
    # along the original approach. Measure progress on that axis only.
    if open_moved and _insufficient_retreat(
            anchors["open"], anchors["wall"], anchors["away"], approach, tolerance):
        failures.append("away: insufficient retreat along the approach axis")
    for before, after in (("wall", "release"), ("open", "away")):
        if outside(offsets[before], offsets[after], tolerance,
                   eyes[before], anchors[before], eyes[after], anchors[after]):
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
        failures = check(parse_trace(args.trace.read_text(encoding="utf-8-sig")))
    except (KeyError, ValueError, TypeError, OSError, OverflowError,
            InvalidOperation, RecursionError) as error:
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
