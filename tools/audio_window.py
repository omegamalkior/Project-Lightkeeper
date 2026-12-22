"""Count mixer activity strictly between two observed frame captures. -AA"""

import argparse
import json
import re
from pathlib import Path


PREFIX = rb"^\s*(\d+\.\d+) [DI] +\d+ loader +"
FRAME = re.compile(PREFIX + rb"vulkan: capture at [\d.]+ s \(run time [\d.]+ s\) is frame (\d+)$")
PLAYER = re.compile(PREFIX + rb"audio: player (\w+)(?:: \d+ Hz,| destroyed)")
STATS = re.compile(
    PREFIX + rb"audio stats: player=(\w+) submitted=(\d+) completed=(\d+) queued=\d+ "
    rb"empty=(\d+) errors=(\d+) peak16=(-?\d+)$"
)


def records(stream):
    # Discard long non-audio messages without retaining their contents.
    limit = 512
    while line := stream.readline(limit):
        if len(line) == limit:
            while line and not line.endswith(b"\n"):
                line = stream.readline(limit)
            continue
        yield line.rstrip(b"\r\n")


def summarize(stream, first, last):
    if first >= last:
        raise ValueError("Select two distinct frames in increasing order.")
    previous = {}
    start = end = None
    reports = intervals = submitted = completed = empty = errors = 0
    peak = None
    latest = 0
    for line in records(stream):
        if marker := FRAME.match(line):
            frame = int(marker[2])
            if frame == first:
                if start is not None:
                    raise ValueError("Ambiguous start frame.")
                start = float(marker[1])
            elif frame == last:
                if start is None or end is not None:
                    raise ValueError("Missing or ambiguous capture boundary.")
                end = float(marker[1])
                if end <= max(start, latest):
                    raise ValueError("Capture times overlap or are out of order.")
            continue
        if start is None or end is not None:
            continue
        if player := PLAYER.match(line):
            previous.pop(player[2], None)
            continue
        row = STATS.match(line)
        if not row:
            continue
        time = float(row[1])
        if time <= start:
            continue
        latest = max(latest, time)
        reports += 1
        counts = tuple(map(int, row.groups()[2:6]))
        prior = previous.get(row[2])
        previous[row[2]] = time, counts
        # The first report can include samples from before the first frame.
        if prior is None:
            continue
        prior_time, before = prior
        changes = [a - b for a, b in zip(counts, before)]
        if time <= prior_time or min(changes) < 0:
            raise ValueError("Out-of-order or reset counters within one player.")
        intervals += 1
        submitted += changes[0]
        completed += changes[1]
        empty += changes[2]
        errors += changes[3]
        value = int(row[7])
        if value >= 0:
            peak = max(peak or 0, value)
    if end is None:
        raise ValueError("Both capture markers must be present in the log.")
    return dict(first_frame=first, last_frame=last, elapsed_seconds=round(end - start, 3),
                reports=reports, player_intervals=intervals, submitted=submitted,
                completed=completed, empty_transitions=empty, write_errors=errors,
                peak16=peak)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("first", type=int)
    parser.add_argument("last", type=int)
    args = parser.parse_args()
    try:
        with args.log.open("rb") as stream:
            result = summarize(stream, args.first, args.last)
    except OSError:
        parser.error("Cannot read the specified loader log.")
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(result, indent=2))
    return 0 if result["player_intervals"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
