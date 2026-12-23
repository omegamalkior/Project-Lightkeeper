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
#ifdef TEST_VIDEO_OUTPUT
    extern volatile LONG test_video_opens;
    InterlockedIncrement(&test_video_opens);
    fputs("fake video output\n", stderr);
    return MMSYSERR_NODRIVER;
#else
    fputs("mock waveOutOpen\n", stderr);
    exit(86);
#endif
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
#define waveOutSetVolume(...) unexpected_device_call()
#define waveOutUnprepareHeader(...) unexpected_device_call()
#define waveOutWrite(...) unexpected_device_call()
"""


def execute(args, cwd, timeout=180):
    return subprocess.run(args, cwd=cwd, stdin=subprocess.DEVNULL,
                          stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                          text=True, errors="replace", timeout=timeout,
                          creationflags=subprocess.CREATE_NO_WINDOW)


def check_backend(exe, clang, scratch, marker):
    imports = execute([clang.with_name("llvm-readobj.exe"), "--coff-imports", exe], scratch)
    if imports.returncode or "Import {" not in imports.stdout or "waveout" in imports.stdout.lower():
        raise RuntimeError("Cannot confirm that the test binary excludes waveOut imports")
    if marker not in exe.read_bytes():
        raise RuntimeError("The audio device guard was not linked")


def build(loader, scratch, clang):
    guard = scratch / "no_device.h"
    guard.write_text(GUARD, encoding="ascii")
    hook = scratch / "test.cmake"
    hook.write_text('set_property(SOURCE src/audio_sl.c src/video_player.c APPEND PROPERTY COMPILE_OPTIONS '
                    '"-include" "${CMAKE_CURRENT_LIST_DIR}/no_device.h")\n', encoding="ascii")
    for args in (["cmake", "-S", loader, "-B", scratch, "-G", "Ninja",
                  f"-DCMAKE_C_COMPILER={clang}", f"-DCMAKE_ASM_COMPILER={clang}",
                  f"-DCMAKE_PROJECT_INCLUDE={hook.as_posix()}"],
                 ["cmake", "--build", scratch, "--target", "drloader"]):
        step = execute(args, scratch)
        if step.returncode:
            raise RuntimeError(step.stdout)
    exe = scratch / "drloader.exe"
    check_backend(exe, clang, scratch, b"mock waveOutOpen")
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
        (["--test-audio", "--width", "--fullscreen"], 2),
        (["--test-audio", "--height", "--touch-keys"], 2),
        (["--test-audio", "--width", "--fullscreen", "--silent-audio"], 2),
        (["--test-audio", "--height", "--touch-keys", "--silent-audio"], 2),
        (["--test-audio", "--fullscreen", "--touch-keys", "--width", "1280",
          "--height", "720", "--silent-audio"], 0),
        (["--touch-keys", "--fullscreen", "--silent-audio", "--test-audio"], 0),
        (["--fullscreen", "--touch-keys", "--test-audio", "--silent-audio"], 0),
        (["--fullscreen", "--touch-keys"], 2),
        (["--width", "--fullscreen", "--test-audio"], 2),
        (["--height", "--touch-keys", "--test-audio"], 2),
        (["--test-audio", "--language", "--silent-audio"], 2),
        (["--test-audio", "--available-languages", "--silent-audio"], 2),
    ]
    for args, expected in cases:
        run = execute([exe, *args], cwd, 15)
        output = run.stdout
        ok = run.returncode == expected and ("mock waveOutOpen" in output) == (expected == 86)
        if expected == 0:
            ok = ok and "(silent)" in output and "silently processing" in output and bool(re.search(
                r"(?m)^\s*\d+\.\d+ I .*audio test: OK,", output))
        if expected == 2:
            ok = ok and "audio test:" not in output
            ok = ok and all(flag in output for flag in ("--fullscreen", "--touch-keys", "--silent-audio"))
        print("PASS" if ok else "FAIL", *args, f"exit {run.returncode}, expected {expected}")
        if not ok:
            print(output[-500:])
            failures += 1
    return int(bool(failures))


def test_video(loader, scratch, clang, ffmpeg):
    # Decode a local black clip with a silent AAC stream through the real video player.
    # The fake reports no device and counts attempts, so both modes must still draw.
    exe = scratch / "test-video.exe"
    step = execute([clang, "-std=c17", "-O2", "-D_CRT_SECURE_NO_WARNINGS", "-DCOBJMACROS=",
                    "-DTEST_VIDEO_OUTPUT", "-include", scratch / "no_device.h", "-I", loader / "src",
                    loader / "tests/video_silence.c", loader / "src/video_player.c",
                    "-lole32", "-lmfuuid", "-o", exe], scratch)
    if step.returncode:
        raise RuntimeError(step.stdout)
    check_backend(exe, clang, scratch, b"fake video output")
    step = execute([ffmpeg, "-nostdin", "-v", "error", "-f", "lavfi", "-i",
                    "color=c=black:s=64x64:r=10:d=0.5", "-f", "lavfi", "-i",
                    "anullsrc=r=48000:cl=stereo:d=0.5", "-c:v", "libx264", "-pix_fmt",
                    "yuv420p", "-c:a", "aac", "-movflags", "+faststart", "test-video.mp4"], scratch)
    if step.returncode:
        raise RuntimeError(step.stdout)
    for mode in ("normal", "silent"):
        result = execute([exe, mode], scratch, 30)
        if result.returncode:
            raise RuntimeError(result.stdout)
        print("PASS", result.stdout.strip().splitlines()[-1])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cc", default=os.environ.get("CC", "clang"))
    parser.add_argument("--video", action="store_true", help="also test movie audio with FFmpeg and Media Foundation")
    args = parser.parse_args()
    clang = shutil.which(args.cc)
    if not clang:
        parser.error("Clang is required")
    ffmpeg = shutil.which("ffmpeg") if args.video else None
    if args.video and not ffmpeg:
        parser.error("--video requires FFmpeg with libx264 and AAC")
    loader = Path(__file__).resolve().parents[1]
    clang = Path(clang).resolve()
    with tempfile.TemporaryDirectory(prefix="audio-startup-", dir=Path.cwd()) as directory:
        scratch = Path(directory)
        result = test(build(loader, scratch, clang), scratch)
        if ffmpeg:
            test_video(loader, scratch, clang, ffmpeg)
        return result


if __name__ == "__main__":
    raise SystemExit(main())
