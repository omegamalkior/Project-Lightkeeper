"""Summarize explicit environment-volume cues in a local decoded timeline.

Read-only. No identifiers, source paths or scene contents in the output.
A repeated enable is not an explicit change. Runtime state is not inferred.
"""

import argparse
import json
import math
import sys
from decimal import Decimal, InvalidOperation
from pathlib import Path


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        # argparse normally includes the rejected arguments in the diagnostic.
        self.exit(2, "Expected one quoted timeline path. Use --help for usage.\n")


def _unique_fields(pairs):
    """Reject an ambiguous timeline before a later key can hide an earlier one."""
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate timeline field")
    return fields


def _reject_constant(_):
    raise ValueError("invalid JSON number")


def _timestamp(value, _isfinite=math.isfinite, _decimal=Decimal):
    """Avoid grouping distinct JSON times under a rounded numeric key."""
    kind = type(value)
    if kind is int:
        if value.bit_length() > 1023:
            try:
                if not _isfinite(value):
                    raise ValueError("expected a finite time")
            except OverflowError as exc:
                raise ValueError("expected a finite time") from exc
        return value
    if kind is _decimal:
        number = float(value)
        if not _isfinite(number):
            raise ValueError("expected a finite time")
        if number.is_integer() and value == value.to_integral_value():
            return int(value)
        if _decimal(str(number)) != value:
            raise ValueError("timestamp loses decimal precision")
        return number
    if kind is float and _isfinite(value):
        return 0 if value == 0.0 else value
    raise ValueError("expected a finite time")


def _disabled(item, props):
    if "disabled" not in item and "disabled" not in props:
        return False
    flag = item.get("disabled", props.get("disabled"))
    if type(flag) is not bool or props.get("disabled", flag) is not flag:
        raise ValueError("invalid or conflicting disabled flags")
    return flag


def summarize(root):
    """Group by target across active tracks and compare in timeline order."""
    if not isinstance(root, dict) or not ("children" in root or "frames" in root):
        raise ValueError("expected a decoded timeline")
    events = {}
    tracks = muted = skipped = 0
    pending = [(root, False)]
    while pending:
        node, inherited = pending.pop()
        props = node.get("properties", {})
        disabled = _disabled(node, props)
        blocked = inherited or disabled
        children = node.get("children", [])
        if not isinstance(children, list):
            raise ValueError("invalid child list")
        if "frames" in node and not isinstance(node["frames"], list):
            raise ValueError("invalid frame list")
        pending.extend((child, blocked) for child in reversed(children))
        if props.get("_metacls") != "TVolumeControl":
            continue
        if blocked:
            muted += 1
            continue
        tracks += 1
        frames = node.get("frames")
        if not isinstance(frames, list):
            raise ValueError("expected a frame list")
        for frame in frames:
            data = frame.get("properties", {})
            if _disabled(frame, data):
                skipped += 1
                continue
            target = data.get("volumeID")
            state = data.get("enable")
            when = _timestamp(frame.get("time"))
            if not isinstance(target, str) or not target.strip():
                raise ValueError("missing volume identifier")
            if not isinstance(state, bool):
                raise ValueError("expected a boolean enable flag")
            timeline = events.setdefault(target, {})
            # Store one boolean per timestamp until a duplicate requires a count.
            prior = timeline.get(when)
            if prior is None:
                timeline[when] = state
            elif type(prior) is bool:
                timeline[when] = [state if prior == state else None, 2]
            else:
                if prior[0] != state:
                    prior[0] = None
                prior[1] += 1

    results = []
    for number, timeline in enumerate(events.values(), 1):
        previous = None
        for when in sorted(timeline):
            value = timeline[when]
            if type(value) is bool:
                current, count = value, 1
            else:
                current, count = value
            if current is None:
                kind = "conflict"
            elif previous is None:
                kind = "observation"
            elif current == previous:
                kind = "repeat"
            else:
                kind = "change"
            results.append(dict(target=number, time=when, enable=current,
                                kind=kind, count=count))
            previous = current
    return dict(active_tracks=tracks, disabled_tracks=muted, disabled_frames=skipped,
                targets=len(events), cues=results)


def main():
    parser = _Parser(prog="weather_cues", description=__doc__, allow_abbrev=False)
    parser.add_argument("timeline", type=Path)
    args = parser.parse_args()
    try:
        root = json.loads(args.timeline.read_bytes(), object_pairs_hook=_unique_fields,
                          parse_float=Decimal, parse_constant=_reject_constant)
        result = summarize(root)
    except (OSError, ValueError, AttributeError, TypeError, RecursionError, OverflowError, InvalidOperation):
        print("Unreadable input or unsupported timeline structure.", file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
