"""Read-only checks for launch diagnostics. No client, server or process probes.

The command line checks only the named archive/index pairs. The recording
helpers are for launchers using the lifecycle format in docs/launch-evidence.md.
Neither content framing nor a normal shutdown establishes game entry.
"""
import argparse
import json
import os
from pathlib import Path
import re
import stat
import struct


_LENGTH = struct.Struct("<I")


def _records(stream, size):
    # Same framing as mumudump.index_ok. Carry only an unfinished record.
    count = 0
    tail = b""
    while size:
        block = stream.read(min(size, 256 * 1024))
        if not block:
            return "short_read", count
        size -= len(block)
        data = tail + block
        end = len(data)
        offset = 0
        while offset + 4 <= end:
            length, = _LENGTH.unpack_from(data, offset)
            if not 0 < length < 1024:
                return "invalid_length", count
            stop = offset + 64 + length
            if stop > end:
                break
            offset = stop
            count += 1
        tail = data[offset:]
    return ("framed" if count and not tail else "truncated"), count


def _probe(path, index):
    try:
        before = path.stat()
        if not stat.S_ISREG(before.st_mode):
            return "not_file", 0
        with path.open("rb", buffering=0) as f:
            if not before.st_size:
                return "empty", 0
            if index:
                result = _records(f, before.st_size)
            else:
                result = ("readable" if f.read(1) else "short_read"), 0
            after = os.fstat(f.fileno())
        if (not os.path.samestat(before, after) or
                (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns)):
            return "changed", 0
        return result
    except FileNotFoundError:
        return "missing", 0
    except OSError:
        return "unreadable", 0


def inspect_pairs(directory, expected):
    """Use an independently supplied inventory. Never infer it from visible files."""
    names = list(expected)
    if not names or len(set(names)) != len(names):
        raise ValueError("Expected a nonempty list of distinct archive names")
    if not all(re.fullmatch(r"Patch[0-9]*\.mpk", name) for name in names):
        raise ValueError("Expected plain Patch*.mpk names")
    rows = []
    for name in names:
        archive, _ = _probe(directory / name, False)
        index, count = _probe(directory / (name + "info"), True)
        rows.append(dict(name=name, archive=archive, index=index, complete_records=count))
    return rows


def pairs_framed(rows):
    rows = list(rows)
    return bool(rows) and all(r["archive"] == "readable" and r["index"] == "framed"
                              and r["complete_records"] > 0 for r in rows)


KINDS = ("cold", "warm", "resume-interrupted")
_FULL = ("start", "port", "server-start", "pid", "server-ready",
         "loader-start", "pid", "loader-result", "loader-end", "server-result", "exit")
_SMOKE = _FULL[:5] + _FULL[-2:]


def lifecycle(path, kind=None):
    """Parse a single wrapper journal without sorting, deduplicating or inferring its state."""
    if kind is not None and kind not in KINDS:
        raise ValueError("Unknown run kind")
    stamps, results, pids, events, issues, errors = {}, {}, [], [], [], []
    port = None
    if path is not None:
        with path.open("r", encoding="utf-8-sig", errors="replace", newline="") as stream:
            for raw in stream:
                if not raw.endswith("\n"):
                    issues.append("unfinished launcher line")
                line = raw.removesuffix("\n").removesuffix("\r")
                if line.startswith(("failure ", "launch error ", "supervision error ")):
                    errors.append("launcher failure")
                    continue
                if line.startswith("run-kind "):
                    tag = line[9:]
                    if tag not in KINDS or events != ["start"] or (kind and kind != tag):
                        raise ValueError("Invalid or conflicting run kind")
                    kind = tag
                    events.append("run-kind")
                    continue
                numeric = re.fullmatch(r"(port|pid|loader-result|server-result) ([0-9]{1,10})", line)
                timed = re.fullmatch(r"([0-9]{1,20}) ([A-Za-z-]+)", line)
                if numeric:
                    key, number = numeric[1], int(numeric[2])
                    if key == "port":
                        if not 0 < number <= 65535:
                            raise ValueError("Invalid port")
                        port = number
                    elif key == "pid":
                        if not 0 < number < 2**32 or number in pids:
                            raise ValueError("Invalid or repeated child ID")
                        pids.append(number)
                    else:
                        results[key.removesuffix("-result")] = number
                        if number:
                            errors.append(key + " failed")
                elif timed:
                    key = timed[2]
                    if key in stamps:
                        raise ValueError("Duplicate launch marker")
                    if key in ("server-stop-timeout", "UNEXPECTED-WINDOW"):
                        errors.append(key)
                    stamps[key] = int(timed[1])
                else:
                    issues.append("unrecognized launcher record")
                    continue
                events.append(key)
    order = tuple(e for e in events if e != "run-kind")
    times = list(stamps.values())
    if order not in (_FULL, _SMOKE) or times != sorted(times):
        issues.append("missing or out-of-order launch records")
    return dict(run_kind=kind or "unknown", stamps=stamps, results=results,
                pids=pids, port=port, issues=issues, errors=errors,
                server_only=order == _SMOKE, clean_shutdown=not issues and not errors)


_LINE = re.compile(rb"\s*([0-9]+\.[0-9]{3}) I +[0-9]+ +loader +(.+)")
_SUMMARY = re.compile(rb"stubs: ([0-9]+) unimplemented imports, ([0-9]+) of them were called")
_DETAIL = re.compile(rb" *[1-9][0-9]* x \S.* \[\S.*\]")
_CAPTURE = re.compile(rb"frame ([0-9]+) captured to (?:.*[/\\])?frame_\1\.bmp"
                      rb"(?: \(([1-9][0-9]*)x([1-9][0-9]*), format -?[0-9]+\))?")
_MARKS = {b"first frame presented": "first_present_call_ms",
          b"60 frames presented": "sixty_present_calls_ms"}


def loader_records(path, stamps):
    """Match the end report from stub_report, including all advertised rows."""
    offset = stamps.get("loader-start", 0)
    end = stamps.get("loader-end")
    marks, frames, dimensions, issues = {}, {}, {}, set()
    remaining = None
    details = set()
    last = 0
    cache_opens = 0
    with path.open("rb") as stream:
        for raw in stream:
            cache_opens += b"/PSOCache," in raw
            if not raw.endswith(b"\n"):
                issues.add("unfinished loader line")
            if remaining is None and b"vulkan:" not in raw and b"stubs:" not in raw:
                continue
            match = _LINE.fullmatch(raw.removesuffix(b"\n").removesuffix(b"\r"))
            if not match:
                if remaining is not None:
                    issues.add("unrecognized report tail")
                continue
            ts = offset + round(float(match[1]) * 1000)
            body = match[2]
            if end is not None and ts > end:
                issues.add("record after loader end")
            if remaining is not None:
                if ts < last:
                    issues.add("reversed report timestamp")
                last = ts
                if remaining and _DETAIL.fullmatch(body):
                    # Identical lines may be genuine, but cannot independently
                    # establish that a missing line wasn't replaced by a repeat.
                    if body in details:
                        issues.add("ambiguous repeated report detail")
                    details.add(body)
                    remaining -= 1
                else:
                    issues.add("unexpected report tail")
                continue
            if body.startswith(b"stubs:"):
                summary = _SUMMARY.fullmatch(body)
                if not summary:
                    issues.add("malformed loader end report")
                    continue
                if ts < last:
                    issues.add("report before renderer milestone")
                last = ts
                remaining = int(summary[2])
                if remaining > int(summary[1]):
                    issues.add("invalid report count")
                continue
            if not body.startswith(b"vulkan: "):
                continue
            last = max(last, ts)
            message = body[8:]
            key = _MARKS.get(message)
            if key:
                if key in marks:
                    issues.add("repeated presentation milestone")
                marks[key] = ts
            elif message.startswith(b"vkCreateSwapchainKHR"):
                marks.setdefault("swapchain_attempt_ms", ts)
            elif message.startswith(b"frame ") and b" captured to " in message:
                capture = _CAPTURE.fullmatch(message)
                if not capture or int(capture[1]) in frames:
                    issues.add("inconsistent capture record")
                else:
                    frames[int(capture[1])] = ts
                    if capture[2]:
                        dimensions[int(capture[1])] = (int(capture[2]), int(capture[3]))
    if remaining is None or remaining:
        issues.add("missing or partial loader end report")
    first = marks.get("first_present_call_ms")
    later = [*frames.values()]
    if "sixty_present_calls_ms" in marks:
        later.append(marks["sixty_present_calls_ms"])
    if first is None:
        issues.add("no presentation")
    elif any(t < first for t in later):
        issues.add("frame before first presentation")
    return dict(marks=marks, frames=frames, dimensions=dimensions,
                cache_opens=cache_opens, issues=sorted(issues))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    parser.add_argument("expected", nargs="+", help="Expected archive basenames from a separate inventory")
    args = parser.parse_args()
    try:
        pairs = inspect_pairs(args.directory, args.expected)
    except ValueError as exc:
        parser.error(str(exc))
    print(json.dumps(dict(pairs=pairs, framing_ok=pairs_framed(pairs))))
    raise SystemExit(0 if pairs_framed(pairs) else 1)
