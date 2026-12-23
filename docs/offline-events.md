# Offline event scheduling

The optional calendar keeps local availability windows on the existing drserver
loop. It can rotate modes, enforce a per-window entry cap for a trusted activity,
and display the current schedule in the **Windows title bar**. The original
game's event menu, enemy spawns, quests and reward delivery are separate systems.
This change sends no speculative client messages and grants no items.

## Try it

Use the normal project setup, Python 3.11 or later and a disposable runtime.
Run the following from the repository root in separate terminals.

```powershell
python -I server\drserver.py --port 47000 --events docs\offline-events.json
```

```powershell
.\loader\run.ps1 --server 47000 --show-events
```

Both options are off by default. The server can run the calendar without the
title. Use one local player per display. The title reader uses the loader's data root, which must match the
directory containing the server log. Both default to `runtime`. Keep one server
per runtime. Stop the server and omit both options to disable the feature.
Leave the database in place to preserve previously used entries.

## Write a calendar

Copy the **example configuration** to your own local file and point `--events`
at it. Restart drserver after edits. The examples use invented offline dates,
periods and limits. They carry no claims about the official regional schedule.

Use a nonempty JSON array with one object per event.

| Field | Meaning |
| --- | --- |
| `id` | Unique, stable lowercase name up to 64 characters. Use a new name for a distinct season. |
| `start` | Inclusive first opening and rotation anchor in ISO format with seconds and an explicit offset or Z. |
| `end` | Exclusive cutoff, including during a short final window. Required for a one-time event. |
| `modes` | Nonempty list of display labels in rotation order. A one-time event has one label. |
| `period` | Seconds between openings. Use 86400 for daily or 604800 for weekly. Omit for a one-time event. |
| `duration` | Active seconds per period. Defaults to the whole period. Shorter values leave a gap. |
| `maps` | Optional list of distinct positive space numbers. Omit for a global window. |
| `limit` | Optional positive entry count per owner per opening. Omit for a display-only event. |

Periods are fixed elapsed seconds. Explicit offsets convert to UTC once.
For a region that changes offset, use separate dated windows at the transition.
The schedule does not change the PC clock, login time zone or SDK time response.
The day and week begin at each event's anchor, independently of the machine's
local midnight. At the exact closing second an entry for the old slot is invalid.
An offline interval skips missed slots. It creates no backlog of grants.

## Check the handoff from the picker to a map

The example public window uses space 100101 as an offline demonstration.
A space number refers to a destination inside the game. Server directory
entries and their region IDs have a different meaning.

| Window title | Meaning |
| --- | --- |
| Preview | The calendar is available without a selected server or a loaded map. |
| Loading map | The server requested a transfer. Events remain a preview. |
| Map followed by a number | The local client reported both completion steps. The title now lists global windows and those for this destination. |

The observer reads the emulator's existing lifecycle diagnostics in memory.
It matches the documented [map entry sequence](port.md) for one local player.
An outgoing `OnTeleportIn` starts travel. The same client and avatar must then
send `SetSpaceChangeFinished` followed by `Space.OnTeleportDone`. The observer
understands both logged names and their numeric method labels. It leaves the
gate, the server directory and the SDK time response unchanged. A new transfer
discards the previous map. Departure, restart or 90 seconds without matching
movement or transfer updates returns the display to preview. No player
identifiers, positions or diagnostic lines go into the calendar database.

If the server list is empty, the preview can still rotate. Checking the
directory or polling the clock cannot confirm arrival. The display stays in
preview when the diagnostic format is unfamiliar or a destination could be
truncated. Keep the argument length limit above the number of digits in the
destination. A map label alone cannot confirm an encounter or authorize entry.

## Connect an offline activity

Trusted server code can read `board.schedule.snapshot(now)` with integer Unix
seconds. Each row has an ID, a phase (`upcoming`, `active`, `between` or
`expired`) and the next boundary in UTC seconds or null. Active rows include
`opened`, `mode` and `limit`. The existing local HTTP router also exposes a
read-only snapshot for host `drloader.local` and path `GET /offline-events`
when the calendar is enabled. No additional port is opened.

Each row of that local response also includes `map_stage` (preview, travelling,
finishing or in_map), `map_id` (null until transfer) and `on_map` (whether the
destination matches after arrival). The `phase` field describes the time
window independently. A closed window can match the current map.

Check the character's prerequisites in the owning activity. Keep the original
opening time from the offer and a stable action ID through every retry.

```python
accepted = board.schedule.claim(event_id, offered_opening, owner_id, action_id,
                                now, map_id=confirmed_space)
```

For a destination-specific entry, supply the map verified by the activity.
Omitting it or passing a different map leaves the entry unused. The title
observer never calls `claim`. Global events still accept the original call
without a map. Only an active, limited event with a matching opening and available capacity
returns true. The owner ID sets the scope, such as a team or character.
A repeated action ID for that event and owner fails even across a reset.
The database transaction records an entry only. Do not treat it as an atomic
inventory payout. Other modules must handle their own grants and retries.
The sample does not automatically bind an activity or payment to a slot.

## Sharing the window and server with other panels

Some map handlers consume movement updates without logging them. In that
case the current destination can return to preview while the player is still
in the map. Clock requests never extend map presence. Verify the destination
independently before recording an entry.

The loader registers a separate timer callback for the event title. The
window's message switch stays available for other panels. Repeated setup on
one window keeps one timer. Close, destruction and loop exit retire the old
timer ID so that queued callbacks cannot refresh a reopened window.

Keep one call to `srv.serve_forever()` inside the server and `event_display`
contexts. Other panels can start and stop their own tasks inside that block.
On exit, the calendar removes its caption, cancels its pending update and
restores the previous logger if its own hook is still installed. A logger
retained by a later panel can still forward messages after the display closes.
It cannot restart the old display.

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

After startup the display connection does not wait for another SQLite writer.
The clock response stays available during a conflict. The calendar query can
return 503 until the next successful refresh. Short retries run on the existing
loop. An activity using this connection should retry a busy transaction with
the same action ID. Independent `Schedule` connections keep their normal timeout.

Run the synthetic calendar tests from the repository root.

```powershell
python -I -B -m unittest discover -s server/tests -p 'test_event_*.py'
```

On Windows with Clang and Windows SDK headers, check the timer independently
in a disposable build directory. This uses mock registrations and callbacks.

```powershell
clang -std=c17 loader\tests\event_timer_test.c -o build\event_timer_test.exe
.\build\event_timer_test.exe
```

For a manual check use a short repeating window in a disposable runtime.
Verify a start, a gap, a different mode and the final cutoff. Restart in the
same runtime. The expired window should stay closed. The unit tests exercise
duplicate entries, simultaneous callers and failed writes without a game save.
