# Separating server selection from audio activity

## Client 1.3.61482375 on Windows

The offline client recognized its installed patch with the matching package
and original Vulkan driver record. The launcher then logged `start-gameplay`
before the title screen. That log line alone cannot establish world entry.

| Local response to the directory request | Observed result |
| --- | --- |
| Missing file, HTTP 404 | The picker had no rows. A later request also returned 404 before the client showed 10050. |
| HTTP 200 with an empty JSON object | The picker still had no rows after two responses. |

The client uses the same visible acquisition message for a failed HTTP
request and a response parsing failure. The observations above do not tell
us the required wire format or establish which failure maps to 10050.
The SDK's domain list has version and expiry metadata. Its presence does
not demonstrate that the game has a selectable world.

For an offline reproduction, keep package and content versions fixed. Use
separate disposable runtime directories. The local server looks for
`/viper.txt` in the host's directory under `runtime/server_content`.
The patch-directory fallback only applies to paths beginning with
`/pl/Global_`. Check the file size as well as HTTP status. A zero-byte
file can return 200. A successful test requires a visible row, a selection
that persists on return to the title and a rendered world after Start.

## Measuring a scene

1. Use the existing local test launcher with `--silent-audio --log-level 3`
   and at least two `--capture-at` points. Allow time for the scene to load.
2. Inspect the captured frames locally. Choose two actual frame numbers
   enclosing a stable scene and check intermediate captures for transitions.
   Scheduled times can drift under load.
3. Run the following from the repository root, substituting the log and
   the two frame numbers from the same run.

```console
python tools/audio_window.py drloader.log 1733 2552
python -I -B tools/tests/test_audio_window.py
```

The tool sums counter differences per player and takes the largest reported
PCM16 peak. It skips the first report per player because that interval can
straddle the opening capture. A null peak means no usable PCM16 reading.
Exit status 2 indicates an invalid window or insufficient evidence. The
tool reports counters only and cannot identify a scene from audio.

In the blocked title test above, ten complete intervals between captures
contained 1,891 completions and a peak of 8,586. There were no empty
transitions or write errors. Silent playback drains buffers without opening
an output device. This result establishes mixer activity only. Repeat in
Haven before drawing conclusions about gameplay or spatial audio.

Offline verification by Astra, 22 December 2026. -AA
