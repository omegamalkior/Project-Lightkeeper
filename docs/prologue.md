# The prologue of a new player

What a new account goes through before and after creating its character, reconstructed from a
53-minute recording of the Android client (not committed) and matched against the game's own data
tables (`tools/tables.py`, output in `runtime/tables/`). Times are positions in that recording.
Quest titles are given in English as the client shows them; objectives are paraphrased.

This is the reference for what the emulator has to reproduce for a fresh account. By default
`server/gate.py` skips the first mission: a new character goes straight into Haven, as Wolf (`h308`) with the two
starting weapons. With `DRGATE_PROLOGUE=1` a new account plays it first (0:00 to 22:30 of the table, see
"The first mission in the emulator").

## Order of events

| Time | What happens | Notes |
|---|---|---|
| 0:00 | Narrated intro (The Speaker), skippable | Before any character exists |
| 1:40 | Choice of **body type** (1 or 2) and **voice** (1-3) for "Wolf" | Only these two choices here; the face comes later |
| 2:50 | Cutscene: a forest fight, then a library where the Ghost Zev revives the player | |
| 4:10 | **Primary quest start: "Resurrection" (Prologue)**. Follow Zev out of the library | Movement tutorial (virtual joystick) |
| 4:40 | Pick up a militia soldier's weapon; find a way out | First weapon: an auto rifle |
| 5:00 | **"Escape"**: defeat the Fallen (Dregs) | Reload tutorial |
| 6:00 | View of Haven; dialogue: the Fallen captain is Sabikis, the Patroller; the player is named Wolf | |
| 7:30 | Find a way out of the library | Double-jump tutorial |
| 9:00 | Defeat the Fallen blocking the way; leave the library | |
| 10:30 | **"The Old City"**: cross the urban district; take a grenade launcher | Power-weapon tutorial |
| 12:00 | Cross the concert hall | |
| 13:30 | Wait for Zev to examine a dead Lightbearer; Wolf takes a sword; defeat the incoming Fallen | The sword is the Relic |
| 15:00 | Head toward Haven | |
| 16:30 | Help the Haven militia; boss: **Fallen Walker** (legs, then its core) | |
| 18:00 | Cutscene: Radegast, commander of the Iron Lords, flies Wolf to Haven | Title card "Destiny Rising" |
| 19:30 | Loading screen "Haven"; Zev: "tidy up before you meet everyone" | |
| 20:30 | **Character customisation**: face, skin colour, hair style and colour, then body type and voice again | `CUSTOMIZE` screen |
| 22:30 | **Create character**: enter a name, START | This is where our emulator's flow begins |
| 23:00 | Haven loads; welcome cutscene (Kevarrh, Skorri, Radegast, Morgran, Bazinet) | Other players are visible from here on |
| 24:30 | **"The City of Light"**: go to the Traveler viewing platform and talk to Radegast | Dialogue with three choices |
| 27:00 | "New content preview" panel (Strike, Shifting Gates, new characters, Singularity) | Unlocks at chapters 1-2 and 2 |
| 27:30 | Go to the Armory and talk to Bazinet, the Gunsmith | |
| 29:30 | **Weapons screen** (`WEAPONS / Wolf`): replace the "Broken Type 301" auto rifle with **Cognitum Carbine** | Wolf's power goes from 500 to 1380 |
| 31:00 | Find Radegast at the city gate: take the sword to a Sentinel through the Old City sewers | |
| 32:30 | **Campaign screen, mission "Unsheathed"**: recommended power 6310, "you must use Wolf", fixed combatant level 1, LAUNCH | Rewards shown: Lumia Leaf 50, Cognitum Carbine, Team XP 1000, Glimmer 3000 |
| 34:30 | **"To the Giant Hammer"**: find the entrance to the sewage facility; **"Detour"** | Loading screen "Consuming Energy" first |
| 36:00 | **"Into the Sewage Facility"**: defeat the Fallen (a Servitor shields them); approach the Sentinel's piece | |
| 39:00 | The sword ignites; **"Underneath the Old City"**, **"Water Purification Plant"** | Tutorials: Wolf's Strike ability, Solar shields |
| 40:30 | Sabikis appears; defeat his minions | |
| 42:00 | Find a way to the Giant Hammer; resonate with it | |
| 43:30 | **"Almost There"**: stay close to Zev and defend him | |
| 45:00 | **"Take Hold of the Light"**: boss **Sabikis, the Patroller** | Super tutorial ("Wolf's Butchery") |
| 48:00 | Mission complete; **Items acquired**: Lumia Leaf 50, Cognitum Carbine 1, Team XP 1000, Glimmer 3000 | Then "Leave" |
| 48:30 | Back in Haven. **Primary quest start: "A Great Expedition" (Prologue)**: report to Radegast at the Archives | |
| 49:30 | Archives cutscene: the House of Devils, Jiangshi Metro; Kevarrh's skiff will take Wolf there | |
| 52:00 | **New chapter unlocked: Prologue "New Light"** (M.I.N.D., weapon, characters) | |
| 52:30 | Ghost menu → Handbook: Prologue "New Light", quests 0/2: complete "A Great Expedition"; equip a character with a gear level 5 weapon | Claiming gives Lumia Leaf 50, New Light XP 10, Glimmer 3200 |

## What the data tables say

- **Wolf is role `h308`** (reliquary 308). It is the only `RoleData` entry with `initRole` true, so
  it is the role a new account starts with, and the default of `gate.py` (`DRGATE_RELIQUARY`).
- Wolf starts with two broken weapons, as in the recording:
  - `aw01c02` (`energyType` 1, kinetic): the "Broken Type 301" auto rifle;
  - `aw13c02` (`energyType` 2, energy): a broken grenade launcher.

  The repaired versions are `aw01c01` and `aw13c01`. `hAvatarNpc` (reliquary 99999) has the same
  broken pair; it seems to be the stand-in used in cutscenes.
- **Main quests** (`TaskData`, `TaskGroupData`):
  - task group 72573866 "主线剧情/Prologue" holds tasks 10001 (`combatId` "M1") and 10002 (`combatId` "M2",
    after 10001);
  - task group 69140291 "主线剧情/Chapter1" holds 10002, 10153, 10154, 20501, 10155, 10156 and 10157;
  - task 10000 ("角色任务/Wolf/Prologue") is Wolf's own role quest.

  Task 10001 is the quest *after* the character is created ("The City of Light", 23:00 to 32:30):
  its steps are the viewing platform, a talk, the weapons screen, another talk, the city gate and a
  success in the mission `M2`. It is not the library mission.

## How the prologue starts

The server drives it, before the character has a name or a face:

1. The character list holds a character with `login_step` 10 (`UConst.AvatarLoginStep`: M1 10, M2 20,
   M2Done 29, Done 30). `LoginManager.OnUnDoneAvatarLogin` logs in with it at once.
2. The server creates the player with `AvatarLogin_step` 10 and `Dungeon_dgNo` 602201. The number has
   to be there from the start: as a later change, `QuickMsgComponent` fails because there is no space.
3. `OnTeleportIn` into space 6022 (`Story_Resurrection_v2`) with `{"dungeon": 602201}` as exData.
   A dungeon is a space plus that entry. The client then plays the `startVideoData` of the dungeon
   by itself: `starmap_open`, the narrated intro (a video, see `login_video.md`).
4. The client reports `Movie.PlayVideoOver("starmap_open")` and `AvatarLogin.OnM1VideoEnd()`. The
   server's answer is the property `AvatarLogin_isM1VideoEnd`: with it, the intro is not played again.
5. `OpenUIFromEts("CreateRoleFastUI", 0, {})` opens the body type and voice screen. Its arrow sends
   `AvatarLogin.SelectAvatarFeature(bodyType, voice, pronoun)` and `Apperance.OnUIClose`.
6. The player stands in the library.

The mission `M2` ("Unsheathed") is dungeon 601901 in space 6019, with the start movie
`iec_m2_intro_new`.

The order of steps 5 and 6 is ours: the recording shows the choice before the library, and the emulator opens the
screen once the map is loaded.

## The first mission in the emulator

`server/prologue.py` plays the mission from the first cutscene to the creation of the character. To try it without
touching your characters, set `DRGATE_DB` to a new file:

```powershell
$env:DRGATE_PROLOGUE = "1"; $env:DRGATE_DB = "runtime\prologue_db.json"
python -I server\drserver.py --port 47000 --log runtime\server.log
```

and in another terminal `.\loader\run.ps1 --server 47000 --touch-keys` (see `window.md` for the keys). It needs these
tables in `runtime/tables`: `DungeonData`, `SpaceData`, `WeaponData`, `RoleData`, `SkillLite/SkillInfo`,
`BasePrefab/MonsterPrefab` and `BasePrefab/NpcPrefab`, and for enemies that shoot those of "Fights" in `port.md`.

`STORY` is the mission as a list of steps: a `movie`, a place to `go` to or a `fight`. A step can also give a weapon
(`gun`) or the sword's ability (`skill`), move Zev, bring the militia, and be a checkpoint (`back`). A
checkpoint is where the player returns to after a fall below `floor` or a death, and where it goes on after closing the game
(`prologue_step` in the character file). Positions, enemies and films are those of the level script
`Resurrection`: the client loads it when an entity names it in `belongEtsName`, and `tools/livetable.py` can print it then.

What is not like the original:

- **The enemies stand still.** They shoot, but the Wretches with their spears and the Walker do nothing yet.
- The Walker has one health bar, not legs and a core, and 5,000 health instead of 16,825, because its weak spots do not count
  yet. The damage of the fist (60) is ours.
- No tutorial hints, no voices of the militia, no doors or other machinery of the level script.

### Who fights where

Three sources agree on the enemies of this mission (`DungeonData` 602201):

- `DungeonMonstersData` has the sum of each kind: 34 Shanks, 14 + 1 Wretches, 9 Dregs, 4 Vandals, 4 elite Vandals, 2 Skiffs,
  2 Tomb Ships and the Walker. It counts the Dregs, Shanks and others placed one by one in the level script, and those
  of its groups (`BatchSpawn`), but not the Dregs of the groups.
- The names that the designers gave to the groups (`Edit.editName`) say what comes and when: "theatre, encounter 2, right,
  shank 1", "square, stage 2, high on the left". The numbers of enemies in a group are not in the client.
- The recording shows the order. After the sword come waves of Shanks, then Dregs, a Vandal and an elite one (orange bar).
  The stages 1 and 2 of the square are the **reinforcements during the fight with the Walker** (`help` in `STORY`), not
  fights before it.

How many are in each group is our choice, made so that the sums are those of the table: 34 Shanks, 4 Vandals, 4 elites and
13 Wretches (two of the 15 are templates that lie outside the way). We have 16 Dregs. The ships are missing. When the
stages of the Walker begin (at 90 % and 50 % of its health) is ours too.

Health and damage are those of the tables (`combat.health`, `Combat.strength`), and the recording has the same numbers:
27.9 for a shot, 1.5 times that for a weak spot, 54.4 for a grenade that hits and 251.6 for its explosion, which are two hits
(`KEY_BLAST`). The sword's 276 leaves a Dreg (303) with almost nothing. The Shanks shoot only with
`SunshineData/MonsterSkillData/MS_Shank_Pistol_01`: the client loads it with the first one, then `tools/pydump.py` and
`tools/tables.py` get it ("Fights" in `port.md`).

### The doors they come from

The enemies of the theatre and the square do not appear at their posts. Each group of the level script has the place where they
come out, seen from the post: `capsuleModelBornAngleYaw`, `capsuleModelBornAnglePitch` and `capsuleModelBornDistance`. In the
theatre these places are the two doors above the stands (the script calls them "fog door, left" and "right"), in the square a
shutter and the far side. `DOORS` in `prologue.py` has them by post. An enemy is created at its door and goes to its post with
`moveMode` "Chase" (`Enemy.post`), at 7 m/s, which is ours. It shoots when it is there. Where the angle points at the open sky
(the default, 50 m straight up) the enemy is at its post from the start.

The dark fog at the back of these rooms belongs to the map. The script has more fog and an invisible wall in the doors
(`SceneEffect` e19234, `HollowCoverSpherical`): created as entities they show nothing and stop nobody, so they are left out.

Two traps:

- The client can ask for an entity again (`Space.RefreshAoiEntityListToClient`) that was sent a moment before. A second
  `area_create_entity` with the same id leaves a ghost that hangs there and never dies. So the first one is removed before.
- A character saved in the middle of the mission has the number of a step of `STORY`. When the steps change, that one may not
  be a checkpoint any more: `checkpoint()` takes the last one before it.

### Objectives

`Task.StartEtsTaskNode(node, kind, data, {})` shows an objective with its mark; `Task.EndEtsTaskNode(node, True)` ends it.
The client says when the player has arrived with `Task.TryFinishEtsTaskNode(node)`; the server also looks at the position
(`update_pos_info`, ten times a second while the player moves).

### Films

The server sets the fields of the property `Movie_curMovie`; the client answers `Movie.PlayMontageOver(movie)`. The client
listens to the fields, not to the whole property. In `iec_m1_wanjiabajian_new` the player draws the sword with two swipes (up,
then along the blade). That scene leaves the player **frozen**, sword in hand (its cue `OnMontageFreeze`), until the server
calls `Movie.FreezeTime(False)`. We do it at the first use of the ability, as in the recording.

### Changing maps (dictionaries) that are properties

`PropItem.oper` in a change (`update_aoi_props`), from the switch in `libGame.so` that applies them:

| oper | Meaning in a change |
|---|---|
| 6, 7, 8, 9, 10 | set an element to an int, float, str, list or map; it can be a new one |
| 3 | empty the map |
| 4 | delete an element |
| 1, 2, 11, 43 | other operations on maps |
| 20-33 | operations on lists |
| 34-39 | nothing; they are only valid inside the first value of a container |

The mission does not add elements. Everything the player will find is there from the login, empty: `Equip_weaponUid`
`{"kinetic": "", "energy": "", "superability": ""}` and an ability slot with `skillID` 0. The listeners run for the
element, not when the whole property is replaced.

### Weapons

- A weapon is in the hands after three things: its uid in `Equip_weaponUid`, its ammunition in `Backpack_weaponData`, and
  `State.Handle(31, {"slot", "withAction": True, "sync": True, "weaponID"})`.
- The ammunition, as in the recordings of the live server: `ammoNum` is what is in reserve, `bulletNumMask` what is in the
  magazine. The client counts by itself and is ahead of the server, so with every shot the server sends the number of that shot
  (`SkillLite` command 5, key 210) `<< 10 |` the bullets that are left; the client leaves out what is older than its last
  shot. After a reload (`Weapon.OnReloadEnd(slot)`) it is minus the full magazine. `bulletNum` does nothing: with only that,
  a weapon did not fire until it had been reloaded once.
- Without the relic weapon (`relic308`) in the slot `superability`, casting the ability gives "create weapon error".

### Skills and the double jump

- `SkillLite_skillData` and `Slot_slotData` (key: the skill's `FireType`) are the skills and their buttons. The button shows
  `curEnergy + (now - refreshTime) * rate`, up to `maxEnergy`; `rate` is the sum of `rateData[...]["rate"]`. The client counts by
  itself; on a cast the server sets `curEnergy` and `refreshTime`. An `endTime` of -1 means for ever.
- Wolf's Flames is skill 1792 (`FireType` 51), with 13 s of recharge (`SkillLiteParamData` `308_a2_01`).
- **The double jump is skill 200002 for everybody** (`Const.DEFAULT_SKILL_DOUBLEJUMP_ID`), together with `doubleJumpEnable` and
  `Role_showJump`. The other jump skills (200004 to 200006) only say which kind it is; the client finds that by itself
  from `ReliquaryData.jumpType`. With one of those in its place the button works but there is no second
  jump: 2 m instead of 7, and the gaps of the library cannot be crossed.

### Hits

`SkillLite.HandleTotalSkillLiteEventFromRPC` brings `[owner, command, data]`. Command 1 is the start of a skill (key 10), 2 an
effect or bullet (key 1 its number, 14 the bullet), 3 a hit with its targets (key 21) and position (27). The sword's
flames and the fist name nobody: the server has to find who they reach, from the start and direction (keys 106
and 107) or from where the player stands. `Behavior.ShowDamageHintList` shows the number, and the state command 50 with `type`, `dir`,
`zone` and `elementType` makes the enemy fall.

### The end

`OnKickout("M2Done")` with `login_step` 29 saved. The client connects again by itself, and
`LoginManager.OnUnDoneAvatarLogin` opens the customisation screen. Then a name, START and Haven, as without the prologue.

## Quests

The quests after the prologue: docs/quests.md.

## Open questions for the emulator

- How the "Unsheathed" mission is launched (the campaign screen, `combatId`, dungeon tables) and how
  the server grants its rewards ("Items acquired").
