# Ikora journal admission trial

This opt-in server path sends a mission record and acceptance event to the
game's own player avatar. It does not start the dialogue panel or read F8.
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
   Ikora entry, its first objective, and whether tracking works. A server
   message or HUD notification alone cannot confirm the journal entry.
3. Reconnect with the same character. Check for one restored entry and no
   duplicate mission. The server initializes each new client entity once.
4. If the client sends a corresponding `Task.TryFinishTaskNode`, the server
   notes the first matching request per avatar. This does not validate the
   objective, grant progress or imply the player opened the journal.

## Evidence and limits

Local 1.3 gameplay metadata links the chapter chain 10156 → 10157 → 10161.
The middle task has client acceptance disabled. Client references distinguish
the accepted state from the active node map. The trial uses the existing
component property naming convention and sends a typed map with status 2.
Both the property binding and event order still need client verification.

The journal needs the matching task flow to identify the playable objective.
The available tables lack the task-specific start and node records. The trial
leaves the node map empty. Do not substitute the reward step, a localized
text identifier, or the panel's step counter. Before enabling completion,
verify the first playable node and its conditions, then check native
activation, interruption, resume and repeated requests against that record.

Run `python -I -B server/tests/test_ikora_journal.py` with Python 3.14
to check the server in a temporary directory. Tests use synthetic characters
and inspect outgoing messages in memory. They require no game or network.
