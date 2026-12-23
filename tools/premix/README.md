# Isolated voice meter

This standalone C17 probe measures signal on one identified source before mixing.
It is not installed in the game or loader. OpenSL buffer submission sees a shared
mix and cannot identify a specific sound. A source callback providing independent
event, playing and voice identifiers is required for real measurements.

## Silent check

From the repository root on Windows with Python 3 and clang (LLVM-MinGW) on PATH,
run `python -I tools/premix/test.py`. The test builds a temporary DLL, feeds
synthetic float samples and removes the DLL. It checks mismatched identities,
delayed notifications, duplicate finishes and incomplete cues with nonzero
samples. It needs no game files, audio libraries or sound device.

## Callback contract

1. In a diagnostic build with a source-level callback, include `lk_premix.h`.
   Assign a fresh nonzero generation when posting an event. After the event
   succeeds and a voice is assigned, call `lk_begin` for that voice. Use
   separate storage per voice and retain the generation with the instance.
2. Before summing, call `lk_observe` with identifiers independently obtained
   from that source block, its float samples and valid sample count. A shared
   bus or IDs copied from the probe cannot establish attribution. Pass only
   valid samples, with one call per plane for planar audio. Avoid fast math.
3. Call `lk_finish(&probe, observed_id, reason)` with the identity retained
   by the notifying instance. Use `LK_COMPLETE` only for confirmed completion.
   Pass `LK_TIMEOUT` when a deadline expires, `LK_DROP` for a discarded cue
   or `LK_CANCEL` for cancellation. Keep calls serialized on the render thread.
   Hand results to another thread before formatting or logging.
   Store only identifiers, counts, peak, energy and result. No samples are kept.

An unmatched or duplicate finish returns `LK_UNKNOWN`. A stale notification
leaves the current measurement active. A matching timeout, drop or cancellation
returns `LK_TIMED_OUT`, `LK_DROPPED` or `LK_CANCELLED`, even if samples arrived.
An unspecified or invalid reason closes the measurement with `LK_BAD_DATA`.
Exclude all of these from completed measurements. The older `lk_end` helper
assumes synchronous success and cannot validate the origin of a callback.

An empty window means no matching block arrived. A zero window means matched
samples were silent. A signal means at least one nonzero sample, including
possible noise. Compare mean square (squares divided by samples) with a matched
idle control. A signal cannot establish audibility after routing and gain.

For music, meter the playing segment across a state change. For a weapon,
separate the shot from impacts and the stop action. For steps, correlate the
contact and ground material with the assigned voice. For dialogue, verify the
selected language and clip independently of subtitle timing. The probe cannot
infer those bindings from a bank name.
