"""Export only numeric unit payouts from a local, already readable fish table.

The input is inert. No client imports, unmarshal, archive access, or execution.
The operator chooses the offline period and optional spending-independent limit.
"""
import argparse
import json
from pathlib import Path
import struct


MAX_FILE = 2 * 1024 * 1024


def require(condition):
    if not condition:
        raise ValueError("Unrecognized or inconsistent fish price data")


def uint(data, pos):
    """Read a bounded unsigned table integer."""
    result = 0
    for shift in range(0, 35, 7):
        require(pos < len(data))
        byte = data[pos]
        pos += 1
        result |= (byte & 127) << shift
        if byte < 128:
            require(result <= 0xffffffff and (not shift or byte))
            return result, pos
    raise ValueError("Invalid table integer")


def u32(data, pos):
    require(0 <= pos <= len(data) - 4)
    return struct.unpack_from("<I", data, pos)[0]


def table_payload(data):
    """Locate a single length-prefixed string pool with the named fish fields."""
    require(16 <= len(data) <= MAX_FILE)
    candidates = []
    for start in range(5, min(4096, len(data) - 12)):
        if data[start - 5] & 127 != ord("s"):
            continue
        size = u32(data, start - 4)
        count = u32(data, start)
        base = start + (count + 2) * 4
        if not (2 <= count <= 4096 and base < start + size <= len(data)):
            continue
        offsets = struct.unpack_from(f"<{count + 1}I", data, start + 4)
        if (offsets[0] != 0 or base + offsets[-1] >= start + size or
                any(a > b for a, b in zip(offsets, offsets[1:]))):
            continue
        fields = [data[base + a:base + b] for a, b in zip(offsets, offsets[1:])]
        if b"sellItems" in fields and b"id" in fields:
            candidates.append((fields, data[base + offsets[-1]:start + size]))
            require(len(candidates) == 1)
    require(len(candidates) == 1)
    return candidates[0]


def read_row(fields, pool, offset):
    tag, cursor = uint(pool, offset)
    require(tag & 127 == 22)
    columns, schema = uint(pool, tag >> 7)
    optional, schema = uint(pool, schema)
    require(optional <= columns <= 128)
    width = (optional + 7) // 8
    require(cursor + width <= len(pool))
    present = int.from_bytes(pool[cursor:cursor + width], "little")
    cursor += width
    wanted = {b"id": 1, b"sellItems": 11}
    values = {}
    for i in range(columns):
        name, schema = uint(pool, schema)
        kind, schema = uint(pool, schema)
        require(name < len(fields))
        if i < optional and not present & (1 << i):
            continue
        key = fields[name]
        if kind in (18, 34):
            require(key not in wanted)
            cursor += 4 if kind == 18 else 8
        else:
            require(kind in (1, 3, 5, 11, 17))
            value, cursor = uint(pool, cursor)
            if key in wanted:
                require(key not in values and kind == wanted[key])
                values[key] = value
    require(cursor <= len(pool) and values.keys() == wanted.keys())
    address = values[b"sellItems"]
    # Reject a different reward structure, multiple currencies or missing prices.
    require(pool[address:address + 4] == bytes((118, 1, 1, 1)))
    currency, pos = uint(pool, address + 4)
    price, _ = uint(pool, pos)
    require(currency == 2500017 and 0 < price <= 999999)
    return values[b"id"], price


def payouts(data):
    fields, pool = table_payload(data)
    index = u32(pool, 0)
    require(pool[index:index + 3] == bytes((118, 1, 11)))
    length, directory = uint(pool, index + 3)
    require(0 < length <= 1024 and directory + length * 8 <= len(pool))
    result = {}
    for n in range(length):
        pointer = u32(pool, directory + n * 8 + 4)
        key, pos = uint(pool, pointer)
        row, _ = uint(pool, pos)
        require(5800000 <= key < 5810000 and str(key) not in result)
        item, amount = read_row(fields, pool, row)
        require(key == item)
        result[str(key)] = amount
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("table", type=Path, help="Local ClanFishData table file")
    parser.add_argument("output", type=Path, help="New, private rates.json outside the repo")
    parser.add_argument("--weekly-cap", type=int, help="Optional local guard, independent of hand-ins")
    parser.add_argument("--week", type=int, help="Optional nonnegative offline period")
    args = parser.parse_args()
    if args.week is not None and args.week < 0:
        parser.error("week must be nonnegative")
    if args.weekly_cap is not None and args.weekly_cap <= 0:
        parser.error("weekly cap must be positive")
    if args.output.resolve().is_relative_to(Path(__file__).resolve().parents[1]):
        parser.error("keep rates outside this checkout")
    try:
        with args.table.open("rb") as source:
            policy = {"payouts": payouts(source.read(MAX_FILE + 1))}
        if args.week is not None:
            policy["week"] = args.week
        if args.weekly_cap is not None:
            policy["weekly_cap"] = args.weekly_cap
        with args.output.open("x", encoding="utf-8") as output:
            json.dump(policy, output, sort_keys=True, indent=2)
            output.write("\n")
    except (OSError, ValueError) as exc:
        parser.error(str(exc))
    print(f"Verified {len(policy['payouts'])} numeric fish prices.")


if __name__ == "__main__":
    main()
