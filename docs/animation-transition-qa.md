# Checking action transitions offline

Use [the worksheet checker](../tools/check_animation_transitions.py) to review
manually recorded milestones from a permitted offline test. It has no game,
account or network access. A pass means the supplied observations match the
expectations. It cannot establish that the client produced those observations.

## Quick check

```sh
python -I tools/check_animation_transitions.py --self-test
python -I tools/check_animation_transitions.py observations.csv
```

This example contains two synthetic rows. The first should pass. The second
should flag a missing event and a late recovery.

```csv
case,expected,observed,pose_ok,recovery_ms,budget_ms,notes
complete,start|commit|ready,start|commit|ready,yes,25,30,"example, synthetic"
missed,start|commit|ready,start|ready,yes,31,30,synthetic
```

Use one row per attempt. Choose the milestones and time budget from a
known-good reference for the same build, weapon, frame conditions and action.
The example numbers are arbitrary. Record a milestone once per transition.
Do not count consecutive frames of one pose as multiple events. Use yes or no
for the pose check. Time recovery from the final action signal until control
returns. Leave unobserved cases blank.

The checker returns 0 when every supplied case passes, 1 for a mismatch or
incomplete evidence, and 2 for an unreadable or malformed worksheet. It rejects
duplicate headers and rows with missing or extra cells before scoring. Quote
commas in notes. Check the number of cases against your test plan separately.

## What to compare

Start on a combat-enabled map. Select a second weapon, fire once, then reload
without manually resetting the selected slot. Compare a normal reload with a
permitted interrupt before and after the commit. Track the active weapon,
visible pose, input release, ammo changes and time to regain control separately.

In an isolated comparison of the prologue methods at upstream `80ea7974` and
fork `4ed69a59`, the same ten synthetic cases gave equal results. Both runs used
two slots, an artificial six-round capacity and recorded property writes. Each
case ran in the mission and open-world paths. There was no client playback.

- Firing from a full second weapon reduced six rounds to five. An ordinary
  completion restored six and decreased reserve by one. An empty reserve
  left five loaded.
- Switching back first left the first weapon selected. Without a completion,
  the second stayed at five. A late completion refilled the second weapon.
- A duplicate completion repeated the ammo writes without adding rounds.

Check whether the client actually issues a late completion on cancellation
before attributing a stale pose to server behavior. Capture both perspectives
where available. A repeated property update alone does not prove a repeated
animation.
