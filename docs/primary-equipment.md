# Offline primary weapon persistence

This change handles the local server side only. It does not yet populate the native bag, render a weapon or change combat. No client property names are guessed.

## Try it on a disposable save

Use Python 3.14 and stop the emulator before running the command. Use an existing **test** database. Do not run concurrent writers. Choose a saved role ID, the active playable character ID and a compatible Primary definition from your own copy.

    python -I server/equip_primary.py DATABASE ROLE CHARACTER COPY_ID DEFINITION

The last three values are the playable character number, a local identifier for this particular award and the numeric item definition. Reuse the same copy ID for the same item. Giving a different copy of the same definition needs a new ID. The command records ownership and selects that copy together, then reopens the save to verify. It does not verify mastery or determine weapon type from the client.

Restart the local server with the same database and playable character. On role login, the server restores the selection into GateSession.primary_weapon as a (copy ID, definition) pair. A role with no assignment starts empty. The new equipment_v1 section is outside the character roster. Items belong to one saved role, while the Primary selection is per playable character within that role. This is an offline storage convention, not a claim about the original service.

Repeating an award preserves the current selection even after a swap. To switch intentionally, use the same command with --equip-owned and the matching copy ID and definition. This operation never creates a new item.

Writers use a shared .lock file and compare the original save with the current contents before replacement. Leave the lock file in place. If another writer has updated the save, reopen the database and revalidate the operation before retrying. Older tools that ignore this lock must stay stopped.

## Verify

    python -I -m unittest discover -s server/tests -v

The equipment tests create temporary data, run the command twice, start a new Python process, invoke the normal avatar login handler, and verify role isolation. They also check selection changes, duplicate definitions, rejected grants, rollback on a failed file replacement and preservation of unrelated data.

## Remaining integration

Verify the native bag contents and slot bindings with a compatible local client. Confirm a known compatible item appears exactly once, remains selected after a client restart, and stays absent on a different profile. Until that passes, the tests demonstrate server persistence only.
