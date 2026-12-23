# Checking Wwise playback

## Silent startup and self-test

Use `--silent-audio` to run the mixer without opening a Windows sound device.
The self-test accepts the flag in either order. It parses the full command
line before starting playback and initializes the log clock without a data folder.
An invalid option exits with status 2 before the self-test starts.
If a flag such as `--width` lacks a value, a following `--silent-audio`
cannot serve as that value. The command exits before opening a device.
Prefix a relative filename beginning with two hyphens with `.\` to
distinguish it from a flag.

```console
drloader --test-audio --silent-audio
drloader --silent-audio --test-audio
```

Run the regression from the repository root on Windows with Python 3,
CMake, Ninja, the loader build dependencies and LLVM including `llvm-readobj`.
Use `--cc` to choose the same Clang executable as the loader build.

```console
python -I -B loader/tests/audio_startup.py --cc clang
```

The test builds a disposable loader with a mock sound device. It checks
the import table before running. A request to open the device exits with
status 86 in this build. Both silent orders must complete the self-test
without that request. This verifies startup and callback progress only.
It provides no evidence about a specific game scene or audible output. -AA

The movie player normally opens its own output device. In silent mode it
skips the audio thread while continuing to decode and deliver pictures.
The startup check includes the fullscreen and touch-key options. It
exercises argument handling without opening a window or generating input.

To check the separate movie path, install FFmpeg with libx264 and AAC on
the build machine and use a Windows installation with Media Foundation.

~~~console
python -I -B loader/tests/audio_startup.py --cc clang --video
~~~

The additional test generates a half-second black clip with a silent track.
The test build has no waveOut imports. Normal mode must request the fake
device once, silent mode must make no request, and both must deliver frames.
No game or user media files are needed. -A

## Reading the counters

Use `--log-level 3` and look for `audio stats` in the local loader log. Each OpenSL ES player
reports roughly every five seconds. The diagnostics store counts and a peak value, no audio.

- `submitted` counts buffers accepted by the loader. `completed` counts drained buffers outside
  resets. `queued` is the current queue depth. Check for the no-device warning first because
  the fallback also drains buffers, without sending sound to Windows.
- `empty` counts transitions to an empty queue during playback before the refill callback.
  A callback can refill immediately, so this counter alone cannot prove audible glitches.
- `errors` counts buffers with a waveOut preparation or write failure.
- `peak16` is the largest absolute signed 16-bit sample since the previous report, from 0 to
  32768. Other formats report -1. All counts except queue depth are cumulative per player.

## Title screen on client 1.0.55905540

The 30-second offline launcher test presented a frame without starting a player. With the local
emulator, Wwise opened a 48 kHz stereo 16-bit PCM player about 13 seconds into a 90-second run.
A scripted tap at 40 seconds started login. The five-second interval containing the tap peaked
at 10339. Gate login remained blocked by issue #1.

All 15 intervals had nonzero peaks. At 88.2 seconds the player had submitted 3519 buffers,
completed 3515 and retained four. The queue never drained completely, Windows reported no
write errors and the silent fallback was inactive. This confirms delivery to waveOut.
Speaker output and sound quality still require a listening test.

## Failed Windows submissions

A rejected waveOutWrite can leave a header without WHDR_DONE. The old drain loop then waited
indefinitely for the queue head, preventing the next mixer callback. A failed prepare also
led to a write attempt. Mocking either failure with 20 ms buffers produced zero callbacks
in 500 ms before the fix.

The first failure now switches just that player to silent playback. The loader resets the
device, attempts to release prepared headers, and tracks queued lengths separately so it
can continue without reusing driver buffers. Both this path and startup without a device
use buffer length and bytes per second to schedule refills. They do not reopen the device.
After the warning, completion counts show mixer progress only. If the driver still owns
buffers at destruction, the loader retains that player's storage to avoid a use-after-free.

Run the isolated test on Windows from the repository root with clang on PATH.

```powershell
clang loader/tests/audio_failure.c -lwinmm -o build/audio_failure.exe
.\build\audio_failure.exe
```

The test injects failed preparation, failed first write and failure with a preceding buffer
in flight. It checks that the player stops submitting to Windows, releases prepared headers
and continues callbacks at approximately the expected rate for 20 ms and 80 ms buffers.
No audio device or game files are needed. Physical device removal remains untested.
If a removed device stops completing queued buffers without reporting a submission error,
the mixer could still stall. No callback would request the next write, so the fallback
would never start. This behavior has not been observed on hardware.
