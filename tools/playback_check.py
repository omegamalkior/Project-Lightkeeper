"""Count loader markers or audit a single explicit playback event stream."""

import argparse
import json
import re
import sys

# Read event records only. Method lookups and exit summaries can name the same call.
_RECORD = re.compile(rb"^\s*\d+\.\d+\s+[EWIDT]\s+\d+\s+(loader|jni)\s+(.*)")
_START = re.compile(
    rb"unimplemented (?:static )?com/netease/messiah/CCLive\.StartLiveWithLocalVideo\("
)
_LOGIN = re.compile(rb"(?:^|/)Video/Login/login_part1_(in|loop)\.mp4$")
_OPEN = re.compile(rb"open\((.*), [^,()]*\) failed: errno 2\b")
_STAT = re.compile(rb"stat\((.*)\) failed\b")
_NOT_PLAYED = re.compile(rb"video: (.*), -?\d+ loop\(s\): not played")
_NOTICES = {
    b"video: -> OnNotify(onPlayCompleted)": "completion_notice",
    b"video: CCLive.OnNotify not exported": "notify_unavailable",
    b"video: no thread to report the end from; the launcher will wait for it": "report_thread_failed",
}


def login_part(path):
    match = _LOGIN.search(path.replace(b"\\", b"/"))
    if match:
        return "intro" if match[1] == b"in" else "loop"
    return None


def summarize(lines):
    """Count observed log messages. The loader may limit repetitions."""
    result = {
        part: {"stat_failed": 0, "open_enoent": 0, "unhandled_start": 0}
        for part in ("intro", "loop")
    }
    result["unclassified_unhandled_start"] = 0
    result["not_played"] = {"intro": 0, "loop": 0, "other": 0}
    result.update(dict.fromkeys(_NOTICES.values(), 0))
    result["video_presentation"] = "unverified"

    for line in lines:
        # Every recognized event contains one of these markers. Avoid parsing
        # the timestamp and tag on unrelated lines in large graphics logs.
        if line.find(b"failed") < 0 and line.find(b"unimplemented ") < 0 and line.find(b"video: ") < 0:
            continue
        record = _RECORD.match(line)
        if not record:
            continue
        tag, message = record.groups()
        if tag == b"loader":
            # The loader reports a skipped video and its notification separately.
            # The notification has no path, so it cannot identify a specific start.
            if message.startswith(b"video: "):
                message = message.rstrip(b"\r")
                skipped = _NOT_PLAYED.fullmatch(message)
                if skipped:
                    result["not_played"][login_part(skipped[1]) or "other"] += 1
                elif message in _NOTICES:
                    result[_NOTICES[message]] += 1
                continue

            opened = _OPEN.match(message)
            lookup = opened or _STAT.match(message)
            if lookup:
                part = login_part(lookup[1])
                if part:
                    result[part]["open_enoent" if opened else "stat_failed"] += 1
            continue

        start = _START.match(message)
        if start:
            arg = re.match(rb'"([^"]*)"', message[start.end():])
            part = login_part(arg[1]) if arg else None
            if part:
                result[part]["unhandled_start"] += 1
            else:
                result["unclassified_unhandled_start"] += 1

    return result


def _unique_fields(pairs):
    fields = dict(pairs)
    if len(fields) != len(pairs):
        raise ValueError("duplicate event field")
    return fields


def _nonnegative_int(value):
    if type(value) is not int or value < 0:
        raise ValueError("expected a nonnegative integer")
    return value


def summarize_events(lines):
    """Audit one explicitly recorded attempt. Never infer playback from a loader log."""
    run = start = terminal = ended = plan = last_pts = None
    last_ms = -1
    returned = False
    advances = 0
    seen = set()
    issues = {}
    captions = {"observed": 0, "missing": None, "early": 0, "late": 0, "max_abs_ms": None}

    def flag(key, count=1):
        issues[key] = issues.get(key, 0) + count

    for line in lines:
        row = json.loads(line, object_pairs_hook=_unique_fields)
        if not isinstance(row, dict):
            raise ValueError("expected an event object")
        attempt = _nonnegative_int(row.get("run"))
        ms = _nonnegative_int(row.get("ms"))
        if (run is not None and run != attempt) or ms < last_ms:
            raise ValueError("mixed attempts or clock regression")
        run, last_ms = attempt, ms
        kind = row.get("event")
        if kind in ("trigger", "file", "notice"):
            continue
        if kind == "start":
            if start is not None:
                flag("duplicate_start")
                continue
            start = ms
            plan = row.get("captions_ms")
            if plan is not None:
                if not isinstance(plan, list):
                    raise ValueError("invalid caption plan")
                for due in plan:
                    _nonnegative_int(due)
            continue
        if kind not in ("frame", "caption", "complete", "skip", "return"):
            raise ValueError("unrecognized event")
        if start is None:
            flag("before_start")
        elif kind in ("complete", "skip"):
            if terminal is None:
                terminal, ended = kind, ms
            else:
                flag("duplicate_terminal" if terminal == kind else "conflicting_terminal")
        elif kind == "return":
            if terminal is None:
                flag("early_return")
            elif returned:
                flag("duplicate_return")
            else:
                returned = True
        elif terminal is not None:
            flag("after_terminal")
        elif kind == "frame":
            pts = _nonnegative_int(row.get("pts_ms"))
            if last_pts is None or pts > last_pts:
                last_pts = pts
                advances += 1
            elif pts < last_pts:
                flag("frame_regression")
        elif kind == "caption":
            cue = _nonnegative_int(row.get("cue"))
            if plan is None or cue >= len(plan):
                flag("unknown_caption")
            elif cue in seen:
                flag("duplicate_caption")
            else:
                seen.add(cue)
                drift = ms - start - plan[cue]
                captions["early"] += int(drift < 0)
                captions["late"] += int(drift > 0)
                captions["max_abs_ms"] = max(captions["max_abs_ms"] or 0, abs(drift))

    # A skip can happen before the first frame. Only earlier captions were due.
    if terminal == "complete" and advances < 2:
        flag("no_frame_progress")
    captions["observed"] = len(seen)
    if plan is not None and terminal is not None:
        missing = sum(i not in seen and (terminal == "complete" or due < ended - start)
                      for i, due in enumerate(plan))
        captions["missing"] = missing
        if missing:
            flag("missing_caption", missing)
    sequence = "consistent" if returned else "incomplete"
    return {
        "sequence": "inconsistent" if issues else sequence,
        "started": start is not None,
        "terminal": terminal,
        "returned": returned,
        "advancing_samples": advances,
        "captions": captions,
        "issues": issues,
        "video_presentation": "unverified",
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--events", action="store_true", help="audit one normalized JSONL attempt")
    parser.add_argument("log", help="local loader log or event file to read")
    args = parser.parse_args()
    try:
        with open(args.log, "rb") as lines:
            report = summarize_events(lines) if args.events else summarize(lines)
    except (ValueError, RecursionError):
        print("Invalid event record, attempt ID or clock.", file=sys.stderr)
        return 2
    except OSError:
        print("Unable to read the event file." if args.events else "Unable to read the loader log.",
              file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return int(args.events and report["sequence"] != "consistent")


if __name__ == "__main__":
    sys.exit(main())
