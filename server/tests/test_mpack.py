"""Offline format checks. No server, game, or saved data is required."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import mpack


class FormatTests(unittest.TestCase):
    def test_wire_values(self):
        for value, wire in [
            (None, "c0"), (False, "c2"), (True, "c3"), (-33, "d0df"),
            (-32, "e0"), (127, "7f"), (128, "cc80"), (256, "cd0100"),
            (65536, "ce00010000"), (2**32, "cf0000000100000000"),
            (-2**63, "d38000000000000000"), (1.5, "cb3ff8000000000000"),
            ("☃", "a3e29883"), (b"abc", "c403616263"),
            ({"x": [1, None]}, "81a1789201c0"),
        ]:
            with self.subTest(wire=wire):
                raw = bytes.fromhex(wire)
                self.assertEqual(mpack.pack(value), raw)
                decoded = mpack.unpack(raw)
                self.assertIs(type(decoded), type(value))
                self.assertEqual(decoded, value)

    def test_length_boundaries_and_stream(self):
        values = []
        for size in (0, 15, 16, 31, 32, 255, 256, 65535, 65536):
            values.extend(["a" * size, b"b" * size, [0] * size])
        self.assertEqual(mpack.unpack_all(b"".join(map(mpack.pack, values))), values)


if __name__ == "__main__":
    unittest.main()
