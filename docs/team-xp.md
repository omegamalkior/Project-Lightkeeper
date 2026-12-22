# Offline Team XP

## Restart checks

Run the progression check from the repository root with Python 3.12 or newer.
It uses temporary data and launches a fresh interpreter for each step.

```sh
python -IB -m unittest discover -s server/tests -p test_team_xp_restart.py
```

The test settles a 137 XP reward at 100 XP per level. After restart the first
role must show Team Level 2, 37 XP and one receipt. Replaying the same mission
must leave the save byte-for-byte unchanged. A second role can finish that
mission independently, even after the defaults change. Both roles keep their
separate player levels.

The client check needs an installed game and a disposable profile. The
[installed patch repair](https://github.com/omegamalkior/Project-Lightkeeper/commit/92d777b58264a3ac32b08d7c620fbbf5a567aa81)
is maintained separately. With the matching 1.3 client and the original Vulkan
record, the offline launcher passed 1028 and reached the title screen. The
test stopped at “No server selected” before the character list. The XP values
above are verified in the save. To confirm the display, record the Team Level
and XP shown in the client, restart both programs with the same profile, and
compare the same role before attempting another claim.

## Progression model

The emulator keeps one team per saved role. Switching the selected playable
character within that role keeps its progression. A different role has its own
balance and claim history. This is an offline policy, not a claim about the
original account model.

The default is 100 XP per completed local mission and 100 XP per level. These
are test values. Set positive integer environment variables
`DRGATE_MISSION_XP` and `DRGATE_TEAM_XP_PER_LEVEL` to adjust them.

### Variable XP costs

Set `DRGATE_TEAM_XP_CURVE` to a private JSON file before a role's first
award. Each entry is the cost to advance from the current Team Level. The
first entry pays for level 1 to 2. Use positive integers and omit the final
level because it has no outgoing transition. Costs can decrease.

For a synthetic four-level profile, put `[10, 25, 5]` in a local file and
set the variable in the same shell used to launch the server.

```powershell
$env:DRGATE_TEAM_XP_CURVE = (Resolve-Path .\runtime\example-costs.json).Path
```

An award of 37 XP reaches level 3 with 2 XP remaining in this example. At
level 4 the server keeps surplus XP without issuing further levels or rewards.
This is an offline policy. The original game's treatment of surplus XP at the
cap remains unverified.

Each role saves its costs on the first award. Changing or removing the file
leaves existing balances and thresholds intact. Roles with a saved fixed
rate keep that rate. A new role uses the file when configured, otherwise
the fixed default. Test a different curve with a fresh disposable role.

The local 1.3 client data had 110 Team Level rows with 27 distinct costs.
The offline check exercised all 109 transitions and restored two independent
roles. The game tables stay local. The character growth table is separate.

## Earning XP

* A local mission producer stores `local_missions[role_id][mission_id]` in
  the same database. It must validate objectives before writing its final
  record. Only a completed record has positive integer `step`, `target`
  and `unlocked` fields together with a boolean `equipped` field. The next
  GateDb save commits the checkpoint and XP together. Re-equipping or replaying
  the same mission pays nothing extra. The key is `mission:<mission_id>`.
* Other trusted offline handlers can call
  `db.award_team_xp(role_id, "daily:example:day-1", 40)` after checking
  eligibility. Use the same server-assigned ID for every retry. The call
  returns true once, then false. Do not use a client-provided ID or amount.
* Team Level is returned in the next character list as `pub_info.teamLevel`.
  The player entity's separate `level` is preserved. Balances and receipts
  stay outside the client roster under `team_progress`.

This branch supplies the save logic, not a mission engine. A normal login
does not earn XP. The native mission completion signals and live HUD refresh
are not implemented here. A separate mission tool must use this server code
or settle its compatible offline checkpoint using the command below.

## Check an offline profile

Close any other writer first. The first command only reports levels, XP and
claim counts. The second credits unclaimed completed missions in the specified
local test profile. Repeating it leaves an already settled file unchanged.

```powershell
python -I server/team_xp.py runtime/gate_db.json
python -I server/team_xp.py runtime/gate_db.json --settle
python -I -m unittest discover -s server/tests
```

Use Python 3.14 for the server tests. They use disposable profiles.
An interrupted write leaves the previous snapshot intact before replacement.
All writers using this version share a lock beside the save. A busy or stale
writer must reload and recheck the reward before retrying. Older builds do
not use that lock. Keep the save and its receipts together.

## Shared mission saves

When the optional [progress store](https://github.com/omegamalkior/Project-Lightkeeper/tree/92d65e2d1dc75fd4440c612945ee4053662e58bf/server/progress)
is installed, use one writer for a checkpoint and its reward.

```python
changed = team_xp.save_mission_with_xp(store.profile, role, definition, record)
```

The store validates the checkpoint, reserves the mission claim and commits
the XP in one transaction. The first award uses the configured costs. With
costs of `[20, 40]`, a 27 XP reward reaches Team Level 2 with 7 XP left.
An existing role keeps its saved rate. A failed credit leaves the previous
checkpoint and balance intact. Do not also call a separate reward writer.

For a validated legacy completion, set `imported_claim=True` only when the
earlier payout is confirmed. Use `False` for a confirmed unpaid import.
Defer unknown cases. Version 1 of the shared journal can record a paid
mission without an XP receipt. Both direct XP awards and settlement honor
that claim for its own role. An unsupported journal stops mission credit.

This adapter is opt-in. The standalone branch has no shared store or
in-game XP display. The tests use disposable profiles.
