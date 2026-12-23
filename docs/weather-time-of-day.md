# Checking weather and time of day offline

A preset can exist without being selected. A timeline can select an environment without
starting precipitation. A clock response can advance while the sky stays fixed. Check
each step separately before changing the loader or emulator.

## Reproduce the cue check

From the repository root, with Python 3 and a local decoded timeline JSON file you
already have, run the following commands. No server, installed game or external packages
are required for the synthetic tests.

```text
python -m unittest tools.test_weather_cues
python -m tools.weather_cues "path/to/local-timeline.json"
```

The second command reads one file. It accepts a tree with `children` and volume-control
tracks identified by `properties._metacls` equal to `TVolumeControl`. It groups the
explicit `volumeID` and `enable` cues by target and sorts them by recorded time. Target
numbers are anonymous and local to that run. Do not compare target numbers across files.

| Result | Interpretation |
| --- | --- |
| Observation | First explicit state for this target, or first after a conflict. Previous state is unknown. |
| Repeat | The same target has the same explicit state again. Check for retriggering during playback. |
| Change | The same target has two consecutive, different explicit states. |
| Conflict | Both states were recorded at the same time. Inspect ordering before drawing conclusions. |

Equal-time duplicates share a count, including repeated cues after a conflict.
The checker ignores disabled tracks, their descendants and disabled frames. It accepts
a boolean `disabled` on the node or frame, or inside its `properties`. If both flags
are present, they must agree. A malformed frame list or inconsistent flag on an
evaluated item returns exit code 2. Repeated field names and non-JSON numbers
such as `NaN` are also invalid. Error messages omit the supplied arguments.

The reader keeps whole-number timestamps as integers. Fractional timestamps
must survive conversion to a JSON number without changing their decimal value.
The reader rejects unsupported precision (exit 2) instead of combining distinct
times into one apparent conflict. Equal values such as `0.1` and `1e-1` still
share a timestamp.

An empty cue list means no active cues of this supported type were found.
The reader does not evaluate scripts, implicit resets, scene defaults,
track lifetimes or blending. An environment volume can also control unrelated effects.
Keep the input and local identifiers outside Git.

## What the cues can establish

A repeated cue alone cannot establish that an effect restarted. An absent
off cue leaves the final state unknown. Check the handoff, skip and reset
paths independently. A running clock alone cannot establish a day-night cycle.

## In-game verification still needed

Use an isolated offline test profile. Keep location, camera, graphics settings and
mission stage fixed except for the variable under test. Do not change the system clock.

| Case | Compare | Next check if the result differs |
| --- | --- | --- |
| Intro handoff | Play through, skip, retry, then leave and re-enter. | Compare the active environment before the intro and after control returns. Check the scene cleanup boundary before adding a reset. |
| Shelter boundary | Cross in both directions and return to the same point. | Check region membership, overlapping volumes and the state chosen after exit. |
| Rain selection | Observe sky, ground response, screen effects and world particles separately. | If the selection is correct, check only the missing effect's resource binding and quality setting. |
| Retry and reload | Cross a rain trigger once. Compare an ordinary retry, reload inside the region, then exit. | Count starts and stops. Investigate duplicate playback only if the effect is observed twice, or cleanup if it persists outside the region. |
| Day and night | Compare a stationary interval with a mission step, a map change and a reload. | Look for a changing environment parameter tied to elapsed time or a specific trigger. A different map alone is inconclusive. |

Record build, test case, trigger, before/after observations and whether player control
returned. Mark the case blocked if the scene cannot be entered. Keep the first failed
step distinct from later steps that could not be tested. Route a confirmed rendering,
mission or map-lifecycle issue to its existing owner. Avoid introducing a new global
clock or network message without a demonstrated consumer.
