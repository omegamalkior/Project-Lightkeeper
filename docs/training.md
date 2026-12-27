# The Training Ground

A hall of its own (`SpaceData` 9982) where a player tries his weapons: he chooses enemies at a console, and a display on the left counts what
he does to them. Server: `server/training.py`. One visit was recorded, of about eight minutes, with seven choices and all three kinds of Shinkas.

## The way in

| Live | Here |
|---|---|
| The members of a clan that has the building go there from the map or a page of the clan. The client calls `Guild.ReqEnterGuildRange()`, and the server brings him to (-57, -11, -124) with `exitSpaceNo` 100101 | There are no clans yet, so the client does not offer that. Bazinet in the Armory has one more choice (`InteractData` 145). The call works as well |

He leaves by the map.

## What stands there

All of it is in the level script `TrainingGround`; `tools/gamedata.py` saves it (whoever made the files before needs `DRGATE_LEVELS=1` once more).
What one can do with it is from the recording:

| Class | What | How |
|---|---|---|
| `InteractEntity` | the console | choice 133, opens the page `ClanMonsterMainUIProxy` |
| `SupplyPoint` | ammunition for the heavy weapon | choice 144, then `Weapon.OnAmmoAdd(weapon, number, 2)` |
| `TrackBall` | four targets over the water | `mechanicsTemplate` `UnlimitedHP_Destructible`: 1,682,500 health, and they never break |
| `GuildRangeSpiling` | the statues of the best players of the clan, by `rankList` | empty |
| `InteractDressEntity` | chairs | as in Haven ([haven.md](haven.md)) |
| `WorldGuildRangeDataEntity` | the state of the hall. Not in the level script; the server creates it | below |

## The enemies

PLACE on the page calls a method of the data entity whose name we do not know (its id is 1265259860):

    #1265259860({activity: {spot: MonsterPrefab}}, 1, 0, False)

There are five spots, 0 to 4, and one can mix the enemies of several activities. The activity (`ActivityRuleData`) says how strong they are:
its `combatSceneId`, and there the fixed `level`, or `maxMonsterLevel`. The recorded player had the highest level.

The server answers with:

1. `aoiLevels` of the player: `[10, 1001]`, and the call `EnterMonsterAoiLevel(0)`. Live he has a copy of the hall for himself from then on.
2. `avatar2level[player] = 1001` in the data entity. Now the client shows the button at the top.
3. The enemies. When there were some already, they go, and `ShowTips("TID_Clan_PY_ShootingRange_Reset_Level", {name})` says so.

The dead do not come back. Three more calls of the data entity: `RequestLeaveAoiLevel` (the button at the top), `RequestClearMonster` (nobody is
there any more) and `RequestResetMonster` (the same enemies again). When the player leaves, or dies and stands up again, all are gone,
`aoiLevels` is `[0, 10]`, and his entry in `avatar2level` is deleted.

## The count

`damStatistics[player]` is a list of counts. The first damage begins one:

| Field | |
|---|---|
| `startTime`, `lastDamTime` | of the first and of the last hit |
| `lastDamage`, `totalDamage` | |
| `weaponDamage`, `baseSkillDamage`, `superBilityDamage` | the total, by what did it |
| `lastDis` | how far away the last target was |
| `finishTime`, `dps` | 30 s after the last hit; the total divided by the time from the first hit until then |

Each field is a change of its own (`set_attr`). A finished count is followed by an empty one at once, and the client puts the finished one into its
history. An empty list is sent with oper 1; with the oper of a map the client does not find the entry, and each change is an error report.

## What is ours, and what is missing

- Ours: the way in; how much a target over the water takes from a weapon (as an ordinary Dreg does); that abilities do nothing to those targets.
- The health of the enemies follows our rule for all enemies (`combat.health`), which leaves out a factor. In the recording they had about a quarter
  less.
- The settings of the page (the gear beside PLACE). Their numbers are probably the other three parameters: the recorded player never changed them.
- What the three calls do is worked out from their names and the texts of the page; nobody used them in the recording.
- The statues, trying the character of another player, and the pillars that charge the Super (`GuildRangeChargeSpiling`): these need a clan.
- Other players: each has the hall for himself.
