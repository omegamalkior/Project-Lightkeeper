# Ikora journal admission trial

This opt-in server path sends an accepted mission with one active objective
to the game's player avatar, followed by the acceptance event. It does
not start the dialogue panel or read F8.
Default servers and the older panel trial stay separate.

**Verification stops at the outgoing message.** The local client stopped at
server selection before the journal could be opened. No journal entry,
objective marker, dialogue, completion or reward has been verified in-game.

## Offline test

Use the normal local-only setup. In a fresh server terminal leave
`LIGHTKEEPER_HAVEN_TRIAL` and `LIGHTKEEPER_HAVEN_PANEL` unset.

```powershell
$env:LIGHTKEEPER_IKORA_JOURNAL = 'after-10156'
python -I server/drserver.py --port 47000
```

Use the normal local loader with the same port, without the panel variable.
The trial uses a separate `runtime/ikora-journal/avatars.json` database.
Each new test avatar starts at a **synthetic checkpoint** after task 10156.
The trial never imports existing campaign progress. A saved record
missing that prerequisite or already past Ikora receives no assignment.
To return to normal, start the server in a fresh terminal without the flag.

## What to check

1. Inspect the outgoing avatar creation and the following `Task.AcceptTask`
   event. The server assigns 10157, with no click on a separate window.
2. Once Haven loads, open the native mission list. Check for exactly one
   Ikora entry and track the objective to return to the Throne Room. A server
   message or HUD notification alone cannot confirm the journal entry.
3. Reconnect with the same character. Check for one restored entry and no
   duplicate mission. The server initializes each new client entity once.
4. Check for premature completion at spawn. Approach the target and look
   for `Task.TryFinishTaskNode`. The trial logs the first request matching
   the current avatar, task and objective. It never awards progress or
   treats a request as proof of arrival or journal visibility.

## Evidence and limits

Local 1.3 gameplay metadata links the chapter chain 10156 → 10157 → 10161.
The middle task has client acceptance disabled. Client references distinguish
the accepted state from the active node map. The trial uses the existing
component property naming convention and sends a typed map with status 2.
Both the property binding and event order still need client verification.

The local task flow links the activation node to position objective
`PnMNYdxFfMKp4z4uNzMWJM`. The position record points back to the same
activation node. Its label identifies the destination. The activation
marker, quest ID and reward step are separate from the objective ID.

The trial puts one unfinished node in `nodeMap` on creation and reconnect.
The client's initialization references the map values, `nodeID` and
`customData`. The trial avoids a second start event. The map key is the
objective ID for this experiment. Its runtime key type and any required
numeric index still need client verification. No numeric index is inferred
from table order. Completion history stays empty.

Run `python -I -B server/tests/test_ikora_journal.py` with Python 3.14
to check the server in a temporary directory. Tests use synthetic characters
and inspect outgoing messages in memory. They require no game or network.
