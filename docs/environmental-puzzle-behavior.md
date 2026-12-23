# Checking the outcome of a two-control puzzle

An activation prompt proves that the player found something. To verify a room transition,
record the resulting barrier state, physical passage, changes to an unrelated control
and any objective credit separately.

This standalone checker reads a single JSON observation. It does not connect to a
client, predict an object's wiring, or run a game simulation. Use a trusted checkout
with Python 3.12.

```sh
python -I -B tools/check_environment_outcomes.py --self-test
python -I -B tools/check_environment_outcomes.py observation.json
```

Use exactly the six top-level fields in the example. Unknown fields, duplicate
names at any level and non-JSON numbers such as `NaN` are invalid (exit 3).
Inside `seen`, omit missing observations or use `null`.

## Define the trial before observing it

Use two distinct anonymous control labels. Select a single barrier, and decide
which control is meant to affect it from independent evidence. Use a neutral area
with no enemies or unrelated barriers for the crossing attempt. If the mapping
is unknown, record the trial separately as exploratory. The checker cannot
confirm the mapping or score an exploratory trial.

This invented example expects one activation to open a barrier and award credit to A1.
A teammate confirms the opening, but the player has not yet tried to cross.

```json
{
  "target": "A1",
  "other": "A10",
  "expect_open": true,
  "expect_credits": 1,
  "coop": true,
  "seen": {
    "open_visual": true,
    "collision_clear": true,
    "crossed": null,
    "other_changed": false,
    "credits": ["A1"],
    "peer_open": true
  }
}
```

Use explicit booleans for visual opening, collision clearance, observed passage and
whether the other control changed. Use `false` for a blocked attempt and `null` for
an observation that was never made. For solo checks omit `peer_open`. The credits
array records each new award during this trial. An empty array means no new awards
were observed. Do not include character names, real object identifiers, or raw logs.

The example reports `UNKNOWN` with missing field `crossed`. A known contradiction
takes precedence over missing observations. Exit codes are 0 for `PASS`, 1 for
`FAIL`, 2 for `UNKNOWN` and 3 for invalid input. Passing the self-test only confirms
that the checker classifies its invented examples correctly.

## Trial order

1. With no input, approach a manual control and wait. Cancel a hold by leaving its
   range. Switch targets and release. Check that neither control completes early.
2. Activate once. Observe the intended output and the unrelated control. Reverse
   their roles. Try similar control names to catch partial matches. Replay the same
   completion and confirm there is no second award.
3. For occupancy, compare neither plate, each plate alone, and both occupied.
   Repeat with players swapped. Record who can cross after one player leaves.
   Allow for delays before deciding which observed state is stable.
4. Reload a disposable checkpoint. Decide beforehand if that checkpoint resets
   the barrier or preserves it. Record the new outcome without counting past
   awards. A late input from the previous attempt must not change this observation.

For a lift, test boarding and arrival separately. For a carried object, check that
an interrupted placement leaves it available and a successful placement consumes
it exactly once. For a destructible barrier, verify that collision changes as well
as appearance. Do not treat a damage event, a nearby character, or an animation
as proof of activation. This checker only evaluates the binary barrier outcome.

Offline QA supplement, 22 December 2026. -AA
