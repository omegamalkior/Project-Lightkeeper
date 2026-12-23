"""Validate the read-only price importer with tiny, invented numeric tables."""
import importlib.util
from pathlib import Path
import struct
import unittest


path = Path(__file__).resolve().parents[2] / "tools" / "fishing_rates.py"
spec = importlib.util.spec_from_file_location("fishing_rates", path)
reader = importlib.util.module_from_spec(spec)
spec.loader.exec_module(reader)


def u32(n):
    return struct.pack("<I", n)


def number(n):
    data = bytearray()
    while n >= 128:
        data.append((n & 127) | 128)
        n >>= 7
    data.append(n)
    return bytes(data)


def fixture(key=5800998, item=5800998, price=7, currency=2500017, reward_count=1):
    # Small synthetic pool with one absent optional field and one record.
    fields = b"".join(u32(x) for x in (3, 0, 1, 3, 12)) + b"xidsellItems"
    pool = bytearray(4)
    schema = len(pool)
    pool += bytes((3, 1, 0, 18, 1, 1, 2, 11))
    reward = len(pool)
    pool += bytes((118, 1, 1, reward_count)) + number(currency) + number(price)
    row = len(pool)
    pool += number((schema << 7) | 22) + bytes((0,)) + number(item) + number(reward)
    link = len(pool)
    pool += number(key) + number(row)
    pool[:4] = u32(len(pool))
    pool += bytes((118, 1, 11, 1)) + u32(0) + u32(link)
    payload = fields + pool
    return b"test-only-s" + u32(len(payload)) + payload


class PriceImportTests(unittest.TestCase):
    def test_item_price(self):
        self.assertEqual(reader.payouts(fixture()), {"5800998": 7})

    def test_mixed_identity_currency_or_structure_rejected(self):
        for data in (fixture(key=5800997), fixture(price=0), fixture(currency=1),
                     fixture(reward_count=2), fixture(key=1, item=1), fixture() + fixture(),
                     fixture(price=1000000), b"not a table"):
            with self.assertRaises(ValueError):
                reader.payouts(data)

    def test_bad_offsets_and_truncation_rejected(self):
        full = fixture()
        for i in range(len(full)):
            with self.assertRaises(ValueError):
                reader.payouts(full[:i])
        with self.assertRaises(ValueError):
            reader.payouts(full[:-4] + u32(9999999))
        with self.assertRaises(ValueError):
            reader.uint(b"\x80" * 12, 0)

    def test_truncated_optional_bitmask_rejected(self):
        # Row with 1 optional column whose bitmask byte lies past the end of the pool.
        fields = b"".join(u32(x) for x in (2, 0, 2, 11)) + b"idsellItems"
        pool = bytearray(4)
        schema = len(pool)
        pool += bytes((2, 1, 0, 1, 1, 11))
        row = len(pool)
        pool += number((schema << 7) | 22)
        with self.assertRaises(ValueError):
            reader.read_row([b"id", b"sellItems"], bytes(pool), row)
