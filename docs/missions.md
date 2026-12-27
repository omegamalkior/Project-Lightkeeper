# Missions of the story

How `server/missions.py` makes the course of a mission from what the client knows of it. The first two missions are written
down by hand, from recordings ([prologue.md](prologue.md), [unsheathed.md](unsheathed.md)). All others use this. Client
1.4.64158322, game data 202612222252.

## Who has what

| | Where |
|---|---|
| what stands in the mission, and where: return points, groups of enemies, single enemies | the level scripts of the dungeon (`DungeonData.startEvent`, `runtime/levels`) |
| who fights there, and how many of each kind | `DungeonMonstersData` |
| the films at the beginning, in between and at the end | `TimelineMovieData`, by the space of the mission and by their names |
| where the player begins, and where he goes afterwards | `DungeonData.bornPos["2"]` and `exitPosition`. The first place of the map (`SpaceData.location`) is not always one where one can stand |
| how strong the enemies are | `CombatSceneData`, by `DungeonData.combatSceneId`: a certain level (3 in the third mission, 80 from the eleventh on), or that of the player within limits. 998 means that the scene has none of its own; then we take that of the player |
| where one dies or has to turn back | `OfflineLandMineData`; the client watches the areas that the server names (`ClientOfflineLogic_landmineByVolumeMap`) |
| what the enemies can do | `MonsterSkillData`. The client only loads what it meets, so `gamedata.py` shows it 67 of them that have all skills of the others between them (`kinds()`) |
| **what comes when**, who belongs to which group, what lifts, gates and machines do, the phases of the bosses | nobody any more: that ran on the live server |

## How the course is worked out

`plan(dungeon)` returns a list of steps, as `prologue.Prologue` runs them (`movie`, `go`, `fight`).

1. **The way.** It begins at the `BornPoint` of the level script, or at `bornPos` if there is none. The two missions that the player
   rides through begin with his way ("路径-玩家", "玩家路径1"). The return points are numbered by their makers (`复活点3`), or their
   folders are. One that was added later has a high number, but stands where it belongs: `route()` moves such points when that makes
   the way a lot shorter.
2. **The groups.** Many names say to which part of the mission a group belongs, and its wave: `4-第二波近战2` is part 4,
   second wave, fists. In some missions words do it: "approach", "encounter", "void", "crossing" (`STAGES`). If enough of them do,
   that is the order; otherwise the groups come along the way (`order()`).
3. **Who stands where.** The names also say who a group is: sniper, captain, Dreg, exploding. The enemies of
   `DungeonMonstersData` are spread over the groups that fit. A group that is in a recording of the live game has those that were seen there
   (`server/seen.py`), and they are not given to another one. Bosses that have no place of their own wait in the last groups, one in
   each (`cast()`).
4. **Fights.** Groups of the same part and wave that stand close together are one fight, with at most 9 enemies and one boss. A
   mission ends with the last of its great bosses (`MonsterPrefab.numericTier` 6; 5 is a small one): who would come after him within
   110 m helps him, one group after the other as his health goes down (`last_boss()`). That is ours.
5. **Films** (`films()`, `show()`). A place has also the films of other missions that lead there. The names tell whose a film is:
   `iec_m7_outro_new`, `iec_tan2_intro_new`, `iec_jaren_quest003`. The first one comes at the start, those with "outro" at the end,
   one with "boss" when the player gets to the boss. Some leave him at a certain place (`endPos`), where the next part begins, and a
   few level scripts have a mark for one (`[R]IEC播放`). The others are spread evenly; that is ours.
6. **Gaps.** The level scripts have something every few metres. Where there is nothing for 90 m, or the way goes straight up,
   the original had a lift, a gate or a launch pad. The pads and the gates of the Vex are in the level script, with the place where
   they lead (`ways()`): the server puts them there, and they are goals on the way (`stretch()`). The client throws the player by
   itself; at a gate it asks the server (`OnEnterGate`). We put all of them there from the start; when the live server did is not
   known. Where there is neither, nor a lift (below), the player is taken to the next point (`take`).
7. **Rides.** Where the map allows it (`SpaceData.enableCallVehicle`), he can call his Sparrow. In "The Chase" he cannot, and gets one.
8. **Areas** (`shut()`). Only those that are there from the start (`isStartEntity`) are on, and none that the way leads into: we do not
   know when the live server turned the others on and off.

So the places, the enemies, their numbers and the films are those of the game. The order is, as far as the names tell it.
Who stands in which group is ours, and so are the texts of the objectives, which are only general ones. **We have no recording of
these missions**, except of those with a course of their own (below). They have been run from start to end by a script
that jumps from goal to goal and kills the enemies by command: that shows that a mission does not get stuck, not that it feels like the original,
or that one can walk everywhere.
A recording is worth more than all of this.

## When the player cannot get on

Nobody has walked through all of this, and some of it cannot be reached: in the eighth mission, for example, two platforms of a room
are not there, since nothing in the level script makes them. So that nobody gets stuck (`Prologue`; the log says each time what
happened and where):

- He walks for 90 s and does not get any closer to the next point: he is taken there (`search_way`).
- He walks for 90 s in a fight and does not hurt anybody: the enemies that are left come to him (`search_enemies`).
- He falls: he comes back at the last return point. If he falls from there as well, or three times, there is no ground. Then he comes
  back where he stood last (`comeback`), does not have to get to what is within 60 m of that place, and the enemies there come to him
  (`go_around`). The client says when he takes off and lands (`Behavior.OnLandedChanged`).
- How deep a fall may be is worked out for each stretch of the way, from what is around it (`floor`).

## Parts of a map that come later

A map is made of levels, and the client leaves some of them out until the server says so: the dream of the Sentinel in Armageddon, for
example. Who goes there before falls through nothing. To show one, the server makes a `DungeonDataEntity` (one for the visit) and puts
an entry under the name of the level in its `SceneLevelVisibleData`, with `state` 2 (`UConst.SceneLevelShowType`: 1 hides, 2 shows;
`Acts.show` in `server/courses.py`, the key `levels` of a step). Loading takes the client some seconds, so say it well before the player
gets there. In a course the names are ours to know: the level scripts do not have them. They are in the memory of the client while it is
in the map (`M10_10_Giant1`, ...; upper and lower case count).

## Lifts and moving platforms

`server/platforms.py`, from `missions.platforms()`. The level scripts have 179 `MovingPlatformEntity` and 42 `DynamicPlatformEntity`:
where each one begins, and for the map of the game where it ends (`positionNavEnd`). When it moves and how fast is not in there.

- The client does not move them. It follows the places that the server sends ten times a second (`update_aoi_info`), as for an enemy.
- **Getting on.** The server notices that the player stands on one and calls `EnterTriggerRadar(player)` on it. The client answers with
  `GetOnPlatform(x, y, z, yaw, ...)`, his place on the platform, and waits for his property `platformId`. From then on his positions are
  those on the platform. `LeaveTriggerRadar` and `GetOffPlatform` end that. While he stands still, the client says nothing.
- `platformIdx` has to be another number for each of them.
- Whoever leaves the place while he is on one has to lose his `platformId` first, or his positions stay those on the platform.
- `mapExportOffset` leads from its place to the middle of what one stands on, `mapExportOffsetEnd` the same at the end, and
  `directionNavEnd` is how it is turned there (0 also means that nobody has set it).

What each one does is ours (`RIDE`, `SWING`, `STAY`):

- A lift, or what goes across: it leaves a second after the player gets on, if he has to go where it leads. It comes back to him if he
  waits at the other end. Several alike on one way are the stops of one lift.
- The small ones of the jumping parts ("跳跳乐") go to and fro.
- One that runs on rails follows them. The rails are not in the level script, but the areas along them in which one dies are ("轨道").
- It does not leave while there is something to do where it is, a fight for example.
- A floor that rises or sinks somewhere in between is where the others around it are.
- 5 m/s, or faster if the way would take more than 25 s.

## What the client needs

- **`Dungeon_dgNo`**, the number of the dungeon. Without it the client does not know that it is in a mission, and shows the
  quest instead of the objective (`TaskSidebarNewUIProxy._GetShrinkSidebarDataList`, `Dungeon.InDungeon`).
- The objectives use texts that the client has in every language: `TID_ReusableTerms_wn` "Go to the indicated location." and
  `TID_ReusableTerms_a4` "Defeat the combatants."
- For a film the client shows another part of the map, and the ground below the player can be gone meanwhile. A fall during a film does
  not kill him; after it he is put back to the last return point, as always.
- A film with an `endPos` ends there. If that is far away, the client asks for it: `Movie.TeleportWhenClientMovieEnd(film)`
  (`MovieComponent._OnLeaveMovie`).
- `UpdateSafePos(place)`: where the player had ground under his feet last. The client wants to hear it from the server, as the property
  `lastsafepos`: when he dies in the air, his Ghost waits there (`AvatarBehavior.UpdateSafePos`).
- LAUNCH: the quest's line says "Open Screen", which opens the page of the mission, or there is an entrance in the world.
  Both end in the call with the index 1773534942 and the name of the page, for example `M3`.
- The door on the right of the screen: `Dungeon.OnPlayerExitDungeon` and `Gameplay.TryExitDungeon`.

## A course of its own for a mission

A mission that somebody has recorded or filmed gets one: a module with a `story()` that makes the list of steps, and a line in
`missions.WRITTEN`. It is then used instead of the one that is worked out. `server/courses.py` has what they share: `Script` makes the steps from
the names in the level script, and the top of the file says what a step can have (lines, conversations, enemies on the way, a boss who flees or
is protected). `prologue.MISSIONS` has the two that are older.

| Mission | Module | From |
|---|---|---|
| Conspiracy (604201) | `ikora.py` | a recording of the traffic ([quests.md](quests.md)) |
| Surrounded (601301) | `rescue.py` | a video |
| Revelations (602001) | `revelations.py` | a video |
| Forgotten Bounty (601401) | `bounty.py` | a video |
| Trespassers, inside (601801) | `trespassers.py` | a video |
| Trespassers, the ride (601601) | `chase.py` | a video |
| Mine Rescue (602601) | `minerescue.py` | a video |
| Labyrinth (602401) | `labyrinth.py` | a video |
| Desperado (602701) | `desperado.py` | a video |
| Armageddon (602901) | `armageddon.py` | a video |
| Strike Fulminator (300205, 300206, 300208) | `fulminator.py` | a video |
| Strike Nexus Interface (300501) | `nexus.py` | a video |
| Strike The Foundry (300601, 300602) | `foundry.py` | a video |
| Gauntlet: Blitz, Power Cut (210101) | `powercut.py` | a video |
| Gauntlet: Blitz, Hack (210201) | `hack.py` | a video |
| Gauntlet: Blitz, Lift Chase (210301) | `lift.py` | a video |
| Gauntlet: Onslaught, Break In, The Menace Above, Issakis's Tabernacle (200101, 200201, 200301) | `breakin.py`, `menace.py`, `tabernacle.py` | a video |

**The ride of Trespassers** (`chase.py`). The player sits behind Radegast, looks back and shoots. The client does nearly all of it:

- The Sparrow is a `DoubleVehicle` (`charid` `v2002`, `npcDriverCharID` is who drives). When `passengerID` becomes the player's id, the client lets
  him get on by itself, with the camera and the buttons of this mission (`DungeonComponent.InChasingBattle` is dungeon 601601). Then
  `Vehicle.StartAutoPilot(way, level script)` drives them along the `MonsterAIPath` "路径-玩家", and `Vehicle.ChangeDoubleVehicleSpeed` says how fast.
- Each Pike has a way of its own ("路径-段2派克左1") and a `SpaceRadar` that says where the Sparrow is when it comes. Rider and Pike are a `Monster` and a
  `MonsterVehicle`, driven like the bots of the Sparrow races.
- The Shank follows the ways "路径-boss段1" and "路径-boss段3" (`Hosting_hostingData`: `pathID`, `storylineName`, `mode`, speeds). `Hosting_hostingAvtID`
  is the player: his client moves these enemies and says where they are (`Hosted.UpdatePosDir`, `Hosting.UploadCurveMotionData`).
- The film `iec_m6_chaseBattle` lets him shoot at the Shank of the level script ("原型-boss蒙太奇段"), which has to be there before.

From the video are the speed, the lines and the moments when the Shank is lost. Ours are how far it stays behind, which of the soldiers beside the way
come, and that he goes on from the start of that part of the way when he has died.

**What a video tells, and what it does not.** On the picture are the goals with their words, the moment when one follows the other, what somebody
says and when, the films, who comes, and the bar of a boss with what happens at which share of it. With the words one finds the real ids, so none
of the lines and goals is made up:

- *Goals and titles.* A text has a number, the murmur3 (32 bit, seed 0) of its name. The page takes the number as text (`"31334766"`) as well as the
  name, like the client's own tables do. So one looks for the words among the texts of the client.
- *Lines.* `Data.DialogFlowData.DialogData` has the names of all lines; those of the campaign are `camp_ch01_M3_01` and so on, by mission. The
  client loads a line (`Data.DialogFlowData.<name>`) when it is said. It has the speakers, the seconds and the names of the texts.
- *Places.* The level script has them. `guidePos` of an area (`LandmineByVolume`) is where the mark of the goal was while the player stood in it.

Not on the picture: how many enemies a group has (counted, as far as one sees them, so that the sum fits `DungeonMonstersData`), which group of the
level script it was (told by its name and place), at which spot exactly a goal was reached, and what the player did not see. The levels and the
damage are those of our rules. Those who fight at the player's side stand there, but do not fight.

The video is from September 2025, and a few texts have changed since. Then the client's text of today stands there: "Check up on the guerrilla."
instead of "Check on the wounded guerrilla.".

Still missing in these missions:

- The weapon that Wolf finds on the Ketch, and the electric fences and energy barriers there.
- The 90 seconds to get out of the factory.
- In the ride of Trespassers: the Skiffs, the mines in the tunnel and the hint to interrupt the Shank.
- The tank that shoots at the player before the last fight of Mine Rescue.
- The part of Desperado in which one flies past the guards as Wolf's Ghost.
- The armor of a Sentinel that Wolf has in the last fight of Armageddon.
- Those who walk ahead of him, and the small films within the game (`cj_...`).
