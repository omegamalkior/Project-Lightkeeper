"""Long messages of a recording that are in several files (tools/recording.py), without a real recording: python -I tools/test_recording.py"""
import os
import struct
import sys
import tempfile

sys.path.append(os.path.dirname(os.path.abspath(__file__)))  # last: tools/dis.py is not the dis of Python
import recording

failed = 0


def same(what, got, want):
    global failed
    failed += got != want
    print("ok  " if got == want else "FAIL", what)


def message(number, size):
    return struct.pack("<IH", size + 2, number) + bytes(255 for _ in range(size))


def read(**parts):
    """What the reader makes of these files: {number: content}."""
    with tempfile.TemporaryDirectory() as folder:
        for name, data in parts.items():
            with open(os.path.join(folder, f"{name[1:]}.bin"), "wb") as f:
                f.write(data)
        return {number: data for number, _, data in recording.files(folder)}


long, short, other = message(12, 1000), message(10, 20), message(16, 5)
same("whole messages stay as they are", read(_0001_s2c=short + other, _0002_c2s=other), {1: short + other, 2: other})
same("pieces are put together", read(_0001_s2c=long[:400], _0002_s2c=long[400:800], _0003_s2c=long[800:], _0004_s2c=short), {1: long, 4: short})
same("with the other direction in between", read(_0001_s2c=long[:400], _0002_c2s=other, _0003_s2c=long[400:]), {1: long, 2: other})
same("and more behind them", read(_0001_s2c=short + long[:400], _0002_s2c=long[400:] + other), {1: short + long + other})
same("an end that is not there", read(_0001_s2c=short, _0002_s2c=long[:400]), {1: short, 2: long[:400]})
same("no messages at all", read(_0001_s2c=b"\xff" * 50, _0002_s2c=short), {1: b"\xff" * 50, 2: short})
print("all right" if not failed else f"{failed} failed")
sys.exit(bool(failed))
