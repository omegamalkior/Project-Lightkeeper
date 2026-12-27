# The Realm of the Nine

`server/nine.py`. In the client it is `DungeonCrawl` (`Client/Addons/Labyrinth`), dungeon type 14. One player goes from room to room and chooses
a perk after most of them. There are four kinds (`ActivityRuleData.gameplayType`): 2 "Singularity: Order", 3 "Singularity: Chaos", 4 "The
Expanse" and 39, an event for Halloween. The first three work: Order with its twelve towers, `2000107` to `2000118`; Chaos, `2000301` (Normal),
`2000305` (Heroic) and `2000306` to `2000309` (Adept); and the Expanse, `2000501` to `2000548`, four rows of twelve towers.

| Table | |
|---|---|
| `DungeonCrawlData[tower]` | the groups of pools (`groupList`), the pool of the boss (`boosLpool`), how hard each level is (`combatSceneId_N`, `bossCombatSceneId`), the pools of perks by level (`perkpool`, -1: none) and that of the first ones, `endHall`, `scoreTime`, `reviveTime`, `dieAddTime` |
| `DungeonCrawlGroupConfData[group].lpool` | the pool of rooms of each level |
| `DungeonCrawlLevelData[pool][room]` | `weight`, `isUse`, `levelType` (`UConst.DCLevelType`: 1 a fight, 4 and 44 something to capture, 9 the boss, 99 the hall), `taskArgs` and `rageArgs` (seconds) |
| `DungeonCrawlPerkData[pool]`, `DungeonCrawlPerkUpData[perk].perkList` | the perks of a pool, and what one becomes when he takes it again |
| `GameplayModifierData[perk]` | its texts and its numbers (`params`) |
| `GameplayRewardData[tower]` | `Normal` (`first_replace` at the first time, then `default`), `DC_BasicTower_Silver`, `DC_BasicTower_Gold` |

A room is a dungeon of its own with a level script (`500427_08H_S`): a `BornPoint`, groups of enemies (`BatchSpawn`) whose names begin with the
number of their wave, the boss (`Monster`), and a `DungeonCrawlPortal`. Who is there is in `DungeonMonstersData`; who stands in which group is
worked out as in the missions (`docs/missions.md`).

## A run

The entity is `LabyrinthDataEntity`: `towerID`, `gameplayID`, `dungeonNo`, `curLevel` (from 1 on), `groupList`, `stage` (1 it runs, 2 cleared,
3 lost), `startTime`, `endTime`, `totalTime` (of the rooms before), `taskArgs` `{1: seconds until the enemies are enraged, 2: and from then on until
he dies}` (enraged enemies hit twice as hard, as the client tells the player), `initReviveTime`, `reviveTime`. The client works out the pool of a
room from `curLevel`, `groupList` and `dungeonNo`.

1. The player is in the room. When he first touches the screen the client calls `TimeStart` on the entity, and the server sets `startTime`.
2. All are dead: `endTime`, then `stage` 2. The portal gets `isEnable` 2 (`nextLevelPoolNo` and `nextDungeonNo` say what it looks like).
3. He flies into it. The client calls `DungeonCrawl.StartPerkChose()`. The server sets `DungeonCrawl_teleportState` 4, `chosePerks`
   `{perk: the form that he would get}` and then `perkChoseTime`, which opens the window.
4. `DungeonCrawl.SelectPerk(perk)`: `hasPerks[perk]`, `perkChoseTime` 0, `teleportState` 5, and the journey to the next room. There
   `teleportState` is 0 again.
5. After the boss comes the hall (`500203`, `curLevel` one more than there are rooms) with three chests, for the first clear, for silver and for
   gold. The level script has each of them three times: it can be opened, it cannot, and it is open. `Dungeon.Succeed` shows the result.

The door asks whether he wants to go on later: `DungeonCrawl.OnPlayerExitDungeon(True)`. The page then offers it for the towers in
`DungeonCrawl_syncProgress` `{tower: {curLevel}}`, and calls `RestoreProgress(tower)` or `ClearProgress(tower)`. `DungeonCrawl_record`
`{tower: {levelRecord, finishScore}}` says what he has done.

## Rooms with something to capture

`server/zones.py`. The third, the sixth and the ninth room of the third tower are such rooms, and a recording shows how they go. The level script has
an `OccupyPointPVE`, or several.

- One place (`levelType` 44): 1.5 or 1.7 percent in a second while he stands in it. At 50 percent it stops (`statusCode` 2, the message `dc01016`)
  until the elites who come then are dead (`dc01015`).
- Three places (`levelType` 4): 4 percent in a second, one after the other (`dc01004`).
- The enemies come with the percents. The names of their groups begin with the number of the phase or the place.

The client counts on by itself from `CProgress_point`, `_rate` and `_refreshTime`. It shows its bar only if the player has been added to
`entityIDList` with a list change, and `statusCode` comes after that. When all is captured the room is over.

The rooms `500405`, `500438` and `500508` are as recorded: who comes, where and when. For others with such a place (`500430`, `500436`,
`500556`) that is worked out from the names. Rooms of these types without an `OccupyPointPVE` in our files stay fights.
Of the ordinary rooms `500319`, `500323`, `500432`, `500513`, `500535` and `500543` those stand in each group that were seen there
(`server/seen.py`); only groups that nobody met in the recording are still worked out from the names.

## Chaos

Nine rooms, drawn anew for each run from the pools `9991` and `9992`, the third, the sixth and the ninth with an elite. After these three he comes to
the Chaotic Space (`509902`, `levelRewardConf`), which has the same `curLevel` as the room before. The data entity has `chaosLevel` and
`chaosDifficulty` too, and the client shows the first one. The hall's level script has two portals, one to the next room and one to a boss (pool
`boosLpool`), an `ExitDungeonEntity`, a `DCChaosAgainEntity` and chests. Behind the boss
is a last hall (`endHall`, `500291`) with a chest, a way out and a portal that offers to begin again, as the `DCChaosAgainEntity` does. The game's
own question says how: with the abilities that he has, without more gifts, and the enemies do not become stronger. The client then ends the
interaction with the entity, or calls `DungeonCrawl.ChaosAgain` from the portal.

He has two perks from the start, `DungeonCrawl_chaosDailyPerk`; the page shows them too. How hard a room is comes from `chaosCombatSceneID` for Normal
and Heroic (three rooms each), and from `ActivityRuleData.combatSceneId` for Adept.

## The Expanse

| Table | |
|---|---|
| `DCRoleTowerData` | the four rows (`gameplayList`) |
| `AbyssTowerData["101"][tower]` | how hard each room is (`combatSceneId`: a scene, and for how many rooms), the halls (`levelRewardConf`), `challengeEnvs`, `seed`, `reviveTime` |
| `AbyssChallengeEnvData[env]` | the rooms 3, 6, 9 and 10 (`customLevel`), the perk from the start, the pools of perks for the other six |
| `GameplayRewardData[tower].Normal` | `abyss_lv_3`, `abyss_lv_6`, `abyss_lv_9`, `abyss_lv_10` |

Ten rooms. After the third, the sixth and the ninth there is a hall (`500205`) with a chest, and after the last one another (`500204`). `groupList`
is a list of `[pool, dungeon]` here, one for each room. `DungeonCrawl_abyssRecord` `{tower: [rooms done, ?, seconds]}` has the towers that are
open: the first one of each row, and each one behind a tower that he has done. `DungeonCrawl_abyssEnvDict` is `{tower: env}`.

## The perks

`server/gifts.py`. What a perk does is from its text, how much from `GameplayModifierData.params`: `num_…` as it is, `cnum_…` damage, which the
client multiplies with `DungeonCrawl_perkDamageRatio` in the texts. 65 of the 82 perks of the three do something:

| They have to do with | Perks (the first form) |
|---|---|
| how hard a hit is | `tp053` `tp062` `tp068` `tp071` `tp080` `tp089` `tp095` `tp304` `tp317` `tp320` `tp323` `tp341` `tp350` `tp367` `tp441` |
| poison | `tp050` `tp211` `tp332` `tp335` |
| gravity | `tp111` `tp114` `tp117` `tp120` `tp123` `tp370` |
| comets | `tp056` `tp209` `tp396` `tp399` |
| fire | `tp407` `tp410` `tp413` `tp416` `tp419` `tp422` |
| shock | `tp444` `tp447` `tp450` `tp453` |
| chains of the Void | `tp459` `tp462` `tp468` `tp471` |
| the slash | `tp425` `tp428` `tp431` `tp434` `tp437` |
| arrows | `tp474` `tp477` `tp480` `tp481` `tp484` |
| shockwaves and shields | `tp074` `tp326` `tp380` `tp383` `tp389` `tp392` |
| others | `tp307` `tp310` `tp311` `tp314` `tp347` `tp440` |

The others can be chosen but do nothing: `tp065` `tp206` `tp456` `tp465` (abilities come back sooner), `tp104` `tp107` `tp216` `tp338` `tp344`
(rate of fire, magazines and speed, which the client works out), `tp301`, `tp353`, `tp354` `tp357` `tp360` `tp363` (explosions), `tp386`, `tp402`.

## What is ours, and not there yet

- The perks: one sees the numbers of what they do, but no comets, arrows, fire or chains, and gravity does not pull anybody. The damage grows as
  the weapon in his hands has (`perkDamageRatio`). How the comets and arrows find their targets, the width of the slash, how much poison there can
  be (ten times), and that everything which makes one hit harder is added up.

- The Expanse: rooms 1, 2, 4, 5, 7 and 8 are drawn from the pool `9991` with the `seed` of the tower. It has one, so they were always the
  same, but not these. That a character can be used in one tower only, and the ranks, are not there.
- Chaos: that the chest is in the last hall before the boss, and one more behind him; which rooms and which daily perks are drawn. The portal to
  the boss is there with a chance of 50 percent, 25 more each time that it was not and 50 less when it was (`DC_CHAOS_BOSS_*` in the
  client's constants; how they were used is a guess). The trader, the pact and the perk upgrades in the Chaotic Space are not there.
- The perks of Order are as recorded: after a room three new ones of its pool, by weight, and one with a `frontPerk` only to him who has that. After a
  room without a pool (-1: the third, the sixth and the ninth) two of his own, one step better. That the two are drawn at random is ours. In the
  recording the first perk is chosen too, from a window with only one, and the journey goes on behind the window; here he has it from the start, and
  leaves when he has chosen.
- Chaos and the Expanse: three perks are offered, as the weights of the pool say, and none that cannot get any better.
- REFRESH (`DungeonCrawl.RollPerk`) draws again from the same perks, those that were not offered before first. The time to choose goes on, and
  `curPerkRollCnt` counts it. That it works once for each window is ours; if nothing else can be offered, it costs nothing.
- What he has captured does not get less when he leaves the place.
- Of a wave with more than 14 enemies the others come when the first ones are dead. The waves in the room of a boss are his help.
- When the time is up he dies, and the countdowns begin again when he is back; the room stays as it is.
- RESET STAGE in the window of the door does nothing. The event and the shop are not there.
