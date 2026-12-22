# One-target offline range

Use an unpacked MessagePack layout or its decoded JSON equivalent from your own copy.
The fixture checked during development was `102n2`. It contains one unparented
start-enabled damage statistics stake. The other entities are ignored. The loader
rejects ambiguous layouts and does not try to decode packed containers.

Run from the repository root, replacing the example path with your local file.

```powershell
$layout = 'D:\local-layouts\102n2.json'
python -I server/practice.py $layout
python -I server/practice.py $layout --window
```

The optional Tk window draws an original target. Click outside the rings for a miss,
then inside for a hit. Press R to reset or Escape to close. This view operates on
the same in-memory damage model as the gate check. It needs a Python installation
with Tk support. The console mode does not require Tk.

## Verify the gate offline

With Python 3.14 or later, run the gate check and tests.

```powershell
python -I server/practice_gate.py $layout
python -I server/tests/test_practice.py -v
```

The gate check calls Lightkeeper's existing entity creation, dispatch and reply
methods. It replaces delivery with an in-memory outbox. No sockets are opened.
It uses a disposable character database path. The tests generate synthetic layouts
and the gate-specific test skips on Python versions without the required standard
library support. The regular server and its handlers are unchanged.

For a full-health, full-shield stake, expect exactly one spawn and the following sequence.

| Event | Damage | Shield left | Health left |
| --- | ---: | ---: | ---: |
| Miss | 0 | 25 | 100 |
| Hit | 30 | 0 | 95 |
| Same shot repeated | 0 | 0 | 95 |

## What these numbers mean

The placement, starting flags and initial health and shield ratios come from
the local layout. The practice origin, disc radius, health and shield capacities,
shield-first damage and fixed shot strength are explicit test choices.
The ray crosses the target's depth plane. There is no collision mesh, cover,
weapon simulation or claim about game balance. The stake is recreated on reset.
Old shot numbers and shots from earlier target generations do not cause damage.

The normal gate creates global entities. This check shows the stake can be
serialized and that a local practice event can update the target's state.
The two practice event names belong only to this test. A real client still needs
a verified map-to-layout association, a rendered target in that space and a
confirmed weapon-hit and health-update path. Verify those with a miss, one hit
and one visible health change before claiming native gameplay support.
