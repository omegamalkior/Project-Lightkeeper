"""Summarize one local startup without copying log text, URLs or identifiers. -AA"""
import argparse
import json
from pathlib import Path
import re


STAMP = r"^(?:\d\d:\d\d:\d\d\.\d+ )?"
REQUEST = re.compile(STAMP + r"\[[^\]\r\n]+\]\s+HTTPS?\s+GET\s+/viper\.txt(?:\?[^\s]*)?(?:\s|$)")
HEADER = re.compile(STAMP + r"    [A-Za-z0-9!#$%&'*+.^_`|~-]+: ")
RESPONSE = re.compile(STAMP + r"\s*->\s+(\d{3})\b")
GAME_OPEN = re.compile(STAMP + r"\[[^\]\r\n]+\]\s+GATE connection opened\s*$")
PATCH_TARGET = re.compile(r'["\']update_target["\']\s*:\s*["\']patch["\']')
PATCH_FAILURE = re.compile(r'["\']error_code["\']\s*:\s*(1028|1029)(?=\s*[,}]|\s*$)')
MAX_LINE = 256 * 1024


def lines(path):
    """Replace oversized records with a break in the event sequence."""
    if path is None:
        return
    with path.open("rb") as stream:
        while line := stream.readline(MAX_LINE + 1):
            if len(line) > MAX_LINE:
                while line and not line.endswith(b"\n"):
                    line = stream.readline(MAX_LINE + 1)
                yield ""
                continue
            yield line.decode("utf-8", "replace")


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
        if match := re.search(r"\bnew_package=(True|False)\b", line):
            result["new_package"] = match[1] == "True"
        if "patchmd5 version equal" in line:
            result["matching_update"] = True
        if "->start-gameplay" in line:
            result["game_start_requested"] = True
    for line in client:
        if "drpf" in line and PATCH_TARGET.search(line):
            if match := PATCH_FAILURE.search(line):
                number = int(match[1])
                if number not in result["patch_errors"]:
                    result["patch_errors"].append(number)
        if "/Patch/shaderDriver," in line and "failed: errno 2" in line:
            result["driver_record_missing"] = True
    directory = result["directory"]
    pending = False
    opened = False
    for line in server:
        if GAME_OPEN.match(line):
            opened = True
        # The local server does not label responses with a request ID. Only pair
        # contiguous request, header and response lines. Ignore header values.
        if pending:
            if HEADER.match(line):
                continue
            reply = RESPONSE.match(line)
            status = "unknown"
            if reply:
                status = {"200": "http_200", "404": "http_404"}.get(reply[1], "other")
            directory[status] += 1
        pending = bool(REQUEST.match(line))
        if pending:
            directory["requests"] += 1
    directory["unknown"] += int(pending)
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
