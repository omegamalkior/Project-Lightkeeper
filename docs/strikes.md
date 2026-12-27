# Strikes

How a strike runs in the client, and how `server/strikes.py` runs it. The first one is **The Pit** (dungeon 300301, map
3003), alone, from the menu to the chest. Client 1.4.64158322.

## Who has what

The client has the map, the **level script** (`JSS2`: every door, effect, enemy group and return point by name, with its
place), the texts, the film, the music and the skills of the enemies. It does not have the **course**: what comes when, how
many, and when a door opens. That ran on the live server.

So the course is written down in `COURSES`, one step after another, from a recording of the live strike
([recordings.md](recordings.md)). What the recording does not show is ours, and marked so in the code.

Three more strikes and three operations are read off a video ([below](#strikes-and-operations-from-a-video)). The others have neither. Their course
is worked out from the level script, with guesses ([below](#the-strikes-operations-and-raids-that-nobody-has-recorded)). A recording, from the start to the chest, would
replace those guesses with facts. The live servers close on February 21, 2027. After that nobody can make one.

## Getting the data

`tools/gamedata.py` makes everything, as for the other enemies: with `DRGATE_LEVELS=1` the client also loads the level
scripts of the strikes and the skills of their enemies. Without the script of a strike, the client says that it is not
available, and the server's log says why.

## From the menu into the strike

| Client | Server |
|---|---|
| `Gameplay.GetMatchHealth(id)` when START MATCHING is tapped | `Gameplay.GetMatchHealthCB(id, status)`. With 1 (few players) the client asks whether to post a listing |
| `Gameplay.SetGamePlay(id, True)` | `Gameplay_gameplayID`, `Match_confirmTime` and `Gameplay_activityState` 1: "searching" |
| | `Match.MatchSuccess`, state 12, then `Match_avatarState`, `Match_confirmDict` and state 2: the window with READY |
| `Match.ConfirmOperate(True)` | `Match_avatarState[player]` 1, state 4, then the journey |
| `Match.CancelMatch()` | state 0 |
| `Match.ConfirmOperate(False)` | `Match_avatarState[player]` 2 and state 0. The client shows who has declined and closes the window after 3 s |
| `Match.SyncMatchLoadingProgress(percent)` | the same back, as `{player: percent}` |

`ActivityRuleData` says which dungeons an activity has, and how hard they are (`combatSceneId`); a playlist lists its
activities. The Pit is 1300201 (Normal) and 1300202 (Heroic). `team()` gives the player a fireteam of one. The client only
takes that when the player is created, and `teamJoinList` has to be a list.

The journey is `OnTeleportOut` with `isMatchEnter` and `matchData` (it closes the menu and opens the loading screen), and
then `OnTeleportIn` as always. `Match.MatchLoaded` closes the loading screen. Two things to know:

- The **film** (`startMovieData` in `DungeonData`) has to be in `Movie_curMovie` before that, set as a whole. The client then
  plays it by itself, and `Movie.PlayMontageOver` says that it is over, or skipped.
- After `OnTeleportOut` the client does not show the player any more until he is teleported once more, when the loading screen
  is gone. So the strike begins with a teleport to the start.

## The course

A step is a dict. Its comment in `strikes.py` has all keys; the main ones are `text` (the objective: the client looks it up in
its own language), `enemies`, `events`, `back` (where the player comes back) and what ends it: an area (`go`), the enemies,
the orbs, a time, or the boss.

- **Enemies** come at a time, when the player enters an area, or when others are dead. `State` *Born* (51) shows how: out of a
  door (4), or with a jump over an edge (3), in so many seconds.
- A step ends when its enemies are dead, but not always all: `left` and `until` are from the recording.
- **Areas**: the client has their middle, but not their size. Where it is known, it is from where the recorded player was.
- **The objective** is an entry of `Task_taskUIControlNodes`. `style1_type` 3 gives it a counter.

## Things in a strike

`create_in_space(class, properties)` with the name of the script (`belongEtsName`) and the key of the thing (`instanceID`,
`entityKey`; for a group of enemies `belongSpawnKey`). The client has the rest.

| Thing | Class | How |
|---|---|---|
| Door | `EffectDoor` | `Status_state` |
| Ray between two things | `LinkEffectMgrEntity` | which ones is in the script; `takeEffectID` -1 |
| Orb | `InteractWeaponEntity` | carried: `Interact_carryOwnerID`, and the player gets a weapon for it and other buttons (`SkillLiteTransformData`) |
| Terminal | `InteractSubmitorEntity` | `Status_state`, `Interact_open` |
| Lid of the shaft | `AnimationEntity` | `beginTime`, then `action` "AnimationOpen" |
| Middle floor | `BrokenFloor` | `Status_state` 4 shakes, 3 breaks |
| Air that slows down a fall | `BufferZoneEntity` | `Speeds` |
| A model of the map that has to go | `modelVisibleDict` of `DungeonStrikeDataEntity` | then its `OnModelVisibleChange()`. The player needs `aoiLevels` [0] |
| Chest | `UniversalTreasureBox` | `Dungeon_canPickReward` lets the player open it |

**Floors that hurt** (`hurts`): the electric lid, as long as it is shut, and the poisoned water at the bottom of the shaft.
The script has them as areas (`伤害电流`, `伤害毒水1` to `7`). How much they hurt is ours.

**The boss** (`Boss`) does one thing after another: `fight()` is a generator that yields how long it waits. His skills are
timelines (`MonsterSkillData`) with frames that wait for the server, see port.md, "Fights". `protectedParts` makes him
immune. When and how often he does what follows the recording; with a third of his health left he calls six Servitors.

**Exploding Shanks** fly to the player and burst. All of that was the server's: `State` 222 with their skill, one second
later 396 ("last words"), buff 1103, which shows the explosion, and 0.17 s later 50 (dead) with `dir` 4. It reaches 5 m and
sets off others. What it costs the player is ours: nobody was hit in the recording.

## The end

`Dungeon.Succeed({...})` gives the result: the MVP, the time, and in `avatarInfo` the numbers of each player. They have the
numbers of `ResultTypeData`; what the screen calls them, and what is in the recording:

| Number | What |
|---|---|
| 1001, 1002, 1003 | damage to common enemies, elites and bosses. By `numericTier`: 1, 2 to 4, 5 and 6. In the recording 1003 of the whole team is the health of the two bosses, to the point |
| 2001, 2002 | healing for others, and for the player himself |
| 3001, 3002 | damage taken. The recording has only the first; the second one is "by shield" |
| `entryTypeDict` | the sums: 1 damage, 2 healing, 3 damage taken |
| `recordResultData` | the best the player has ever had: the same three, and `totalTime` |

The chest holds `GameplayRewardData[activity].Normal`: `first_replace` at the first time, then `default`. With
`Gameplay_activityState` 0 the player can start the strike again from there. `Dungeon.OnPlayerExitDungeon` is the way out,
`Gameplay_finishGameplays` counts.

On top come XP and Glimmer for the Energy that an activity costs: `Energy_Reward_<focusFactor>` (`GameplayRewardData`, `RewardDetail`). The
character gets that much proficiency too. A recording of a strike shows how it goes (`rewards.Rewards.won`):

- `Role_roleData[role].proficiency` and `proficiencyLevel` (`RoleProficiencyData`), and `Dungeon.GameplayAddProficiency(50, 20)` for the page
  with the character in the results. What the 20 were for is not known; we send 0.
- `Item.OnReceiveBoxItems(chest, {reward: {type: ...}, "Energy_Reward_50": {type: ...}})`, which the client confirms with
  `Item.EnsureReceiveBoxItems(chest)`.
- `Dungeon_rewardInfo` `{"Strike_Normal": {itemDict, equipData: {weapon: level}, moduleData}, "Focus_reward": {...}}` and
  `Dungeon_rewardDone` 1: the page with the rewards. They are empty again when he leaves.

Some activities have a better reward a few times a week (`server/highs.py`): `GameplayRewardData[activity].Normal.weekly`, instead of
`default`. The rule is in the client (`GameplayUtil._GetGameplayNormalRewardImp`), and the recording fits: `Strike_Heroic_high`, and
`Gameplay_highRewardDict.1 = 19` afterwards.

- `Gameplay_highRewardDict` is `{number: how many are left}`. An activity has its number from `ActivityTierData[gameplayType].highRewardId`;
  `GameRewardControlData` says how often (by reward level) and whether for a day or a week.
- Heroic strikes and operations have 20 a week together, from reward level 101 on, and raids have three from the beginning.
- The reward levels 101 to 110 are those of the season (`RewardLevelCfg`): 101 from team level 81 on, and one more for each stage of the season at
  team level 110. A Normal strike has nothing for them, so there the server gives what level 8 has; that is ours.

The Energy itself is not taken: we have none. A bounty gives proficiency too, 10 for a high-value one and 3 for a common one, as in the recordings.

## Not there yet

- Other players and bots (the shields of the elites are there: `docs/shields.md`). The live server filled up with bots after 14 seconds.
- The real course of the other strikes: that needs a recording.

## Strikes and operations from a video

| Module | |
|---|---|
| `fulminator.py`, `nexus.py`, `foundry.py` | the strikes Fulminator, Nexus Interface and The Foundry |
| `powercut.py`, `hack.py`, `lift.py` | the three operations of "Gauntlet: Blitz": Power Cut, Hack, Lift Chase |
| `breakin.py`, `menace.py`, `tabernacle.py` | the three parts of "Gauntlet: Onslaught": Break In, The Menace Above, Issakis's Tabernacle |

They are lists of steps like those of the filmed missions ([missions.md](missions.md) says how one reads them off, and what a video does not tell).
Each was played once, by three players or by six: Fulminator, the operations and the raid on Normal, the other two strikes on Heroic. The harder forms have the
same course (`missions.STRIKES`) and their own level script, so where that puts another enemy, he is there.

- **From the video**: the goals with their words and titles, their order, which kinds of enemies come where, and at which share of its health a boss
  goes behind his guards or his shield, or flees: Vanok at 55 % (two Servitors), Zephyrus at 77 % (the Sentinel), Tog'urk at 55 % (the troop of the
  Stabilizer), Vognos at 66 and 34 %, Dehlgor at 64 and 33 %, Kalviks at 82 and 50 %, Issakis at 44 %.
- **Things to shoot** (`Script.smash`, the key `breaks` of a step): the lenses of the Nexus, the cores of the Fulminator, the Shield Cores and
  Stabilizers of the Foundry, the circuit breakers of Power Cut (in the first room eighteen, as in the video). They are `Destructible`,
  `DynamicPillar` and `RaidHopeCrystal` of the level script, with `Status_state` 2, and 3 when they break. The client reports the hits on them like
  those on an enemy. How much they bear is ours. After four minutes he goes on in any case. The level script does not say which model they have:
  it is the one of `BaseModel` whose name in the table fits, the lens of the Vex for the Nexus for instance. A `DynamicPillar` has to be there
  closed (1) before it opens (2), or the client does not show it.
- **Power cells** (`Script.fetch`, the keys `cell` and `brings`): the `InteractBuffTransportEntity` of the level script with the prefab
  `Raid1BarrierBattery`, in Lift Chase and in The Menace Above. He takes one like the orb of The Pit and holds it instead of his weapon
  (`SkillLiteTransformData` 10008). When he dies he has to get it once more.
- **Issakis** (the keys `weak` and `core`): eleven weak spots of `MonsterWeakSpotData`, of which one opens, by chance. Nothing else hurts him until it is
  broken. Then his energy core is open. In the raid two players see in other rooms which one it is; here he has to look for the one that glows.
- **The bar of a boss** is at the top of the screen, as in the video (`SetMonsterHpUI`).
- **Ours**: how many enemies a group has (so that the sum comes near `DungeonMonstersData`), how near one has to come to a goal, and when the
  helpers of a boss come. One player has the same enemies as three or six.
- **Passcodes** (`codes.py`), in Hack (one in each of three rooms) and in The Menace Above (at the gate and in both control rooms). A big screen
  (`RaidHopePortalScreen`, two parts: the back and the sign) shows a sign out of an outer and an inner figure (`graphicTag`, `graphicPointTag`),
  and every terminal (`RaidHopeOperationDesk`) has a screen of its own (`GraphicTagEntity`). In Hack the right one shows the same sign. In
  the raid each shows only a part (`halfPatternFlag`: 1 inner, 2 outer, 3 all), and the two that make the sign are right. All that is as in the video.
  `Status_state` of a screen: 4 the sign, 2 it is right (green), 3 it is wrong (red); of a terminal: 5 a blue ring, 7 a red one. The signs are
  drawn by lot. Ours: how long a wrong terminal stays red (3 s), that the order does not matter, and that the sign stands one metre
  in front of the place that the level script gives, because there the client shows it behind the big screen.
- **Scorch Cannons** (`Acts.leave`). Where a Scorch Vandal dies his cannon lies (`InteractWeaponEntity`), as the objectives and the level scripts say.
  He takes it like the weapons of Shifting Gates (`SkillLiteTransformData` 10004, the weapon `o1027`), and one hit breaks a circuit breaker or a
  crystal. It is gone when he dies or when there is nothing more to break. Ours: that any other weapon breaks them, too, only slower, and that
  the cannon has a whole magazine (99).
- **The prisms of the Nexus** (`Acts.leave`, too). The Minotaurs of this strike (`Strike3_Vex_Minotaur`) leave a `LaserPrism` (form 10009, the weapon `o1031`):
  100 bullets, no reserve, and 40 s, then it is gone (`pickedLifeTm` in the level script). He keeps it when the last lens is broken, as in the
  video. The blue box around the big arm (`锁定罩特效`), how it bursts, the arm that turns to glass and falls apart (`ArtModelMgrEntity`,
  `takeEffectID` 0 and 1: its groups), the stream of data where he goes on and the light that holds Zephyrus are things of the level script; when
  they are there is from the video (`sets`, with `GONE` for what is not there any more). Ours: that eight hits break a lens (in the video each
  cost about as many), that every other weapon breaks them, too, and that the mark over a prism has no hand in it.
- **The tunnel of the Nexus**: five belts that speed up the Sparrow (`AccelerateArea`; the client does that) and three fans of beams (`LaserEntity`).
  They turn by 45° a second, clockwise for him who comes, as in the video. The level script does not say that. Whether a beam hurts is not known.
- **Hot ground** (the key `bursts`). When a Stabilizer in the room of Tog'urk breaks, the platform in front of it gets hot and stays so (`左灼烧范围特效1`
  and the others). It costs 110 every half second; in the video it was 100 to 130. Ours: how far it reaches (10 m) and the warning of 1.5 s.
- **What one sees** (`sets`, `Script.about`): the steam over the vent of the Foundry and the air that rises, the current that Vanok draws out of
  the towers, the one that comes out of their cores when his Servitors are dead, and how a core breaks. The effects and their places are in the
  level scripts. When they are there is from the video for the vent, the current and the cores, and ours for the rest.
- **Break In**: two consoles (`RaidHopeAltar`, `Status_state` 1 a white beam, 2 captured, blue), the Access Key (`RaidHopeKey`: InteractData 41 and
  buff 1000028) and the drawbridge (`RaidBuildingBridge`: 1 up, 2 down, with `changeStatusTime`) that comes down when both consoles are captured. Who
  has the key gets through the big round doors (`FilterDoor`: 1 not there, 2 closed for everybody, else open for the buff in `canPassBuffID`, which
  the level script leaves out). At the end the gate rises (`RaidHopeDoor`: as soon as it has a state). Ours: a console is captured as soon as one stands
  on it, and he loses the key when he is over the bridge.
- **The control room of Fulminator** (`Script.capture`, the key `zone`): the `OccupyPointPVE` of the level script. He has to stand in its ring (5.5 m)
  for 55 s, as long as it took the three in the video. The client shows the bar. That what he has does not get less when he leaves is ours.
- **Slag** (`orbs.Slag`, the key `slag`), the "bomb" of The Foundry. The Colossi and the Centurion whom the level script calls "掉球怪" leave it when
  they die: an `InteractMissileEntity` with the prefab `genakurongzha`. He carries it (`SkillLiteTransformData` 10012) and throws it, as the orbs of
  the Leviathan ([leviathan.md](leviathan.md)); at a Shield Core or a Stabilizer it breaks that. Ours: slag that hits nothing is back after 15 s, any
  other weapon breaks them, too, only slower, and it counts as a hit when it ends in the middle of a core without the client calling it one.
- **High-voltage lines** (`GroupingRayTrap`, 1 off, 2 on) in The Menace Above and in Lift Chase, as in the video. The client says all the time while
  he is in one without a power cell (`TriggerInTrap`). What that costs is ours: 150 every half second, like the lid of The Pit. So is when they go on.
- **Messages** (the key `message`): what appears at the top of the screen, such as "Gate opened" (`MessageData`). Four of them can be read in the
  video. The others stand next to those in the table, and where they belong is our guess from their words.
- **Not there yet**: the last fight with Kalviks is at the top, not on the way up. The elevator of the raid that one charges is
  missing, Break In has none of its time limits, and nobody has to help him.

## The strikes, operations and raids that nobody has recorded

"The Pit" has its course from a recording (`strikes.COURSES`). For all others `missions.plan` works one out from the level script, as
for the missions ([missions.md](missions.md) says how, and what of it is a guess). That covers the kinds of
`ActivityRuleData.gameplayType` in `missions.TEAMS`: strikes (8), operations (5), raids (6) and their harder forms.

- The way in and the end are those of "The Pit": the search for a fireteam, the film at the start, the result, the chest
  (`UniversalTreasureBox` of the level script), CHALLENGE AGAIN and the way out. In between the story runs as in a mission (`Prologue`).
- A form without a list of enemies (`DungeonMonstersData`) takes that of a dungeon with the same level scripts, or in the same space
  (`listed()`).
- The order in an operation is that of the names: "2楼" (floor 2), "P2", "房间2" (room 2), "刷怪笼2-" (cage 2), and in each of these parts
  "波次3-1" (wave 3). The return points are called "阶段3" (phase 3). A boss comes at the end of his part, and the greatest one at the end
  of all, or the one at the chest if there are several (`ending()`). Where a boss belongs is ours.
- The strike 300902 is left out: its map was never published (`SpaceData.notPublished`), and the client has no page for it.
- About 50 of these activities have no page in the client (`ActivityShowInfoData`). No menu leads to them. If the server starts one all the
  same, the client stops at the loading screen.
- **What makes them special is missing**: the phases of the bosses (they fight with skills of theirs, see "Fights" in `port.md`), plates,
  orbs, and the tasks of a raid that need several players. Nobody knows the rules of those from the client alone.

## What is open in the menu

The client works that out by itself, from the schedules of its tables (`ScheduleData`). Some of them count the days since the server opened:
"4,[ST]09:00:00" is the fourth day at nine. The server says when that was with `ServerOpenTimestamp(time, zone, "")`, right after it has
created the player: the client asks its schedules once and remembers the answer. Without that call it takes today, and the raids ("Gauntlet:
Onslaught", schedule 326001) stay locked. We say 2025-08-28, the day of the worldwide release (`gate.OPENED`).

Some entries of the menu stand for another activity every day (`gamePlayListRotate` in `ActivityRuleData`): the raid and its hard form, one
operation and one strike for experts. Which one it is, the client reads from `Gameplay_rotateGameplay`, `{entry: activity}`. Without it, it shows a
page without a name and says "Unavailable at the moment". The page counts down to the next change, at the daily refresh. The order in which they
come is ours, and who plays past that hour has the old ones until the next login.

## The Legendary Campaign

`ActivityRuleData.gameplayType` 27: sixteen missions of the story in a hard form, alone. They have their own level scripts and run like the
strikes that nobody has recorded.

| Property of the player | |
|---|---|
| `Gameplay_legendMissionList` | the pages that are open (`entranceID`). Without it the page only says "LOADING" |
| `Gameplay_LMTaskDict` | the two times to beat, under 7 and under 10 minutes: 0, or -2 with the reward (`UConst.LMTaskState`). Four missions share theirs |
| `Gameplay_lmWeeklyItemLimit` | the Infusion Cores of this week by page. Until there are twelve, there are more of them in the chest (`GameplayRewardData`, `weekly`) |

- The state of the mission is a `DungeonLegendaryCampaignDataEntity`. `gameStartTime` starts the clock on the screen, `gameEndTime` stops it.
- `reviveTime` is how often the player can still come back: two times (`DungeonNumericalData` 35, `wipeOutLimit`). After that
  `Dungeon.Failed` with a result like that of `Dungeon.Succeed` ends the mission.
- **What is ours**: all sixteen are open from the beginning. The rewards for the times come by themselves with the result, no recording shows how
  the live server gave them. A fall does not cost a revive, because we do not know every platform. The special enemies ("Shinkas") are missing.
