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
- `starved` counts the times the device ran out of sound that the game should have delivered. This is audible.
- `opened` counts the opened devices: more than 1 means that the default device changed or was lost.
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

These numbers are from the `waveOut` backend, which WASAPI replaced on 2026-12-24.

## The way to Windows: WASAPI

`audio_sl.c` is the OpenSL ES side (the queue of buffers, play states, the game's callback), `audio_out.c` the
Windows side: a shared-mode, event-driven WASAPI stream. Windows signals each period (10 ms), the thread of the
player fills what is free in the device buffer, and Windows converts the format to that of its mixer.

- The refill callback comes when the device has taken a buffer completely, not when it has been played. The
  difference is at most the device buffer (22 ms at 48 kHz on the PC where this was written).
- When another device becomes the default, or the current one disappears, the player opens the new default and goes
  on with the next sample of the queue. What the old device still held is lost.
- Without a device the buffers are consumed in real time, silently, and the player looks for a device every second.
  Before, it stayed silent until the game was restarted, and a removed device that kept its buffers without
  reporting an error would have stopped the game's mixer. The thread now looks at the device at least every 100 ms.
- A device that fails right after it was opened is tried again after a second, not in a loop.
- Only the player's thread uses the device. It runs with the "Audio" priority of Windows (MMCSS).

The sound of the videos (`video_player.c`) still goes to `waveOut`.

## Tests

`loader/tests/audio_test.c` runs the player against a pretended device: real-time pace, every sample once and in
order, pause, stop, another default device, no device, a device that always fails. It makes no sound and needs no
game files:

```powershell
clang loader/tests/audio_test.c -lole32 -o build/audio_test.exe
.\build\audio_test.exe
```

`drloader --test-audio` plays a tone on the real device.

In the game (client 1.3.61482375 with the emulator, 2026-12-24): 75 seconds of sound up to and in Haven, 3519 buffers,
`starved=0`, `empty=0`, one device opened. It sounds right to the ear.

Not tested yet: a real change of device while the game plays, and how the delay compares with `waveOut`.
