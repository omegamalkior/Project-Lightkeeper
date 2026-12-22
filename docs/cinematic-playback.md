# Checking login video failures

The launcher can look up the movie, call the player, then continue to the
updater even when no video reaches a display surface. Track those observations
separately. A changing game window also includes ordinary UI draws.

## Inspect a local run

Use the log from one completed loader run. Keep the original log private.
The script reads it locally and prints fixed field names and counts.

```powershell
python -I -B tools/playback_check.py runtime/drloader.log
```

| Counter | Evidence | Limit |
| --- | --- | --- |
| `stat_failed` | A logged file probe failed for the intro or loop. | A probe can precede a successful fallback. |
| `open_enoent` | A logged open of that path returned file not found. | This covers the attempted path only. |
| `unhandled_start` | The loader warned that the local-video start method had no implementation. | The method did not provide playback on that call. |
| `unclassified_unhandled_start` | A start warning lacked a recognized login path in the first argument. | The target may be unrelated or truncated. |
| `not_played` | The loader explicitly reported a file as unplayed. | The path groups are `intro`, `loop` and `other`. An unknown path does not identify a story clip. |
| `completion_notice` | The loader logged its completion notification. | The log contains no clip identifier or proof of delivery. |
| `notify_unavailable` | The notification entry point was missing. | This is a registration warning. |
| `report_thread_failed` | The completion worker could not start. | Check for a waiting client separately. |

A loader with the CCLive placeholder can report completion for a single
play without decoding a frame. A loop can remain on a still background.
A notice can also appear without its start in a filtered log. Never match
it to the nearest start by time alone. Keep the older unhandled JNI counts
separate from the explicit unplayed-file counts.

These are message counts. Log level and repetition limits affect which calls
are visible. Method lookup, the final method summary and the stdio echo are
excluded. Exit zero means the log was read. The script always reports
`video_presentation` as `unverified`, including on an empty log.

## What to test next

Two isolated offline runs on one local setup each showed an intro open
failure and an unhandled start. The loop was probed. Neither run showed a
loop start. The updater later failed without receiving data. The sequence
does not establish that the movie caused the update failure.

1. Check the selected package and media source. Verify an actual successful
   open and report a missing file separately from an unsupported player.
2. For a playable clip, record the first video dimensions and consecutive
   presentation timestamps at the target surface. Count skipped, failed and
   finished outcomes separately. A completion callback can advance the
   launcher without presenting any video.
3. Exercise a story timeline separately. Correlate its trigger and selected
   clip with the receiving surface before assuming it uses the login player.
   For an engine-only sequence, check shot changes and the scene clock.
4. Compare audio and caption timestamps against that clock across pauses
   and jumps. Check the last authored cue, natural completion, early exit,
   restored controls and one progress update. A preview end can precede
   later cues.

## Regression tests

These tests use synthetic byte strings only and require no game installation.

```powershell
python -I -B -m unittest discover -s tools -p test_playback_check.py
```

## Local update checks before a story test

With `--server` omitted, the launcher now reads two installed records through
the loader's normal read-only file lookup. It accepts just the in-memory
requests for `patchmd5_android64_emulator.txt` and
`hotfix_login_middle_file.txt` in the emulator's global update list. The game
receives the original bytes and performs its own checks. The loader leaves
other URLs, disk transfers and configured emulator requests on the existing
path. Missing, empty, unreadable or oversized records (over 1 MiB) cannot
report a successful local read.

Use a fresh writable overlay and a matching package, native libraries and
installed patch set. On loaders that reopen the virtual package by name,
check that the virtual package and `--apk` resolve to the same file. If the
dump contains a different build, map the package directory in the test
profile's `vfs.ini` with a disposable writable upper directory and the
matching package directory as the read-only lower layer.

On a matched 1.3 installation, loading only the first record left error 1030.
Loading both reached the title with networking disabled. The test used silent
audio support and a separate writable profile. The selector remained empty.
A login player start was still unhandled. No story timeline was observed.
A repeated cache initialization loop and an empty selector require separate
checks.

### Test the file lookup

Run from the repository root in a Windows developer shell. The test uses
synthetic files only.

```powershell
cl /nologo /std:c17 /W4 /WX /D_CRT_SECURE_NO_WARNINGS loader/tests/installed_manifest_test.c
.\installed_manifest_test.exe
```
