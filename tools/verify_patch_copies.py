"""Verify local update packs without launching the game or changing the copies."""

import argparse
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate entry")
    return result


def read_index(folder):
    manifest = folder / "loadJson.txt"
    if manifest.is_symlink() or not manifest.is_file():
        raise ValueError("missing manifest")
    with manifest.open(encoding="utf-8-sig") as source:
        entries = json.load(source, object_pairs_hook=unique_keys)
    if not isinstance(entries, dict):
        raise ValueError("expected a mapping")

    packs = defaultdict(list)
    for row in entries.values():
        if not isinstance(row, list) or len(row) != 6:
            raise ValueError("unexpected record")
        size, number, checksum, _, _, offset = row
        if type(size) is not int or size < 0:
            raise ValueError("invalid size")
        if size == 0:
            continue  # Directory and placeholder entries have no bytes to verify.
        if (type(number) is not int or not 0 <= number <= 65535
                or type(offset) is not int or offset < 0 or offset + size >= 2**63
                or not isinstance(checksum, str)
                or not re.fullmatch(r"[a-fA-F0-9]{32}", checksum)):
            raise ValueError("invalid range or checksum")
        packs[number].append((offset, size, bytes.fromhex(checksum)))
    if not packs:
        raise ValueError("no content records")
    return packs


def check_range(stream, offset, size, expected):
    stream.seek(offset)
    digest = hashlib.md5(usedforsecurity=False)
    while size:
        part = stream.read(min(size, 1024 * 1024))
        if not part:
            return "short"
        digest.update(part)
        size -= len(part)
    return "verified" if digest.digest() == expected else "mismatch"


def audit(folder, required, verified):
    counts = Counter()
    for number, records in read_index(folder).items():
        # A manifest entry's label never becomes a filesystem path.
        pack = folder / ("Patch%d.mpk" % number if number else "Patch.mpk")
        required.update((size, digest) for _, size, digest in records)
        try:
            if pack.is_symlink() or not pack.is_file():
                counts["unavailable"] += len(records)
                continue
            stream = pack.open("rb")
        except OSError:
            counts["unavailable"] += len(records)
            continue
        with stream:
            for offset, size, digest in sorted(records):
                try:
                    status = check_range(stream, offset, size, digest)
                except OSError:
                    status = "unavailable"
                counts[status] += 1
                if status == "verified":
                    verified.add((size, digest))
    return counts


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folders", nargs="+", type=Path,
                        help="local directories containing loadJson.txt and Patch*.mpk")
    args = parser.parse_args()
    required = set()
    verified = set()
    damaged = False
    for number, folder in enumerate(args.folders, 1):
        try:
            counts = audit(folder, required, verified)
        except (OSError, ValueError, RecursionError):
            print(f"Copy {number} has a missing, empty, unreadable or unsupported manifest.")
            return 2
        total = sum(counts.values())
        damaged |= counts["verified"] != total
        print(f"Copy {number} verified {counts['verified']}/{total} nonempty records. "
              f"Unavailable {counts['unavailable']}, short {counts['short']}, "
              f"checksum mismatch {counts['mismatch']}.")
    missing = required - verified
    print(f"Combined coverage {len(verified)}/{len(required)} distinct contents. "
          f"Unverified {len(missing)} ({sum(size for size, _ in missing)} bytes).")
    return int(damaged)


if __name__ == "__main__":
    raise SystemExit(main())
