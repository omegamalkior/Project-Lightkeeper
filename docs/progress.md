# Shared local progress

`server/progress` is an opt-in library for offline feature handlers. It commits
all effects of one action together. A fresh process can read the last completed
action and ignore a retry that has already paid out.

The existing server does not import this library. The gate, character database,
startup code and player properties remain under their current owners. A caller
must select a profile, identify an existing role, validate each action and use
the restored values. There is no automatic transfer of player data. No game,
archive or server is needed to run the tests.

## One write per action

Give each local profile its own directory. Within a profile, settings are shared
and each role has independent system sections, character sections and receipts.
Use stable IDs. The example below runs with `server` on the Python import path.

```python
from tempfile import TemporaryDirectory
from progress import Profile

with TemporaryDirectory() as directory:
    profile = Profile(directory)
    profile.register("demo-role")

    def finish(draft):
        draft.system("objectives")["intro"] = "complete"
        draft.character("example")["milestone"] = 1
        draft.settings["captions"] = True
        return True

    assert profile.apply_once("demo-role", "objectives", "intro", finish)
    reopened = Profile(directory)
    assert not reopened.apply_once("demo-role", "objectives", "intro", finish)
    assert reopened.read("demo-role").character("example")["milestone"] == 1
```

* Register once, after confirming the role exists. Unknown roles and duplicate
  registration fail. `roles()` lists the registered IDs.
* `read(role)` returns a detached view. Select the final playable character
  before reading its section. Keep the role's progress separate from that
  character's values. Only expose fields the consuming feature needs.
* Use `transact(role, edit)` for a repeatable update. The edit returns `True`
  to commit or `False` to discard. An exception discards the whole draft.
  Changes that serialize identically leave the revision alone.
* `apply_once(role, system, event_id, edit)` records a receipt together with
  the edit. Reuse the ID of the original event across retries. Do not generate
  a new ID on restart. A receipt only protects changes in this file.
* Use a single callback for related systems. Keep callbacks synchronous and
  free of external effects. Announce success only after the method returns
  `True`. Another writer can win while the callback runs. On `Conflict`,
  reopen, recheck the original action and retry with the same ID.

## Mission checkpoints

`progress.checkpoint.save_checkpoint(profile, role, definition, record, credit)`
checks one local trial record against a trusted definition supplied by the
caller. The definition provides a stable key, ordered steps, conversation
groups, objective points with coordinates and radii, reward and completion
target. Only the checkpoint record and the callback's changes are saved.

The producer still checks whether the player met each objective. An acceptance
record has step zero. A dialogue line resumes at the current marker. A completed
step resumes at the marker just reached. A partial checkpoint carrying an
unlock, a skipped objective, a mismatched target or an invalid position fails.
On the first valid final checkpoint, `credit(draft)` must stage the award in
that draft and return `True`. The checkpoint, receipt and award share the same
replacement. No unrelated write scans for rewards.

An older completion can lack a target. To import an already validated record,
pass `imported_claim=True` if the original award receipt exists or `False` if
it is known to be absent. Check the old receipt first. If its status is
unknown, defer the import. An import cannot replace different progress.

## Storage and recovery

The directory contains `lightkeeper-progress.json`, a persistent lock file and
one previous distinct generation. Each update validates JSON types and the
section layout, checks the previous bytes under a process lock, flushes a
temporary file on the same volume, then replaces the primary. A revision
distinguishes intervening edits even when values change back. Unknown fields
within the supported version survive. Feature owners validate the contents of
their sections. Incompatible versions and malformed files fail closed.

If a primary is damaged, keep it. Inspect the output of
`Profile.recover_to(source_directory, new_directory)` before selecting it. This
copies the validated previous generation to a separate directory and never
overwrites an existing profile. The newest action may be missing. A pending
file alone cannot prove a commit succeeded. The lock coordinates cooperating
local writers. The tests cover process exits. Power loss and network drives
remain untested.

## Verification

Run from the repository root with Python 3.12 or newer.

```text
python -IB -m unittest discover -s server/tests -p "test_progress*.py" -v
```

The tests use temporary profiles and synthetic mission definitions. They cover
fresh processes, separate roles, separate profiles, retry safety, failed
callbacks, malformed records, interrupted replacements, conflicting writers,
recovery and compatibility with validated earlier completions.
