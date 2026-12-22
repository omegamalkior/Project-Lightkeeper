# Offline event scheduling

The optional calendar keeps local availability windows on the existing drserver
loop. It can rotate modes, enforce a per-window entry cap for a trusted activity,
and display the current schedule in the **Windows title bar**. The original
game's event menu, enemy spawns, quests and reward delivery are separate systems.
This change sends no speculative client messages and grants no items.

## Try it

Use the normal project setup and a disposable runtime. Run the following from
the repository root in separate terminals.

```powershell
python -I server\drserver.py --port 47000 --events docs\offline-events.json
```

```powershell
.\loader\run.ps1 --server 47000 --show-events
```

Both options are off by default. The server can run the calendar without the
title. The title reader uses the loader's data root, which must match the
directory containing the server log. Both default to `runtime`. Keep one server
per runtime. Stop the server and omit both options to disable the feature.
Leave the database in place to preserve previously used entries.

## Write a calendar

Copy the **example configuration** to your own local file and point `--events`
at it. Restart drserver after edits. The examples use invented offline dates,
periods and limits. They carry no claims about the official regional schedule.
In particular, the available Pack Hunt texts disagree on the Monday reset hour
and the public-event controller durations do not establish a repeat interval.

Use a nonempty JSON array with one object per event.

| Field | Meaning |
| --- | --- |
| `id` | Unique, stable lowercase name up to 64 characters. Use a new name for a distinct season. |
| `start` | Inclusive first opening and rotation anchor in ISO format with seconds and an explicit offset or Z. |
| `end` | Exclusive cutoff, including during a short final window. Required for a one-time event. |
| `modes` | Nonempty list of display labels in rotation order. A one-time event has one label. |
| `period` | Seconds between openings. Use 86400 for daily or 604800 for weekly. Omit for a one-time event. |
| `duration` | Active seconds per period. Defaults to the whole period. Shorter values leave a gap. |
| `limit` | Optional positive entry count per owner per opening. Omit for a display-only event. |

Periods are fixed elapsed seconds. Explicit offsets convert to UTC once.
For a region that changes offset, use separate dated windows at the transition.
The schedule does not change the PC clock, login time zone or SDK time response.
The day and week begin at each event's anchor, independently of the machine's
local midnight. At the exact closing second an entry for the old slot is invalid.
An offline interval skips missed slots. It creates no backlog of grants.

## Connect an offline activity

Trusted server code can read `board.schedule.snapshot(now)` with integer Unix
seconds. Each row has an ID, a phase (`upcoming`, `active`, `between` or
`expired`) and the next boundary in UTC seconds or null. Active rows include
`opened`, `mode` and `limit`. The existing local HTTP router also exposes a
read-only snapshot for host `drloader.local` and path `GET /offline-events`
when the calendar is enabled. No additional port is opened.

Check the character's prerequisites in the owning activity. Keep the original
opening time from the offer and a stable action ID through every retry.

```python
accepted = board.schedule.claim(event_id, offered_opening, owner_id, action_id, now)
```

Only an active, limited event with a matching opening and available capacity
returns true. The owner ID sets the scope, such as a team or character.
A repeated action ID for that event and owner fails even across a reset.
The database transaction records an entry only. Do not treat it as an atomic
inventory payout. Other modules must handle their own grants and retries.
The sample does not automatically bind an activity or payment to a slot.

## Persistence and checks

The server keeps a clock high-water mark and accepted entries in
`event-schedule.sqlite` beside the log. If the clock moves backwards, the last
seen state stays in force and new entries fail until time catches up. Protect
this file along with other private runtime data. A freshly generated
`offline-events.txt` carries a short-lived title with its own expiry.
The loader drops it at the next boundary or after 90 seconds without renewal.
The server checks the schedule at startup, at boundaries, during SDK time
requests and at least once a minute when the loop can run. If the loop stalls,
the next check selects the current window directly.

```powershell
python -I -B -m unittest discover -s server/tests -p test_event_schedule.py
```

For a manual check use a short repeating window in a disposable runtime.
Verify a start, a gap, a different mode and the final cutoff. Restart in the
same runtime. The expired window should stay closed. The unit tests exercise
duplicate entries, simultaneous callers and failed writes without a game save.
