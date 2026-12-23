# Shared character storage

The gate keeps the current character, prologue, quest and reward handlers.
Its database uses the shared progress package from the earlier save review
(`b8ab75c`) with a storage adapter for the current server. The integration
point is `gate.DB`. Each offline profile needs a different character file.
Use one writer for that file.

## Recovery file ownership

Each character file uses its full filename plus `.previous`. The extensionless
name `lightkeeper-progress` uses `.previous-noext` to avoid the directory
profile's established `lightkeeper-progress.previous` file. The existing
writer locks stay in place. The two special names still serialize writes.

Older writers could give both character files the same recovery copy.
The file API leaves this legacy copy alone and refuses to infer its owner.
If an export reports an ambiguous generation, inspect the old file separately.
A new successful change with an existing primary creates a distinct recovery
copy for that file. Directory profiles keep their original recovery layout.

## Creation and existing saves

Opening an existing character file does not write it. The next actual change
adds versioned `lightkeeper_progress` metadata beside the existing `avatars`
and other sections. Unknown fields survive. The original bytes become the
previous generation. An incomplete or unsupported file raises `InvalidSave`.

The current server still chooses the first step based on the prologue
setting. Completing the pending slot retains its ID, collected items, quest
history and team progress. For a new character omit the slot or pass zero.
A nonzero slot must identify the pending character. A duplicate, stale or
invalid completion fails without allocating another character. A failed
write reports failure before the caller enters the character.

The active character supplies the initial level and XP. A level-one roster
default may be replaced by the active level before the first journal entry.
A disagreement between established totals is an error. Use a compatible
level curve when adding peer credits. An amount outside the starting level
cost cannot be silently converted into extra levels. Saved curves and past
credits remain attached to the role.

A reward computed by the current server can outgrow an older fixed cost.
Only when that handler changes a balance can its active pricing supersede
an incompatible saved cost. A complete transition list supplies the new
costs. If there is no next row and no usable list, the gate persists both
matching totals with an explicit null rate. The shared writer banks surplus
at that level. Older fixed-rate tools may refuse new credits in that state.
Use the gate's writer for those credits. A mere reopen never reprices XP.

## Calling the writer

Existing handlers can edit an avatar from `db.avatars()` and call
`db.save()` synchronously. The writer refreshes retained avatar dictionaries
after a commit and restores them on a failed direct save. Reacquire nested
objects after a write. Keep unrelated work out of the edit.

Prefer a transaction for a new producer. A callback returns `True` to propose
a commit or `False` to discard the draft. Let exceptions propagate. Announce
an effect only after success.

```python
def mark_seen(draft):
    draft.system("example")["seen"] = True
    return True

changed = db.profile.transact(role_id, mark_seen)
seen = db.profile.read(role_id).system("example").get("seen", False)
```

- `db.transact(change)` passes a private copy of the character document to
  a legacy callback. `db.profile.transact(role_id, change)` passes a view
  scoped to one role. Use `draft.character(id)` for character-local fields
  and `draft.settings` for shared profile settings.
- For one-time changes use `db.profile.apply_once(role, system, receipt, change)`.
  The receipt and its effect commit together. A callback must never start
  another transaction or save a second file.
- `db.award_team_xp(role, event, amount)` owns direct journal credits. For
  a mission choose one producer such as `db.save_mission(role, definition,
  record)` or the peer's `save_mission_with_xp(db.profile, role, definition,
  record)`. The current quest handlers still save their own quest fields.
  The storage API does not award an additional mission payout automatically.
- Use `db.grant_and_equip_primary(role, character, copy_id, definition)`
  or `db.equip_primary(role, character, copy_id)`. Existing equipment-only
  producers may pass a full proposal to
  `db.commit_equipment(path, expected_bytes, proposal)` and retain the
  returned bytes for the next operation. It rejects stale snapshots,
  unrelated changes and lost ownership. The current equipment command
  opens `CharacterStore` directly when this package is present.
- A standalone `Profile(directory)` is a separate, optional file for
  independent tools. The gameplay database uses `GameProfile` on its
  character file. Do not start a parallel standalone writer for gameplay.

## Recovery and compatibility

A changed save checks the expected bytes under an OS lock, flushes a
previous copy and atomically replaces the primary. Repeating unchanged
data rechecks the current bytes without taking the writer lock or rotating
history. Each write attempt has one final check. External transaction
callbacks also get a freshness check before they run.

There is one exception to rejecting a stale direct save. If its entire
change advances `showedSeasonID` on one existing role, the writer reloads
the validated file and keeps the higher value. It never retries a callback.
A newer marker already on disk needs no replacement. Otherwise a single
retry uses the same lock and expected-byte check. A second race, a missing
role, a regressed generation or an unrelated local edit stops the save.
The gate announces the stored marker only after success.

An existing legacy `.tmp` beside a readable primary prevents changed
commits with `FileExistsError`. Leave the temporary and both generations
intact for inspection. The stable `.lock` sidecar is expected even after a
writer exits. Contention raises `Conflict` without waiting or retrying.
Only cooperating writers use this lock. After a failed direct save the
held avatar is restored to the last validated snapshot. Revalidate and
resubmit the intended action explicitly after the problem is resolved.
Calling `save()` alone cannot replay a failed edit.

On `Conflict`, reopen and revalidate the action. Use `db.profile.refresh()`
only at a clean boundary with no pending edits. Never alternate the shared
writer with an older writer that ignores the metadata. For example, adding
a role with an unaware writer can leave the roster and journal out of sync.
The shared reader refuses that mismatch.

If a primary is missing while a previous copy or pending write survives,
opening fails instead of creating an empty profile. This includes temporary
files for a previous generation. Never promote a partial file automatically.
With all writers stopped, `GameProfile.recover_to(source_file, new_file)`
validates and exports the previous bytes to a fresh destination. Inspect
the export separately. It cannot reconstruct an already overwritten
generation. A failed replacement can leave a complete previous copy equal
to the still-current primary.

## Verification

From the project root with Python 3.14, run the following command.

```sh
python -IB -m unittest discover -s server/tests -p "test_*.py" -v
```

The tests use disposable profiles. They cover both creation paths, quest
completion and rollback, repeated credits, typed attribute keys, stale
writers, interrupted replacement, corrupt input and explicit recovery.
They exercise the server storage boundary. Client display, map travel
and recovery after physical device failure require separate evidence.
