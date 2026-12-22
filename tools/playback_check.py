"""Count video lookup, start and completion markers in a local loader log."""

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
