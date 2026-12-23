# Team XP and mission receipts

The current reward reader uses `avatar.teamLevel` and `avatar.teamExp`.
The roster also reads `pub_info.teamLevel`. Character level, the selected
character and season progress are independent. The optional XP adapter keeps
the three Team XP fields consistent when it issues a new credit. It leaves
the existing reward handler and player creation path unchanged.

## Choosing a writer

- Normal rewards already call `Rewards.give`. Do not also pay them through
  the mission adapter.
- For a validated local mission, call `save_mission_with_xp` with the shared
  profile and the current table. This requires the separate progress package.
  The checkpoint writer owns the claim and the disk transaction.
- For isolated data, `award` returns a new snapshot on first payment. A replay
  returns the input object, even if the amount has changed. A stable event ID
  belongs to one role. A paid mission import can carry just the shared claim.
- Use the shared writer for managed profiles. The standalone inspector takes
  a file path and is read-only by default. Its optional `--settle` needs a
  trusted definition, the mission loader and the shared checkpoint validator.
  A step number and an unlock marker alone cannot prove completion.

```python
changed = team_xp.save_mission_with_xp(
    profile, role_id, definition, checkpoint,
    levels=rewards.team_levels(),
)
```

The caller must validate eligibility before submitting a checkpoint.
Use `imported_claim=True` only for a verified paid import. Passing
`False` for an unpaid import lets the checkpoint writer issue its first credit.

## Costs and restarts

Pass the current table on first credit. `level_costs` converts consecutive
integer levels into positive transition costs and excludes the final row.
Each character keeps its saved costs or original fixed rate on later credits.
An unconfigured standalone writer uses a local fixed rate. Configure
`DRGATE_TEAM_XP_CURVE` with a JSON list of costs for a synthetic run without
a table. The mission amount and fixed fallback are local settings
(`DRGATE_MISSION_XP` and `DRGATE_TEAM_XP_PER_LEVEL`).
Surplus XP remains at the cap. A saved null rate without a curve requires
both current character totals. A complete current balance is read once.
An older ledger supplies missing fields only when the overlapping values agree.

## Reproduction

```sh
python -IB -m unittest discover -s server/tests -p "test_team_xp*.py" -v
```

The synthetic table costs 20, 40 and 60 XP. Starting from Team Level 2
with 7 XP, 33 XP reaches Level 3 exactly. Another 60 reaches Level 4.
The tests compare earned values with the current reward reader, exercise
a cold restart and check rejected writes, duplicate claims and role isolation.
The in-process fixture uses inert callbacks. A successful test does not verify
client rendering or install a mission caller.
