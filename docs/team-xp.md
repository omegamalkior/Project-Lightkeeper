# Offline Team XP

The emulator keeps one team per saved role. Switching the selected playable
character within that role keeps its progression. A different role has its own
balance and claim history. This is an offline policy, not a claim about the
original account model.

The default is 100 XP per completed local mission and 100 XP per level. These
are test values. Set positive integer environment variables
`DRGATE_MISSION_XP` and `DRGATE_TEAM_XP_PER_LEVEL` to adjust them. The rate
is saved on the first award for each role. Excess XP carries forward, including
across multiple levels. No seasonal conversion or game-specific cap is assumed.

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
