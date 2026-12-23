"""Check the structure of one or two local classic PCAP archives, without reading bodies."""

import argparse
import json
import os
import stat
import struct
import sys
from contextlib import ExitStack
from itertools import zip_longest


# Byte order and the number of nanoseconds in one fractional clock unit.
FORMATS = {
    bytes.fromhex("d4c3b2a1"): ("<", 1000),
    bytes.fromhex("a1b2c3d4"): (">", 1000),
    bytes.fromhex("4d3cb2a1"): ("<", 1),
    bytes.fromhex("a1b23c4d"): (">", 1),
}


class ArchiveError(ValueError):
    pass


def fingerprint(info):
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def headers(stream, size, result):
    """Yield only fixed-size headers. The caller must open the file unbuffered."""
    header = stream.read(24)
    if len(header) != 24 or header[:4] not in FORMATS:
        raise ArchiveError("expected a complete classic PCAP header")
    order, unit = FORMATS[header[:4]]
    major, minor, limit = struct.unpack_from(order + "HH8xI", header, 4)
    if (major, minor) != (2, 4) or not limit:
        raise ArchiveError("unsupported version or zero snapshot limit")
    yield header

    record = struct.Struct(order + "IIII")
    rec_size = record.size
    unpack = record.unpack
    read = stream.read
    seek = stream.seek
    seek_cur = os.SEEK_CUR
    pos = 24
    count = clipped = 0
    first = last = None
    while pos < size:
        raw = read(rec_size)
        if len(raw) != rec_size:
            raise ArchiveError("incomplete record header")
        pos += rec_size
        seconds, fraction, stored, original = unpack(raw)
        if fraction * unit >= 1_000_000_000:
            raise ArchiveError("invalid fractional timestamp")
        if stored > min(original, limit) or stored > size - pos:
            raise ArchiveError("invalid or incomplete record")
        if stored:
            seek(stored, seek_cur)
            pos += stored
        timestamp = seconds * 1_000_000_000 + fraction * unit
        if first is None:
            first = timestamp
        last = timestamp
        count += 1
        if stored < original:
            clipped += 1
        yield raw

    if not count or pos != size or stream.tell() != size:
        raise ArchiveError("expected at least one complete record")
    if last < first:
        raise ArchiveError("last timestamp precedes the first")
    result.update(bytes=size, records=count, clipped_records=clipped, span_ns=last - first)


def inspect_files(reference, candidate=None):
    """Stream one or two header sequences and report aggregate measurements only."""
    with ExitStack() as stack:
        sources = []
        report = {}

        def records(path, label):
            before = os.stat(path)
            if not stat.S_ISREG(before.st_mode):
                raise ArchiveError("expected a regular file")
            stream = stack.enter_context(open(path, "rb", buffering=0))
            sources.append((path, stream, fingerprint(before)))
            report[label] = {}
            return headers(stream, before.st_size, report[label])

        left = records(reference, "reference")
        if candidate is None:
            for _ in left:
                pass
        else:
            right = records(candidate, "candidate")
            relation = "same_headers"
            for a, b in zip_longest(left, right):
                if a is not None and b is not None and a != b:
                    relation = "different_headers"
                elif relation == "same_headers":
                    if a is None:
                        relation = "candidate_extends"
                    elif b is None:
                        relation = "candidate_shorter"
            report["relation"] = relation

        for path, stream, before in sources:
            if fingerprint(os.fstat(stream.fileno())) != before or fingerprint(os.stat(path)) != before:
                raise ArchiveError("file changed during check")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference")
    parser.add_argument("candidate", nargs="?")
    args = parser.parse_args(argv)
    try:
        report = inspect_files(args.reference, args.candidate)
    except ArchiveError as exc:
        print(f"Archive check failed. {exc}.", file=sys.stderr)
        return 2
    except OSError:
        print("Archive check failed. Cannot read input file.", file=sys.stderr)
        return 2
    print(json.dumps(report, sort_keys=True))
    return int(report.get("relation") in ("different_headers", "candidate_shorter"))


if __name__ == "__main__":
    raise SystemExit(main())
