"""Offline synthetic regression tests for tools/livetable.py. Zero process access or game data. -G"""
from pathlib import Path
import importlib.util
import json
import struct
import subprocess
import sys
import tempfile
import unittest


LIVETABLE_PATH = Path(__file__).resolve().parents[1] / "livetable.py"


def load_livetable():
    spec = importlib.util.spec_from_file_location("livetable", str(LIVETABLE_PATH))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class FakeMemory:
    """In-memory synthetic CPython 3.11 object builder for Reader unit tests."""
    def __init__(self, base=0x100000, size=0x40000):
        self.base = base
        self.buf = bytearray(size)
        self.cursor = 0x100
        self.region_reads = 0
        self.blocked_ranges = set()
        self.type_addrs = {}
        for name in ("str", "int", "bool", "float", "NoneType", "dict", "list", "tuple"):
            self.type_addrs[name] = self._make_type(name)

    def _alloc(self, size):
        self.cursor = (self.cursor + 7) & ~7
        addr = self.base + self.cursor
        self.cursor += size
        return addr

    def _write(self, addr, data):
        off = addr - self.base
        self.buf[off:off + len(data)] = data

    def _make_type(self, name):
        name_addr = self._alloc(len(name) + 1)
        self._write(name_addr, name.encode("latin-1") + b"\0")
        tp = self._alloc(40)
        self._write(tp + 24, struct.pack("<Q", name_addr))
        return tp

    def make_str(self, text):
        raw = text.encode("ascii") + b"\0"
        addr = self._alloc(56 + len(raw))
        self._write(addr + 8, struct.pack("<QQ", self.type_addrs["str"], len(text)))
        self._write(addr + 32, b"\x40")  # ASCII compact
        self._write(addr + 56, raw)
        return addr

    def make_int(self, val, is_bool=False):
        tname = "bool" if is_bool else "int"
        neg = val < 0
        mag = abs(val)
        digits = []
        while mag:
            digits.append(mag & ((1 << 30) - 1))
            mag >>= 30
        addr = self._alloc(24 + 4 * max(len(digits), 1))
        sz = -len(digits) if neg else len(digits)
        self._write(addr + 8, struct.pack("<Qq", self.type_addrs[tname], sz))
        if digits:
            self._write(addr + 24, struct.pack(f"<{len(digits)}I", *digits))
        return addr

    def make_float(self, val):
        addr = self._alloc(24)
        self._write(addr + 8, struct.pack("<Qd", self.type_addrs["float"], val))
        return addr

    def make_dict(self, pairs, log2_size=3, unicode_keys=True, raw_log2=None):
        # PyDictKeysObject: 32-byte header + (1 << log2_size) index table + entries
        stride = 16 if unicode_keys else 24
        idx_bytes = 1 << log2_size
        keys = self._alloc(32 + idx_bytes + len(pairs) * stride)
        head = bytearray(32)
        head[9] = log2_size if raw_log2 is None else raw_log2
        head[10] = 1 if unicode_keys else 0
        struct.pack_into("<Q", head, 24, len(pairs))
        self._write(keys, bytes(head))
        entry_base = keys + 32 + idx_bytes
        for i, (k, v) in enumerate(pairs):
            self._write(entry_base + i * stride + stride - 16, struct.pack("<QQ", k, v))
        d = self._alloc(48)
        self._write(d + 8, struct.pack("<Q", self.type_addrs["dict"]))
        self._write(d + 32, struct.pack("<QQ", keys, 0))
        return d

    def rd(self, addr, n):
        if addr == self.base and n == len(self.buf):
            self.region_reads += 1
        if addr in self.blocked_ranges:
            return None
        off = addr - self.base
        if off < 0 or off + n > len(self.buf):
            return None
        return bytes(self.buf[off:off + n])


class LivetableTests(unittest.TestCase):
    def setUp(self):
        self.mod = load_livetable()

    def test_cli_validation_exits_cleanly_without_traceback(self):
        for args in ([], ["notapid", "mod"], ["123", "mod", "--out"], ["123", "mod", "--levels"], ["123", "mod", "--bogus"]):
            with self.subTest(args=args):
                proc = subprocess.run(
                    [sys.executable, "-I", "-B", str(LIVETABLE_PATH), *args],
                    capture_output=True,
                    text=True,
                )
                self.assertNotEqual(proc.returncode, 0)
                self.assertNotIn("Traceback", proc.stderr)

    def test_write_json_creates_missing_parent_dirs_and_uses_lf(self):
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "nested" / "tables" / "taskData_10001.json"
            self.mod._write_json(str(target), {"StartNodeID": "n1", "NodeData": {}})
            raw = target.read_bytes()
            self.assertNotIn(b"\r\n", raw)
            self.assertTrue(raw.endswith(b"\n"))
            self.assertEqual(json.loads(raw.decode("utf-8")), {"StartNodeID": "n1", "NodeData": {}})

    def test_safe_filename_blocks_traversal_and_invalid_windows_chars(self):
        self.assertTrue(self.mod._safe_filename("RedSea_Human_Battle"))
        self.assertTrue(self.mod._safe_filename("PQ-C0-01.v2"))
        for bad in ("", ".", "..", "<non-ASCII text>", "../escape", r"sub\dir", "bad:name", "a*b"):
            with self.subTest(bad=bad):
                self.assertFalse(self.mod._safe_filename(bad))

    def test_value_handles_unreadable_int_bool_float_and_bad_dict_shift(self):
        mem = FakeMemory()
        i_addr = mem.make_int(42)
        f_addr = mem.make_float(3.5)
        b_addr = mem.make_int(1, is_bool=True)
        # Corrupt dict keys object with head[9] = 100 (would OverflowError without guard)
        bad_dict = mem.make_dict([], raw_log2=100)
        reader = self.mod.Reader(mem.rd, [(mem.base, len(mem.buf))])

        self.assertEqual(reader.value(i_addr), 42)
        self.assertEqual(reader.value(f_addr), 3.5)
        self.assertIs(reader.value(b_addr), True)
        self.assertEqual(reader.value(bad_dict), {})

        # Simulate transient ReadProcessMemory failure on value payloads
        mem.blocked_ranges.update({i_addr + 16, f_addr + 16, b_addr + 24})
        self.assertEqual(reader.value(i_addr), "<int>")
        self.assertEqual(reader.value(f_addr), "<float>")
        self.assertEqual(reader.value(b_addr), "<bool>")

    def test_extract_module_uses_single_pointer_pass_across_multiple_name_copies(self):
        mem = FakeMemory()
        mod_name = "Universal.UData.TaskFlowData.taskData_10001"
        # Create 5 duplicate string objects in memory; only the 5th is bound to a real module dict
        dups = [mem.make_str(mod_name) for _ in range(5)]
        k_name = mem.make_str("__name__")
        k_start = mem.make_str("StartNodeID")
        v_start = mem.make_str("node_0")
        k_count = mem.make_str("Count")
        v_count = mem.make_int(7)
        # Layout consecutive (key, val) slots for module globals
        table = mem._alloc(16 * 4)
        mem._write(table, struct.pack("<QQQQQQQQ", k_name, dups[-1], k_start, v_start, k_count, v_count, 0, 0))

        reader = self.mod.Reader(mem.rd, [(mem.base, len(mem.buf))])
        found = reader.extract(mod_name)
        self.assertIsNotNone(found)
        kind, data, _ = found
        self.assertEqual(kind, "module")
        self.assertEqual(data, {"StartNodeID": "node_0", "Count": 7})
        # Exactly 2 full-region reads total: 1 string scan + 1 combined pointer scan (not 1 + 5 = 6)
        self.assertEqual(mem.region_reads, 2)


if __name__ == "__main__":
    unittest.main()
