# Other players in the same place

`server/others.py`, tested by `tools/test_others.py`. Whoever is in the same place (a place of the open world, such as Haven; a mission is the
player's own) is an entity of the class `Avatar` for the others. Seen in the game on 2026-12-26 with two clients (Season 7) on one PC:
each shows the other in Haven with body, clothes, weapon and name, and neither reports an error. Before that with somebody who does not exist
(`DRGATE_GHOST=1`), who also walks.

For two clients, start `drloader` twice with the same `--server` and `--dump-root`, but each with its own `--data-root`. The save needs two characters: the
first window asks which one, the second gets the one that is left. A character is only played on one connection, and the last login has it.

- Once a second we compare who is there with who is shown. Coming, going, travelling and a lost connection (15 seconds of silence) are one case.
- Where he is goes on ten times a second, as for an enemy: `update_pos_info` of one is `update_aoi_info` for the others.
- Only the properties in `PUBLIC` go to others, never what a player owns.
- Without a weapon, the client shows his name and his dot on the map, but no body: it waits for `EventDoSetWeaponOnReady`. Of others, it takes the
  weapon from `Equip_weaponUid` {slot: uid} and `Equip_showWeaponItems` {slot: {weaponID, dyeColor}} (`EquipComponent.GetEquipDataByUID`).
- What he does (`EntityState`) the client says with `State.Handle`, `EnterState`, `LeaveState`, `SuspendState`, `ResumeState` and `HandleByList`; for
  the others there is `State.HandleFromRPC`, `EnterStateFromRPC` and so on.

Not there yet: abilities, Sparrows and emotes of others, enemies that are the same for all, and fireteams. Who comes later sees a player standing, whatever
he is doing.
