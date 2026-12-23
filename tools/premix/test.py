"""Run an offline C17 probe test on Windows with Python 3 and clang."""
import ctypes
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import _ctypes


def main():
    root = Path(__file__).resolve().parent
    compiler = shutil.which("clang")
    if not compiler or os.name != "nt":
        raise SystemExit("Requires Windows and clang on PATH")
    with tempfile.TemporaryDirectory(dir=root) as folder:
        dll = Path(folder) / "probe_test.dll"
        subprocess.run(
            [compiler, "-std=c17", "-Wall", "-Wextra", "-Werror", "-shared",
             "-O2", str(root / "premix_test.c"), "-o", str(dll)],
            cwd=folder, env=dict(os.environ, TMP=folder, TEMP=folder),
            creationflags=subprocess.CREATE_NO_WINDOW, check=True,
        )
        lib = ctypes.CDLL(str(dll))
        try:
            lib.check_voice.argtypes = [ctypes.c_uint32]
            lib.check_voice.restype = ctypes.c_int
            for event in (1, 2, 3, 4, 0xFFFFFFFF):
                line = lib.check_voice(event)
                if line:
                    raise RuntimeError(f"Event {event} failed at C line {line}")
        finally:
            _ctypes.FreeLibrary(lib._handle)
    print("Synthetic pre-mix checks passed")


if __name__ == "__main__":
    main()
