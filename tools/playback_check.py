"""Summarize login video failure markers from a local Lightkeeper loader log."""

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
    result["video_presentation"] = "unverified"

    for line in lines:
        record = _RECORD.match(line)
        if not record:
            continue
        tag, message = record.groups()
        if tag == b"loader":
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", help="local drloader log to read")
    args = parser.parse_args()
    try:
        with open(args.log, "rb") as lines:
            report = summarize(lines)
    except OSError:
        print("Unable to read the loader log.", file=sys.stderr)
        return 1
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
