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
Each finished test character starts at a **synthetic checkpoint** after task 10156.
The trial never imports existing campaign progress. A saved record
missing that prerequisite or already past Ikora receives no assignment.
An unfinished character reserved by the creation screen receives no quest.
Leave the selected character's `uid` out of `DRGATE_PROPS`. Other avatar
properties pass through, including an existing journal supplied by its owner.
To return to normal, start the server in a fresh terminal without the flag.

## What to check

1. Inspect the outgoing avatar creation and the following `Task.AcceptTask`
   event. The server assigns 10157, with no click on a separate window.
2. Once Haven loads, open the native mission list. Check for exactly one
   Ikora entry and track the objective to return to the Throne Room. A server
   message or HUD notification alone cannot confirm the journal entry.
3. Reconnect with the same character. Check for one restored entry and no
   duplicate mission. The server initializes each new client entity once.
4. Check the player against the target entity's current position. A fixed
   coordinate from the task record can give the opposite range result.
   Try starting outside the target and restoring a character inside it.
   Look for `Task.TryFinishTaskNode`. The trial logs the first request matching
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
objective ID for this experiment. The position node has index 1 in the
task flow, so the trial sends `idx` 1 and `currentNodeIdxs` [1]. Completion
history stays empty. Verify the map key type and display in the client.

With a transactional character store, admission checks the store's draft
and commits only a new assignment. A rejected write cannot publish a new
quest. Reconnecting to an active assignment needs no write. The original
store still uses its save method and restores its prior state on failure.

Keep the journal branch's initial property encoding when testing with
another server revision. The outer map needs one assignment operation.
An additional nested map operation on that same field fails the wire test.
The server's typed node has a Boolean `finished`. The property encoding
represents it as integer zero. A raw message reader needs the field type
before passing the node to a consumer that requires an actual Boolean.

Run `python -I -B server/tests/test_ikora_journal.py` with Python 3.14
to check the server in a temporary directory. Tests use synthetic characters
and inspect outgoing messages in memory. They require no game or network.
