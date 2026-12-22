"""Build an isolated Windows loader with no waveOut imports and test its real CLI. -AA"""

import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile


# Compile the production player and self-test. An attempt to open a device
# exits with a unique status, even on machines that have no audio hardware.
GUARD = r"""
#include <windows.h>
#include <mmsystem.h>
#include <stdio.h>
#include <stdlib.h>
static MMRESULT device_requested(void) {
    fputs("mock waveOutOpen\n", stderr);
    exit(86);
}
static MMRESULT unexpected_device_call(void) {
    exit(87);
}
#define waveOutOpen(...) device_requested()
#define waveOutClose(...) unexpected_device_call()
#define waveOutPause(...) unexpected_device_call()
#define waveOutPrepareHeader(...) unexpected_device_call()
#define waveOutReset(...) unexpected_device_call()
#define waveOutRestart(...) unexpected_device_call()
#define waveOutUnprepareHeader(...) unexpected_device_call()
#define waveOutWrite(...) unexpected_device_call()
"""


def execute(args, cwd, timeout=180):
    return subprocess.run(args, cwd=cwd, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, errors="replace", timeout=timeout,
                          creationflags=subprocess.CREATE_NO_WINDOW)


def build(loader, scratch, clang):
    guard = scratch / "no_device.h"
    guard.write_text(GUARD, encoding="ascii")
    hook = scratch / "test.cmake"
    hook.write_text('set_property(SOURCE src/audio_sl.c APPEND PROPERTY COMPILE_OPTIONS '
                    '"-include" "${CMAKE_CURRENT_LIST_DIR}/no_device.h")\n', encoding="ascii")
    for args in (["cmake", "-S", loader, "-B", scratch, "-G", "Ninja",
                  f"-DCMAKE_C_COMPILER={clang}", f"-DCMAKE_ASM_COMPILER={clang}",
                  f"-DCMAKE_PROJECT_INCLUDE={hook.as_posix()}"],
                 ["cmake", "--build", scratch, "--target", "drloader"]):
        step = execute(args, scratch)
        if step.returncode:
            raise RuntimeError(step.stdout)
    exe = scratch / "drloader.exe"
    imports = execute([clang.with_name("llvm-readobj.exe"), "--coff-imports", exe], scratch)
    if imports.returncode or "Import {" not in imports.stdout or "waveOut" in imports.stdout:
        raise RuntimeError("Cannot confirm that the test loader excludes waveOut imports")
    if b"mock waveOutOpen" not in exe.read_bytes():
        raise RuntimeError("The audio device guard was not linked")
    return exe


def test(exe, cwd):
    failures = 0
    cases = [
        (["--test-audio"], 86),
        (["--test-audio", "--silent-audio"], 0),
        (["--silent-audio", "--test-audio"], 0),
        (["--test-audio", "--invalid-option"], 2),
        (["--test-audio", "--width"], 2),
        (["--test-audio", "--width", "--silent-audio"], 2),
        (["--test-audio", "--height", "--silent-audio"], 2),
        (["--test-audio", "--run-seconds", "--silent-audio"], 2),
        (["--test-audio", "--log-level", "--silent-audio"], 2),
        (["--test-audio", "--width", "--silent-mix-stats"], 2),
        (["--test-audio", "--width", "--invalid-option"], 2),
        (["--test-audio", "--silent-audio", "--width", "1280"], 0),
        (["--silent-audio"], 2),
    ]
    for args, expected in cases:
        run = execute([exe, *args], cwd, 15)
        output = run.stdout
        ok = run.returncode == expected and ("mock waveOutOpen" in output) == (expected == 86)
        if expected == 0:
            ok = ok and "(no device)" in output and "silently processing" in output and bool(re.search(
                r"(?m)^\s*\d+\.\d+ I .*audio test: OK,", output))
        if expected == 2:
            ok = ok and "audio test:" not in output
        print("PASS" if ok else "FAIL", *args, f"exit {run.returncode}, expected {expected}")
        if not ok:
            print(output[-500:])
            failures += 1
    return int(bool(failures))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default=os.environ.get("CC", "clang"))
    args = parser.parse_args()
    clang = shutil.which(args.cc)
    if not clang:
        parser.error("Clang is required")
    loader = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(prefix="audio-startup-", dir=Path.cwd()) as directory:
        scratch = Path(directory)
        return test(build(loader, scratch, Path(clang).resolve()), scratch)


if __name__ == "__main__":
    raise SystemExit(main())
