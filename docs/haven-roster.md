# Haven roster regression checks

The local roster keeps one active view and at most one loading replacement per
character in a single world. The module accepts ordinary gameplay values and
has no storage or network dependencies. The tests exercise it alongside the
current map entry and arrival methods. They use synthetic views and count the
callbacks for quest preparation, people, enemies, combat and quest arrival.

## Reproduce

Run with Python 3.14 from the checkout root.

~~~sh
python -I -B server/tests/test_haven_roster.py -v
python -I -B server/tests/test_haven_disconnect.py -v
python -I -B -m unittest discover -s server/tests -p "test_*.py" -v
~~~

## Behavior to preserve

- A real map entry clears the population. Reusing a shared space identifier
  must still let the new visit fill exactly once. Duplicate arrivals and
  repositioning inside a visit keep the current population.
- A reposition keeps both views visible. Reject old movement while the change
  is in progress, then publish the confirmed new position once.
- Visibility is directional per viewer: only entries actually shown to a peer
  receive movement or removal, and cleanup drains each view independently even
  under re-entrant departure or replacement callbacks. -G
- Validate teleport and reposition coordinates, float32 direction bounds, and
  32-bit clock stamps before storing or broadcasting, and guard against
  re-entrant teleport calls inside leave callbacks. -G
- Only the current entry may forward movement to gameplay or persistence.
  Callers retain the entry handle associated with a sample. A loading view can
  buffer its own pose for display. It cannot commit a checkpoint.
- The active view can save during a replacement. Transfer a newer confirmed
  position and cooldown only for the same profile, character and map. Keep
  the incoming display pose separate from the durable position, and preserve
  character selection alongside checkpoints across replacement and reopen. -G
- Recheck ownership after departure callbacks. A callback may cancel or
  supersede the replacement. An old handle must never move the replacement.

The normal game path is unchanged. Wiring the roster into the runtime remains
a separate integration step. Local view checks do not establish native
rendering, successful world selection or real client performance.
