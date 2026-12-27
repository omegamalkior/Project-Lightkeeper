# The Sparrow races

`server/races.py`. Client 1.4.64158322, data 202612222252. What the server does, and when, is that of a recorded race (`race_02`, one player against five
bots); the calls and properties are from the client's scripts.

The client has the track, drives everybody, and shows places and times by itself. The server puts the racers and the things of the track there, gives the
start, counts the checkpoints, fills the nitro of the player, tells the bots when they may use theirs, and knows who has won.

## The tracks

`ActivityRuleData.gameplayType` 22. `dungeonQueue` has the dungeons that can come, and how often each does. `DungeonData.startEvent` names the level script.

| Activity | Dungeons | Level scripts |
|---|---|---|
| 2200101, 2200201 | 340201, 340202, 340301, 340302 | `race_02`, `race_02_charge`, `race_01rain`, `race_01rain_crush` |
| 2200301 | 340501 | `race_snowball` |

All five are built alike:

| In the level script | |
|---|---|
| `BornPoint` | the six places at the start |
| `MonsterAIPath` | six ways for the bots |
| `SparrowRaceCheckPoint` | 29 or 21, numbered by their names (as in `Ets2Data/SparrowRaceCheckPointData`) |
| `NitrogenBottleGroup` | nitro. It only has one place for each group. Where the bottles of a group stand the live server sent: in the server are those of the recorded track, elsewhere a row of four across the track is ours |
| `LaserEntity` | fans with beams. How fast they turn was the live server's: 45° a second |
| `SparrowLauncher` | throws a Sparrow over a gap |
| `OfflineSRFuncPoint` | the points where one comes back (`复活点`), and the beginning and the end of a corner (`入弯口`, `出弯口`). The client creates them by itself, as the belts that make one faster (`OfflineAccelerateBelt`) |
| `Monster`, `BatchSpawn` | the Vex beside the track. Who stands in a `BatchSpawn` was the live server's: those of the recorded track are known, four Goblins at each spot of the others are ours |

`SparrowRaceData` has the rules: two laps (`totalCircle`), 300 s at most, 30 s more after the first one is there, and the first three win (`winLimit`).

## The way to the start

| | |
|---|---|
| `Gameplay.SetGamePlayWithRecruitment(id, True)` | he wants to race. `Gameplay_activityState` 1, `Match_confirmTime`, `Match_matchCount` |
| found | `Match.MatchSuccess()`, state 12. The live server looked for others for 50 s before it took bots; this one takes three |
| state 3 | `Match_matchDungeonNo`: the client draws the track (`SRRandomMapUI`, only the first time). Then he chooses his Sparrow (`MatchMainUI`): `Match_isMatchStart`, `Match_roleDict` with all six (in one camp, as long as they choose), `Match_avatarState` (1: ready). After 50 s the client says by itself that he is ready. The screen fails without the talents of the Great Expedition that every player has (`Trove_cardPages`) |
| `Vehicle.PutOnRoleVehicle(item, role, everybody)` | he takes this one. `Role_roleData[role].dresses.vehicle`, `Dress_dressData.vehicle`, `Vehicle.OnRoleVehicleChanged(item, role)`. The name is worked out: it fits the number that the client sent, 1567368857 (`tools/rpcguess.py`) |
| call 1471176202 `(1)` | he is ready: state 4, and three seconds later he travels, with everybody in `matchData`, `reason` "matchstub" |
| `Match.SyncMatchLoadingProgress` | how far each one is. `Match.MatchLoaded()` closes the loading screen |

## The race

`SparrowRaceDataEntity` holds it: `gameStage`, `startTime`, `endTime`, `finishRank`, and `avatarSRInfo` with a record for each racer.

| `gameStage` | |
|---|---|
| 1 | the film, 17 s. The Sparrows stand at the start already |
| 2 | 3, 2, 1. 1.2 s before the start the bots get under way: `Vehicle.StartAutoPilot({pathID, mode 1, storylineName, targetID})` |
| 3 | they race. `endTime` is 300 s later |
| 4 | the first one is there: `firstFinishTime`, and `endTime` is 30 s later |
| 5 | all are there, or the time is up (`timeOut`) |
| 6 | the result, two seconds later: `Dungeon.Succeed({...})`, with `avatarInfo[id][117]`, the time of each one |

Everybody has a camp of his own: the player 115, the bots 101 to 104 and 116. A bot is an entity `Robot` on a `MonsterVehicle`. The player's client drives it
(`SparrowRace_mainPlayer`, `Vehicle.SyncMainClientIDByServer`), so what the server wants to say to a bot goes to the player: `ForwardRPC(bot, call, [...])`.
The player's own one is a `SparrowVehicle`; `FixedValidPosFromServer({position, y})` puts it into its place (`y` is the direction, in radians).

| Call of the client | |
|---|---|
| `AvatarTrigger()` of a checkpoint | the player is there: `curPointIdx`, `lastPointIdx`, `checkPointPassTime`. When 0 follows the last one, `circles` goes up, and with the second lap he is at the finish (`finishTime`, `finishRank`) |
| `SparrowRace.UpdateRobotRebornPoint(n)` of a bot | the same for a bot |
| `SparrowRace.PassFuncPoint(key)` | he passes a point: `lastRebornEntityKey`, or the beginning or the end of a corner (`connerAvatars`) |
| `SparrowRace.PerfectConnerFail()` | he has made a mistake: this corner does not count |
| `SparrowRace.PerfectStart()`, `FlyInAir(on)`, `OnPickUp(who, n)` of a group of bottles | nitro, see below |
| `SparrowRace.PassAccelerateBelt(key)` | buff 1100155 for a second, and `vehicleExSpeedFactor` + 0.4 |
| `SparrowRace.ChangeRobotVehicleConfig(on, why)` of a bot | it uses its nitro, or has none any more: `Vehicle.ChangeVehicleConfig(n, why)`, `n` = 11 + 3 · `SparrowRace_botLevel`, and one more with nitro |
| `SparrowRace.ResetRoute()` | the button that puts him back on the track; the client also calls it when he falls off. Not in the recording: he goes to the last point he has passed (`rebornYaw` is the direction there), and `SparrowRace_resetingRoute` is on for `resetTime` seconds |

The door in the middle of a race is `Dungeon.OnPlayerExitDungeon`, as in a strike. On the way out the player needs `OnTeleportOut` too: otherwise the display
of the race stays on the screen.

`AddNosPercentInRace(percent, why)` fills the nitro. How much there is for what is in `VehicleParams`, so it depends on the Sparrow: `perfectStart`, `pickBottle`
(it is back after 30 s), `perfectTurn` (a corner without a mistake), `stayAir` (more than about 1.5 s in the air) and `killMonster`.

## Which Sparrow

`DressData.vehicleID` says what an item looks like. Everybody has 6000001 from the beginning (`Dress_vehicleBag`), as in the recordings. Each character
rides his own; the server keeps it in `runtime/gate_db.json` (`sparrows`), and it counts in the open world as well.

## Ours

The names of the bots, the row of bottles and the Goblins on the other tracks, and that nothing hurts the player or his Sparrow during a race. A checkpoint
counts if he has not left out more than three.

Not there yet: the snowballs and items of the winter race, other players, and the ranked race with its seasons.
