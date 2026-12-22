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
