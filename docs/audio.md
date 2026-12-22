# Checking Wwise playback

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

## Verifying the queue without sound

Pass `--silent-audio` to run the mixer without opening a Windows audio device.
The player paces completions using the submitted lengths even when no driver
headers exist. Both argument orders work with `--test-audio`.

Clear collects finished buffers before discarding pending data. Discarded
buffers contribute neither elapsed playback time nor refill callbacks.
The completion index counts buffers independently of the ring slot and resets
on Clear. A paused clear or a stop also resets the playback position.

Run the queue accounting and failure tests together. The failure test also
checks position and index after switching to silent playback and verifies that
clearing a paused queue removes pending deadlines.

```powershell
clang -std=c17 loader/tests/audio_queue_test.c -o build/audio_queue_test.exe
.\build\audio_queue_test.exe
clang -std=c17 loader/tests/audio_failure.c -lwinmm -o build/audio_failure.exe
.\build\audio_failure.exe
```
