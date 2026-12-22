# Shared local progress

The offline server uses `gate.DB.profile` for character creation, map
checkpoints and the optional Haven trial. Completion and its credit share a
single file replacement. A restart reads the same character, checkpoint and
claim history. Feature handlers can use this Profile directly.

## In the server

The selected character file is still `DRGATE_DB` or, by default,
`runtime/gate_db.json`. Its parent directory need not exist yet. Opening an
old character file is read-only. The first actual change adds
`lightkeeper_progress` metadata, retaining existing character fields, other
top-level data and a previous generation. The gate never opens a second
standalone progress file. Use a different character file per local account.

Reading the roster is normally read-only. When offering a character on an
empty profile, the server persists a single unfinished slot. A creation
request with that slot's `uid` finishes it in place. A stale or unknown
nonzero ID fails without replacing another character or allocating a second
one. A request without a slot still creates a new character. The displayed
role, equipped weapon and saved vitals all follow the final character
selection, including a trial reward.

An older inventory can contain item stacks without either weapon map.
Reading that inventory leaves it unequipped and does not rewrite the file.
If just one weapon map is missing, loading fails to avoid silently discarding
an existing selection.

The existing `avatars`, `local_missions`, `team_progress` and `equipment_v1`
sections appear through `system("avatar")`, `system("missions")`,
`system("team")` and `system("equipment")` for the selected role. These are
views of the original values. The roster omits private activity balances and
claim history. Existing handlers using `gate.DB.transact(edit)` can still edit
the original layout. New handlers should use `gate.DB.profile.transact(role,
edit)`. Register characters through the gate's normal creation flow.

## One writer for equipment and XP

Keep one `CharacterStore` for each character file. The gate already supplies
one as `gate.DB`. Use `db.grant_and_equip_primary(role, character, copy_id,
definition)` for a new copy and `db.equip_primary(role, character, copy_id)`
for an explicit switch. A repeated grant leaves the current choice alone.

An older equipment producer that stages a complete document can pass its
three arguments directly to the shared store on its equipment path.

```python
snapshot = db.commit_equipment(path, snapshot, updated)
```

Pass the original file bytes as `snapshot` and a separate proposed document
as `updated`. The callback accepts only weapon grants and slot changes for
existing roles. It checks the file, keeps ownership and unrelated progress,
then returns the committed bytes and refreshes the proposal's revision.
On `Conflict`, discard the proposal and re-read the role before retrying.
Do not follow this call with another file replacement. A separate writer can
leave the correct selection on disk but an obsolete previous generation.

For missions use **one** of the following calls per checkpoint. Both use
the shared transaction. The second form is for a checkout with Team XP.

```python
db.save_mission(role, definition, record)
# Or, when using the Team XP adapter
team_xp.save_mission_with_xp(db.profile, role, definition, record)
```

Both accept `imported_claim=True` for a validated, already paid completion.
Even without a separate XP receipt, retrying that mission through
`db.award_team_xp` cannot pay it again. Never run a standalone settlement
writer against a shared file. Direct XP awards are for trusted events with
stable IDs and do not validate objectives.

## Character restoration

On login, the server reads the saved avatar level and the role's selected
character in `system("play")["character"]`. The starting character setting is
the fallback. A selected trial reward takes precedence. The final selection
determines the primary weapon on the server and any saved
`character(id)["vitals"]` values. Vitals require complete positive maximums
and valid health and shield. The producer of each value owns its gameplay
rules. This change does not add weapon rendering or a native settings menu.

Free exploration stores a position for the active role and map when absolute
position updates from that avatar stay within half a unit for at least a
second. A displacement of at least one unit is required. Saves are at least
ten seconds apart. These local thresholds reduce writes during movement.
They cannot prove a location is walkable. Partial, non-finite and mismatched
updates are ignored. Set `DRGATE_SPACENO` to choose a map, or zero to suppress
map entry. An explicit `DRGATE_SPAWN_<map>` or matching `DRGATE_SPAWN`
overrides the saved free-roam position. A map never inherits another map's
coordinates. On conflicting writes, reopen at login before retrying.

The optional trial uses the fork's existing `fixes/haven-dialogue` objective
reader and walking adapter. Set `LIGHTKEEPER_HAVEN_TRIAL` to the local trial
archive to opt in. The default and trial use the same selected character file.
For an older isolated trial, select that file explicitly with `DRGATE_DB`.
No automatic merge is attempted. A validated trial marker takes precedence
over free-roam autosaves. The adapter uses local dwell times. Companion
dialogue controls and native presentation remain separate.

Trial credits retain the fork's provisional defaults of 100 XP per mission
and 100 XP per team level. `DRGATE_MISSION_XP` and
`DRGATE_TEAM_XP_PER_LEVEL` configure positive amounts. A saved rate remains
in effect. A first mission credit with no saved rate uses the positive
integer costs in the JSON array selected by `DRGATE_TEAM_XP_CURVE` when
configured. Invalid costs abort the entire checkpoint. The array is stored
per role in `xp_costs`. Later edits to the file cannot reprice saved XP.
At the final level the rate is null and surplus XP remains on that role.
Direct legacy awards with no saved costs still start with a fixed rate.
A matching, validated legacy completion is credited only when its
receipt is absent. If an old build already credited a partial checkpoint,
the server only clears the premature unlock when the receipt, objective
position, target and unlock all match. It keeps the prior credit and lets
the role finish without another payout. Inconsistent records fail closed.

## One write per action

For standalone tools and tests, give each profile its own directory. Within a profile, settings are shared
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

After completion, another delivery of the final checkpoint leaves the saved
record unchanged. To change the selection explicitly, use
`progress.checkpoint.set_reward_equipped(profile, role, definition, enabled)`.
It edits just the equipment flag and returns whether the choice changed.
Updates within the same objective retain omitted extension fields. Advancing
to a different objective starts a new record. Store persistent room flags in
a separate role section and include related completion changes in the credit
callback so they commit together.

An older completion can lack a target. To import an already validated record,
pass `imported_claim=True` if the original award receipt exists or `False` if
it is known to be absent. Check the old receipt first. If its status is
unknown, defer the import. An import cannot replace different progress.

## Storage and recovery

Standalone directories use `lightkeeper-progress.json`. The gate uses its
selected character file. Both have a persistent lock file and a previous
generation. Each update validates JSON types and the
section layout, checks the previous bytes under a process lock, flushes a
temporary file on the same volume, then replaces the primary. A revision
distinguishes intervening edits even when values change back. Unknown fields
within the supported version survive. Feature owners validate the contents of
their sections. Incompatible versions and malformed files fail closed.

If a primary is damaged, keep it. For a character file, use
`progress.game.GameProfile.recover_to(source_file, new_file)`. For standalone
profiles, use `Profile.recover_to(source_directory, new_directory)`. Inspect
the output before selecting it. Recovery
copies the validated previous generation to a separate directory and never
overwrites an existing profile. The newest action may be missing. A pending
file alone cannot prove a commit succeeded. The lock coordinates cooperating
local writers. The tests cover process exits. Power loss and network drives
remain untested.

## Verification

Run the full server suite from the repository root with Python 3.14. It uses
temporary profiles and synthetic objectives, without launching a game or
binding a network listener.

```text
python -IB -m unittest discover -s server/tests -p "test_*.py" -v
```

The tests use temporary profiles and synthetic mission definitions. They cover
fresh processes, separate roles, separate profiles, retry safety, failed
callbacks, malformed records, interrupted replacements, conflicting writers,
recovery and compatibility with validated earlier completions.
