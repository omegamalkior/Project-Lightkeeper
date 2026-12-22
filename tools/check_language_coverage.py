"""Report which startup tables and main text catalogs a local patch index lists."""

import argparse
import json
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


def coverage(index, code):
    prefix = f"GameConfig/LangExData/{code}/"
    return tuple(listed(index, prefix + stem + code + ".json")
                 for stem in ("patch_", "patchGame_", ""))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path, help="offline copy containing loadJson.txt")
    parser.add_argument("--language", choices=CODES, help="check only this language")
    args = parser.parse_args()
    codes = (args.language,) if args.language else CODES
    path = args.directory / "loadJson.txt"
    try:
        if path.is_symlink() or not path.is_file():
            raise ValueError("expected a regular file")
        with path.open(encoding="utf-8-sig") as source:
            index = json.load(source, object_pairs_hook=unique_entries)
        if not isinstance(index, dict):
            raise ValueError("expected a mapping")
        rows = {code: coverage(index, code) for code in codes}
    except (OSError, ValueError, RecursionError):
        print("Cannot read an unambiguous language index in this format.", file=sys.stderr)
        return 2

    print("Nonempty records listed in this index only")
    print("Language   patch   patchGame   main")
    for code, flags in rows.items():
        patch, game, catalog = ("yes" if present else "no" for present in flags)
        print(f"{code:<11}{patch:<8}{game:<12}{catalog}")
    print("Pack integrity, mounting and menu persistence require separate checks.")
    return 0 if all(all(flags) for flags in rows.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
