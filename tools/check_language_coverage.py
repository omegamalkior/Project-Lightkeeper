"""Report which startup tables and main text catalogs a local patch index lists."""

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path


CODES = ("en", "ja", "cn", "hk", "es_la")


def unique_entries(pairs):
    entries = {}
    for name, value in pairs:
        if name in entries:
            raise ValueError("ambiguous index")
        entries[name] = value
    return entries


def listed(index, name):
    if name not in index:
        return False
    row = index[name]
    if not isinstance(row, list) or len(row) != 6 or type(row[0]) is not int or row[0] < 0:
        raise ValueError("invalid language record")
    return row[0] > 0


def matches(directory, row):
    size, number, checksum, _, _, offset = row
    if (type(number) is not int or not 0 <= number <= 65535
            or type(offset) is not int or offset < 0 or offset + size >= 2**63
            or not isinstance(checksum, str) or not re.fullmatch(r"[a-fA-F0-9]{32}", checksum)):
        raise ValueError("invalid language range")
    pack = directory / (f"Patch{number}.mpk" if number else "Patch.mpk")
    if pack.is_symlink() or not pack.is_file():
        return False
    digest = hashlib.md5(usedforsecurity=False)
    with pack.open("rb") as stream:
        if offset + size > stream.seek(0, 2):
            return False
        stream.seek(offset)
        while size:
            part = stream.read(min(size, 1024 * 1024))
            if not part:
                return False
            digest.update(part)
            size -= len(part)
    return digest.digest() == bytes.fromhex(checksum)


def coverage(index, code, directory=None):
    prefix = f"GameConfig/LangExData/{code}/"
    names = [prefix + stem + code + ".json" for stem in ("patch_", "patchGame_", "")]
    return tuple(listed(index, name) and (directory is None or matches(directory, index[name]))
                 for name in names)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="offline copy containing loadJson.txt")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--language", choices=CODES, help="check only this language")
    mode.add_argument("--verified-codes", action="store_true",
                      help="emit only codes with three matching pack ranges for this launch")
    args = parser.parse_args(argv)
    codes = (args.language,) if args.language else CODES
    path = args.directory / "loadJson.txt"
    try:
        if path.is_symlink() or not path.is_file():
            raise ValueError("expected a regular file")
        with path.open(encoding="utf-8-sig") as source:
            index = json.load(source, object_pairs_hook=unique_entries)
        if not isinstance(index, dict):
            raise ValueError("expected a mapping")
        directory = args.directory if args.verified_codes else None
        rows = {code: coverage(index, code, directory) for code in codes}
    except (OSError, ValueError, RecursionError):
        print("Cannot read an unambiguous language index in this format.", file=sys.stderr)
        return 2

    if args.verified_codes:
        available = [code for code, flags in rows.items() if all(flags)]
        if not available:
            print("No complete language matches this index.", file=sys.stderr)
            return 1
        print(",".join(available))
        return 0

    print("Nonempty records listed in this index only")
    print("Language   patch   patchGame   main")
    for code, flags in rows.items():
        patch, game, catalog = ("yes" if present else "no" for present in flags)
        print(f"{code:<11}{patch:<8}{game:<12}{catalog}")
    print("Pack integrity, mounting and menu persistence require separate checks.")
    return 0 if all(all(flags) for flags in rows.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
