# Checking login video failures

The launcher can look up the movie, call the player, then continue to the
updater even when no video reaches a display surface. Track those observations
separately. A changing game window also includes ordinary UI draws.

## Inspect a local run

Use the log from one completed loader run. Keep the original log private.
The reader accepts the original bytes and Windows text exports marked as
UTF-8 or UTF-16. It prints fixed field names and counts. Unmarked files
are read as bytes. It does not guess an encoding.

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

### Interpreting the current player

When the loader reports player activity, a `player` object includes the
counters observed in this log. Missing counters mean no matching line was
seen. A frame report with zero callbacks is recorded explicitly.

| Player counters | What they measure |
| --- | --- |
| `requests_intro`, `requests_loop`, `requests_other` | Playback requests grouped by path. No path is printed. |
| `prepare_notice`, `open_notice`, `buffer_notice` | Notifications sent before the playback attempt. These cannot establish a successful open or a buffered frame. |
| `media_format`, `sound_format` | Reports of dimensions and duration, or of an audio format. |
| `frame_reports`, `frame_callbacks`, `late_frames` | Summary lines, total frame callbacks and pictures dropped for lateness. Only a display observation can confirm presentation. |
| `stopped_by_game` | Summaries marked as stopped. The reason for the stop is unknown. A late frame does not count as a user skip. |
| `read_failed`, `decoder_unavailable`, `decode_failed`, `decode_stopped` | Input read failures, missing decoder support, format failures and interruptions during decode. |
| `no_sound_track`, `no_sound_output` | Missing audio tracks and unavailable audio output are separate observations. |
| `player_unavailable`, `play_thread_failed` | Missing player functions and failure to start a playback worker. |
| `not_played` | Explicit failures without a path. These stay separate from the older per-path totals. |

A single-play request can issue a completion notification even after an
input or decoder failure. Both notification formats count toward the
top-level `completion_notice`. The older placeholder can also notify without
decoding. Never assign a pathless outcome or notification to the nearest
request by time alone. A frame summary does not establish control return
or saved progress.

These are message counts. Log level and repetition limits affect which calls
are visible. Method lookup, the final method summary and the stdio echo are
excluded. Exit zero means the log was read. The script always reports
`video_presentation` as `unverified`, including on an empty log.

## What to test next

Two historical runs on a loader without the player showed an intro open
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

## Check an explicit event sequence

Use `--events` with one JSON object per line for one attempt. This is a
separate diagnostic format. The loader log above does not produce these
records. For a synthetic example, save the following as `trace.jsonl`.

```jsonl
{"run":1,"event":"start","ms":100,"captions_ms":[15]}
{"run":1,"event":"frame","ms":102,"pts_ms":0}
{"run":1,"event":"frame","ms":112,"pts_ms":10}
{"run":1,"event":"caption","ms":115,"cue":0}
{"run":1,"event":"complete","ms":130}
{"run":1,"event":"return","ms":140}
```

```powershell
python -I -B tools/playback_check.py --events trace.jsonl
```

Use a constant integer `run` and a nondecreasing observation clock `ms`.
All numbers are nonnegative integers. Use only timing and event fields.
Keep filenames, account information, caption text and source logs out.

- `trigger`, `file` and `notice` do not establish a start or a finish. A
  `start` opens the attempt. A natural `complete` requires at least two
  increasing presentation timestamps (`frame` with `pts_ms`).
- `caption` identifies a zero-based `cue` in the start's optional
  `captions_ms` list. Each target is an offset from start. The report
  counts early and late onsets and shows the largest absolute difference.
  An absent or null plan leaves coverage unknown. An empty plan specifies
  no cues.
- The first `complete` or `skip` ends the attempt. Repeats and conflicts
  are errors. A skip can precede the first frame. For a skip, only captions
  due strictly before it are required. A natural finish requires all cues.
- Record `return` separately when control resumes. Inserting a second
  `complete` at 131 ms in the example flags `duplicate_terminal`. Removing
  the return leaves the sequence incomplete. Moving the caption to 124 ms
  reports a 9 ms delay.

Exit 0 means consistent event order and required observations. Exit 1
means incomplete or inconsistent evidence, or a file read error. Exit 2
means invalid input such as repeated fields, non-finite number tokens or
mixed attempts. Required fields are checked even outside the valid event
order. Timing differences are measurements with no assumed tolerance.
This check cannot establish display output, sound, synchronization or
saved progress.
`video_presentation` remains `unverified` even for a consistent sequence.

## Local update checks before a story test

On the branch with installed-record support, the offline launcher can read
two installed records through the normal read-only file lookup.
It accepts just the in-memory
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
