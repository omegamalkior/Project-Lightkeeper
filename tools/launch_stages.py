"""Summarize one local startup without copying log text, URLs or identifiers. -AA"""
import argparse
import codecs
import io
import json
from pathlib import Path
import re


STAMP = r"^(?:\d\d:\d\d:\d\d\.\d+ )?"
HTTP = re.compile(STAMP + r"\[[^\]\r\n]+\]\s+HTTPS?\s+(?=[A-Z]+\s+)")
DIRECTORY = re.compile(r"GET\s+/viper\.txt(?:\?[^\s]*)?(?:\s|$)")
HEADER = re.compile(STAMP + r"    [A-Za-z0-9!#$%&'*+.^_`|~-]+: ")
RESPONSE = re.compile(STAMP + r"\s*->\s+(\d{3})\b")
GAME_OPEN = re.compile(STAMP + r"\[[^\]\r\n]+\]\s+GATE connection opened\s*$")
DRIVER_MISSING = re.compile(r"failed: errno 2\b")
NEW_PACKAGE = re.compile(r"\bnew_package=(True|False)\b")
DECODER = json.JSONDecoder()
PATCH_TARGET = re.compile(r'["\']update_target["\']\s*:\s*["\']patch["\']')
PATCH_FAILURE = re.compile(r'["\']error_code["\']\s*:\s*(1028|1029)(?=\s*[,}]|\s*$)')
MAX_LINE = 256 * 1024


def _records(stream, limit, newline):
    while line := stream.readline(limit + 1):
        if len(line) > limit:
            while line and not line.endswith(newline):
                line = stream.readline(limit + 1)
            yield line[:0]
        else:
            yield line


def lines(path):
    """Bound each record in bytes. Keep a break in the sequence for skipped lines."""
    if path is None:
        return
    with path.open("rb") as stream:
        # peek() can retain an entire buffer while the iterator is suspended.
        prefix = stream.read(len(codecs.BOM_UTF8))
        if prefix != codecs.BOM_UTF8:
            stream.seek(0)
        if prefix.startswith((codecs.BOM_UTF16_LE, codecs.BOM_UTF16_BE)):
            # Windows text redirection can produce UTF-16. Splitting its raw
            # bytes on LF would also split characters and lose later markers. -A
            with io.TextIOWrapper(stream, encoding="utf-16", errors="replace", newline="\n") as text:
                for line in _records(text, MAX_LINE // 2, "\n"):
                    # Some characters occupy two UTF-16 code units.
                    if len(line) > MAX_LINE // 4 and len(line.encode("utf-16-le")) > MAX_LINE:
                        line = ""
                    yield line
            return
        for line in _records(stream, MAX_LINE, b"\n"):
            yield line.decode("utf-8", "replace")


def _patch_error(line):
    start = line.find("{")
    if start >= 0:
        try:
            record, _ = DECODER.raw_decode(line, start)
        except (ValueError, RecursionError):
            # Older flat records also use single quotes. Never combine a
            # target from one object with an error in another. -A
            end = line.find("}", start)
            if end < 0 or line.count("{") != 1 or line.count("}") != 1:
                return None
            line = line[start:end + 1]
        else:
            code = record.get("error_code")
            if record.get("update_target") == "patch" and type(code) is int and code in (1028, 1029):
                return code
            return None
    if PATCH_TARGET.search(line) and (match := PATCH_FAILURE.search(line)):
        return int(match[1])
    return None


def summarize(launcher, client, server):
    result = {
        "new_package": None,
        "matching_update": False,
        "game_start_requested": False,
        "driver_record_missing": False,
        "patch_errors": [],
        "directory": {"requests": 0, "http_200": 0, "http_404": 0, "other": 0, "unknown": 0},
    }
    for line in launcher:
        if "new_package" in line and (match := NEW_PACKAGE.search(line)):
            result["new_package"] = match[1] == "True"
        if "patchmd5 version equal" in line:
            result["matching_update"] = True
        if "->start-gameplay" in line:
            result["game_start_requested"] = True
    for line in client:
        if "drpf" in line and "update_target" in line and "error_code" in line:
            number = _patch_error(line)
            if number is not None and number not in result["patch_errors"]:
                result["patch_errors"].append(number)
        if "/Patch/shaderDriver," in line and DRIVER_MISSING.search(line):
            result["driver_record_missing"] = True
    directory = result["directory"]
    pending = None
    opened = False
    for line in server:
        if not opened and "GATE connection opened" in line and GAME_OPEN.match(line):
            opened = True
        if pending is not None and HEADER.match(line):
            continue
        if "HTTP" in line and (request := HTTP.match(line)):
            target = DIRECTORY.match(line, request.end()) is not None
            if target:
                directory["requests"] += 1
                directory["unknown"] += 1
            # None means idle. Only a single directory request can claim
            # an unlabelled reply. A second request makes the group ambiguous. -A
            pending = pending is None and target
            continue
        if pending and (reply := RESPONSE.match(line)):
            status = {"200": "http_200", "404": "http_404"}.get(reply[1], "other")
            directory[status] += 1
            directory["unknown"] -= 1
        pending = None
    result["entry_evidence"] = (
        "connection_opened" if opened else
        "directory_request_only" if directory["requests"] else
        "no_entry_markers"
    )
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("launcher", "client", "server"):
        parser.add_argument("--" + key, type=Path, help=f"one isolated {key} log")
    args = parser.parse_args()
    if not any(vars(args).values()):
        parser.error("supply at least one log from one run")
    try:
        report = summarize(lines(args.launcher), lines(args.client), lines(args.server))
    except (OSError, ValueError):
        parser.exit(2, "Unable to read a selected log. Check the file and access permissions.\n")
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
