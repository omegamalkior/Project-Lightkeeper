"""Verify local update packs without launching the game or changing the copies."""

import argparse
import hashlib
import json
import re
import stat
from collections import Counter, defaultdict
from pathlib import Path


CHUNK_SIZE = 1024 * 1024
HEX32_FULLMATCH = re.compile(r"[a-fA-F0-9]{32}").fullmatch


def unique_keys(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError("duplicate entry")
    return result


def invalid_number(value):
    raise ValueError("non-JSON number")


def file_state(path):
    try:
        info = path.lstat()
    except OSError:
        return None
    if not stat.S_ISREG(info.st_mode):
        return None
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def read_index(folder, snapshots):
    manifest = folder / "loadJson.txt"
    state = file_state(manifest)
    if state is None:
        raise ValueError("missing manifest")
    snapshots.append((manifest, state))
    with manifest.open(encoding="utf-8-sig") as source:
        entries = json.load(source, object_pairs_hook=unique_keys, parse_constant=invalid_number)
    if not isinstance(entries, dict):
        raise ValueError("expected a mapping")

    packs = defaultdict(list)
    fullmatch = HEX32_FULLMATCH
    fromhex = bytes.fromhex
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
                or not fullmatch(checksum)):
            raise ValueError("invalid range or checksum")
        packs[number].append((offset, size, fromhex(checksum)))
    if not packs:
        raise ValueError("no content records")
    return packs


def check_range(stream, offset, size, expected, current_pos=None):
    if current_pos != offset:
        stream.seek(offset)
    if size <= CHUNK_SIZE:
        part = stream.read(size)
        if len(part) == size:
            return "verified" if hashlib.md5(part, usedforsecurity=False).digest() == expected else "mismatch"
        if not part:
            return "short"
        digest = hashlib.md5(part, usedforsecurity=False)
        remaining = size - len(part)
    else:
        digest = hashlib.md5(usedforsecurity=False)
        remaining = size
    while remaining:
        part = stream.read(min(remaining, CHUNK_SIZE))
        if not part:
            return "short"
        digest.update(part)
        remaining -= len(part)
    return "verified" if digest.digest() == expected else "mismatch"


def audit(folder, required, verified, snapshots):
    counts = Counter()
    for number, records in read_index(folder, snapshots).items():
        # A manifest entry's label never becomes a filesystem path.
        pack = folder / ("Patch%d.mpk" % number if number else "Patch.mpk")
        required.update((size, digest) for _, size, digest in records)
        state = file_state(pack)
        snapshots.append((pack, state))
        if state is None:
            counts["unavailable"] += len(records)
            continue
        buffering = CHUNK_SIZE if state[2] >= CHUNK_SIZE else -1
        try:
            stream = pack.open("rb", buffering=buffering)
        except OSError:
            counts["unavailable"] += len(records)
            continue
        with stream:
            records.sort()
            pos = 0
            for offset, size, digest in records:
                try:
                    status = check_range(stream, offset, size, digest, pos)
                except OSError:
                    status = "unavailable"
                    pos = None
                else:
                    pos = None if status == "short" else offset + size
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
    snapshots = []
    damaged = False
    for number, folder in enumerate(args.folders, 1):
        try:
            counts = audit(folder, required, verified, snapshots)
        except (OSError, ValueError, RecursionError):
            print(f"Copy {number} has a missing, empty, unreadable or unsupported manifest.")
            return 2
        total = sum(counts.values())
        damaged |= counts["verified"] != total
        print(f"Copy {number} verified {counts['verified']}/{total} nonempty records. "
              f"Unavailable {counts['unavailable']}, short {counts['short']}, "
              f"checksum mismatch {counts['mismatch']}.")
    # A later copy may take long enough for a previously read file to change.
    if any(file_state(path) != before for path, before in snapshots):
        print("Input changed during verification. Recheck stable copies.")
        return 2
    missing = required - verified
    print(f"Combined coverage {len(verified)}/{len(required)} distinct contents. "
          f"Unverified {len(missing)} ({sum(size for size, _ in missing)} bytes).")
    return int(damaged)


if __name__ == "__main__":
    raise SystemExit(main())
