# The prologue of a new player

What a new account goes through before and after creating its character, reconstructed from a
53-minute recording of the Android client (not committed) and matched against the game's own data
tables (`tools/tables.py`, output in `runtime/tables/`). Times are positions in that recording.
Quest titles are given in English as the client shows them; objectives are paraphrased.

This is the reference for what the emulator has to reproduce for a fresh account. Every new account begins with the first
mission (0:00 to 22:30 of the table, see "The first mission in the emulator"), then creates its character and goes to Haven, as
Wolf (`h308`) with the two starting weapons. Only without the tables that the mission needs it begins with the role screen; the
server's log says which are missing.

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
touching your characters, make a new save in the launcher (`launcher.md`), or set `DRGATE_DB` to a new file:

```powershell
$env:DRGATE_DB = "runtime\prologue_db.json"
python -I server\drserver.py --port 47000 --log runtime\server.log
```

and in another terminal `.\loader\run.ps1 --server 47000 --touch-keys` (see `window.md` for the keys). It needs these
tables in `runtime/tables`: `DungeonData`, `SpaceData`, `WeaponData`, `RoleData`, `SkillLite/SkillInfo`,
`BasePrefab/MonsterPrefab` and `BasePrefab/NpcPrefab`, and for enemies that fight those of "Fights" in `port.md`.

`STORY` is the mission as a list of steps: a `movie`, a place to `go` to or a `fight`. A step can also give a weapon
(`gun`) or the sword's ability (`skill`), move Zev, bring the militia, and be a checkpoint (`back`). A
checkpoint is where the player returns to after a fall below `floor` or a death, and where it goes on after closing the game
(`prologue_step` in the character file). Positions, enemies and films are those of the level script
`Resurrection`: the client loads it when an entity names it in `belongEtsName`, and `tools/livetable.py` can print it then.

What is not like the original:

- The enemies come closer, shoot and strike, but how they move and when they do what is ours ("Fights" in `port.md`). The
  Walker uses 7 skills ("The Walker").
- How much a leg of the Walker takes is ours. So is the damage of the fist (60).
- When somebody says something ("What one hears"), and when a door opens ("Doors and ships").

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
13 Wretches (two of the 15 are templates that lie outside the way). We have 16 Dregs. The
stages of the Walker begin at the two marks of its health bar (66 % and 33 %; about 60 % and 30 % in the recording). When it is
dead, those that are left have to die, too.

Health and damage are those of the tables (`combat.health`, `Combat.strength`), and the recording has the same numbers:
27.9 for a shot, 1.5 times that for a weak spot, 54.4 for a grenade that hits and 251.6 for its explosion, which are two hits
(`KEY_BLAST`). The sword's 276 leaves a Dreg (303) with almost nothing. The Shanks shoot only with
`SunshineData/MonsterSkillData/MS_Shank_Pistol_01`: the client loads it with the first one, then `tools/pydump.py` and
`tools/tables.py` get it ("Fights" in `port.md`).

### The Walker

`MonsterPrefab` does not say what `M1_Fallen_Walker_Multi_Parent_Base` can do: its `Skill` has no blows and no shots, only the live
server's behaviour tree knew them. The names are in the index of the game's packages: `MS_Walker_Default_00` to `_15`. The
client loads their data only when a Walker uses them, so they come with the second step of `tools/gamedata.py`
(`DRGATE_LEVELS=1`). Without them the Walker does nothing. **Files made before 2026-12-26 lack them.**

| Skill | What it is | Used |
|---|---|---|
| 08 | the big gun: a red beam that aims, and one shell after 3 s (bullet 910111) | yes, from 15 m on |
| 13 | the machine gun under its body: 6 shots (910112) | yes |
| 14, 15 | 4 and 8 missiles from the turret (910144) | yes, from 8 m on |
| 07 | an electric pulse that reaches 18 m | yes |
| 11, 12 | one pulse, two pulses, 12 m | yes |
| 04 | a jump; whoever is within 8 m of the landing dies (9999) | no |
| 00 to 03, 05, 06, 09, 10 | those of a boss of the first raid (see below), and side steps | no |

The names of the bullets and effects tell whose a skill is. Those of the Walker of this mission say `M1`. 02, 03, 05 and 06 have
the effects, animations and sounds of the raid (`GH1`, `raid1/BOSS`, `boss_spider_warden`): an overheating with a wave at the end,
a blast, a field on the ground, a sweep of shots. In the recording there is a volley of missiles every 5 or 6 seconds, the red
beam and shell, and the machine gun. The player never came nearer than 28 m, so the pulses are not seen.

Which ones it uses, and from how far away (`RANGES` in `combat.py`), is ours. Its shots have no damage in their skill, so they
cost what `BulletData` says (`maxHitDamage`), as those of a gun do.

A skiff brings the Walker and lets it fall. The client does all of that (`BornState.SpecialLogicForSpiderTank`) if the state `Born` of
`M1_Fallen_Walker_Multi_Parent_Base` has the type 7 and a fresh `enterTimeStamp`; the level script has the type, too, and 6 seconds.
It begins when both models are loaded, and leaves out what `enterTimeStamp` says has already passed: after 4.5 s there is no skiff at
all, which a slow disk is enough for. So the time we send is 10 s ahead (`LOADS`), which the client takes for "now". It asks for the state
of the skiff, a thing of its own that the server does not know (`State.GetStateDataFromClient`): the 6 seconds count from there.
But the skiff has a model, too, and only flies when that is loaded, up to 5 s later, while the time until it drops the Walker runs from its
creation. The client says nothing about that. So the Walker is there one fight earlier (`loads` in `STORY`): the client gets no answer about
its state, and it stays hidden with its models. A second skiff with the same model waits under the ground. Its health bar would show all
the same, so we take it away (`SetMonsterHpUI` 3). The state follows 8 s after the client has asked for those of both parts (`HOLDS`): when
the fight before took only 3 s, the skiff still came from the side, and with 4.5 s it did so once in ten times, right after the start. After so short a fight the Walker is therefore a little late.
The skiff takes the direction that the Walker has at that moment (`bornShip.yaw`) and comes from 53 m behind it. The level script says
140.1 degrees: straight from the front, over the stairs, as in the recording (11:15). Until it sees somebody an enemy looks to `focusDir`
(`faceType` 0), and that is probably 0 if nobody says it: so we send the same direction there, when it is loaded, and just before its state
(`ServerDirctionModify`). After the state is too late: with models that were in memory already the skiff came from the side.
Its health is at the top of the screen, not above it: `SetMonsterHpUI` (`MonsterHpUIEnum`, 0 for a boss, [1] for one line, [entities]) to the player.

`server/walker.py` has what only this enemy does:

- **Two entities.** The client's class is `CompositeMonster`: the body has `children` (the ids), the big gun
  (`M1_Fallen_Walker_Multi_Child_Canon`) has `parent`. Both stay hidden until both are there. The gun is no enemy of its own.
- **Weak spots** (`MonsterWeakSpotData`). A state is 0 shut, 1 open or 2 destroyed, and changes with the attribute
  `WeakSpot_weakSpotData[name]["state"]`. State 2 swaps the model of a leg for the broken one. The core (`FallenWalkerNeck`) is
  shut at first; `hitRatio` 1.0 is added to the usual damage, so a hit there counts double.
- **A leg breaks** after 8 % of the health of the Walker. The Walker breaks off what it does and is down for 11 s. Its core opens 2.3 s
  after the leg, as in the recording; without any legs it stays open. The red core is the effect `e31005`. When it is up again it
  begins with a blast of electricity (skill 07).
- **How it is down.** The state Stun (209, and 210 for the end) lifts its body so that the neck shows. The animation is called
  `vehicle_spider_tank_any_expose_weakspot_r_50`: in the recording the Walker turns to the left of the player meanwhile. The
  client does not turn it here, so the server does (`twist`): in this state it ignores `yawAngle`, and hears `ServerDirctionModify`.
  When a blow is broken off for it, the state has to come a second time 0.4 s later (`stay`), or it does not turn. The states Anim (44, `nonPlayerShowID` 190001 and 190002) show the same pose.
- **It never walks.** In the recording it stays at the top of the stairs and turns to the player. It is also hard to do: the client
  (`SpiderMoveProxy`) walks by its own animation, ignores a `path`, and with `exArgs["targetPos"]` ends up somewhere else.
- **Others that are built like it** (`built_like`): every enemy with weak spots of the group `FallenWalkerLeg`, so the Prime Anomaly of Shifting
  Gates (`Trove_Fallen_Walker_Default_Boss_Parent`) and `Common_Fallen_Walker_Default_MiniBoss`. The numbers are those of this one, that
  is our guess. Two bricks of heavy ammunition fall next to it when a leg breaks. Nobody calls anything.

### Doors and ships

`doors` in `STORY` opens and shuts those of the level script. An `EffectDoor` (the light doors) is open with
`Status_state` 1 and shut with 0, a `Door` (the shutter) with 32 and 16. All are there from the first step on.

The Skiffs (`SpawnShip`) of the second stage of the Walker fly in and out by an animation: the properties `enterAnim`
"ShipEnterSlow45" (4.0 s) and `leaveAnim` "ShipLeaveSlow45" (3.8 s). Their Vandals drop in between. The Tomb Ship over the city (a
`MonsterShip`) moves by positions, at 13 m/s.

### What one hears

The lines of Zev and the militia are `DialogData` keys that begin with `camp_Prologue_M1_`. Nearly all are of the type Radio: a
subtitle with a portrait, and the player goes on playing. A line begins when it appears in the property `Dialog_dialogData` as
`{"id", "fromType": 0, "entityID": ""}`. The client says `Dialog.FinishDialog(id, skipped)` at the end, and the server takes it
out. The two at the dead Lightbearer (55, 57) are of the type IECDialog, and a part of the films. 04 is the whole scene at the tree: it has
its own cameras and actors and a choice (`talk` in `STORY`), and lasts up to 85 s. In the recordings there is no film before it:
`iec_m1_ghost_yangtai` is not used. `says` in `STORY` says when; one waits for the other, and what has not been said when the next step begins is dropped. The order
is that of the recording. What the recording does not have (when the player dies and comes back, some lines of the fights) is
where its words fit.

### What the client explains

`Guide.TriggerGuide(guide, 0, False, {})` on the player shows a guide (`GuideInfo`). `guides` in `STORY` says which and when:

| Guide | When |
|---|---|
| 152 look around, 153 move, 154 jump | on the way out of the library |
| 155 shoot | the first Fallen |
| 162 reload | the second fight |
| 204, the double jump | the first gap |
| 163 strike | the Wretches |
| panel 60011 power weapons, tip 50001 their ammunition | after the grenade launcher |
| tips 50002 the legs, 50017 the core | the Walker |
| 164 the ability (165 and 166 have no text) | after the sword |

A panel (`GuideScreenHalfUI`, `Guide.ScreenHalfGuideFromServer`) is a small window at the side, and a tip (`GuideTipMessage`,
`Guide.AddSceneTips`) a box at a place in the world. Neither stops the game, and both go away by themselves. In the recording there is one
more hint after the talk under the tree (233, "related terms").

That talk begins where the way of Zev ends (`SpaceRadar` "机灵雷达 - 阳台对话"), when both are there. The other area of that name, 12.7 m before, is
too early: the recording has the player on the paving in front of the drop by then.

- The 200s fill the screen until the player closes them, and lead to a hint by themselves (`nextGuideID`: 201, 202, 158). The client
  then says `Guide.Pause` and `Guide.Resume`: the live server stopped the enemies meanwhile, here they only do no damage.
- The others are hints with the key to press, in a text for the touch screen, the keyboard or the controller. They stay until the
  player does it, or until the server ends them after 20 s (`svrTimeOut`) with `Guide.OnGuideFinish(guide, False)`.
- The client refuses a guide during a film's conversation, a teleport, while the player is dead and while the main screen is
  not open, and does not say so. That is why they come a moment after their step begins.
- What the player has followed is saved (`Guide.RecordGuidanceProgress`) and not shown again.

There is a guide 210 for the sword that fills the screen, too. The game stands still at that moment (see "Films"), so the
emulator shows only the hint.

### Zev

In the recordings the Ghost leads: he flies a few metres ahead and waits when the player falls behind. The level script has his ways
(`MonsterAIPath` "机灵Path...") and the places where he comes back (`Npc` "泽薇_1" to "_4"). `zev.py` moves him with positions, like
any enemy that flies: State 180 with `faceType` 5 on the way, State 5 with `faceType` 1 (he looks at `targetID`) when he waits. How
far ahead he is, and how fast, is ours. With the `entityKey` of his place the client knows the effects by which he comes and goes
(`materialIDOnCreate` sm70332, `materialIDOnDestroy` sm70331, `customShowEffect` me20733). He is gone during the fights, and in the
last corridor not before the end of his way.

He glows in the recording. His model (`n243`) has no effect of its own (`idleBgEff`, `idleEffs`), as the Ghosts of the players have.
`BaseModel` has two for him in this mission, `me20322` and `me20323` ("M1机灵发光特效1" and "2", on the bone `b_hull`), and nothing in the client
or the level script asks for them, so it was probably the server: `SFX.PlayEffectCharIDByServer(key, effect)`. Only `me20323` looks like the
recording; with the other one there are sparks and green light on the walls. The client leaves an effect out when the
entity has no model yet, so we send them at `SyncEntityLocationInfo`, which it calls as soon as the model is there.

A character that moves must not be in the state `Interact`: that one stops its `CharCtrl` (`ApplyMotion`), so Zev hung in the air and was
only put right from time to time, which looked as if he popped up. He is in the `BattleState`, like the militia (`create_person(free=True)`).

### Music

`SceneAudioData` has no row for 602201 or 6022, so the client plays nothing by itself: the server says `Audio.PlayAudioByBank` to the
player. The bank `music_m1.bnk` has `play_m1_music`, `stop_m1` and `play_m1_section01` to `play_m1_section16`. With a section the
client starts the music itself (`AudioSwitchesData`, `play_m1`), and goes over to that piece. Which piece belongs where is in no
table. `STORY` has it from a recording: each of the pieces 2 to 14 was played alone and then looked for in the sound of the recording.
They come in the order of their numbers, 13 when the Walker is dead. 01 (94.0 s) is as long as the first film and 14 (146.9 s) as the
last one: the films have their own sound. 15 is what the last film goes on with when it is skipped.

### The militia

`militia.py`. The level script has five soldiers (`Npc` "和稳港民兵_1" to "_5", n2224 to n2228). They are in the `BattleState`: there
the client shows their rifles. They aim at the nearest enemy and shoot with the skill `NS_Common_01`, which the client loads only when it is
used: `tools/gamedata.py` has it after a run with `DRGATE_LEVELS=1`. Without it they only aim. Their bullets cost nothing.
Two of them (n2227, n2228) run back to the steps when the first enemies are there, as in the recording: the posture `RunF` with
`faceType` 1, so that they keep facing the enemy.
After some bursts a soldier kneels down to reload, as in the recording, and does not shoot until he is up again: `State.HandleFromRPC(44,
{"nonPlayerShowID": 90010, "enterTimeStamp": now})`, a row of `MonsterShowAnimationData` of 9.7 s, and 45 at its end. After how many
bursts is ours. A shot (220) would end the animation.

### What the player picks up

The rifle and the grenade launcher are each an `InteractEntity` of the level script with the choice 138 (`InteractData`). The client
says `Interact.OnInteractEnd`, and the weapon is in his hands 1.2 s later. Whoever stands there for 20 s gets it anyway.

The first Dreg after the grenade launcher always leaves a brick of heavy ammunition, others by the usual chances. It holds 2 to 10
grenades, and he never has more than 27. When a leg of the Walker breaks, four bricks lie around it.

### What happens in the background

`scene` in `STORY` plays a `TimelineMovieData` entry of the type 3: a scene in the world that leaves the player alone. The names
say what they are: `cj_m1_fallenpaguo...` are Fallen that crawl past. That it is `cj_m1_fallenpaguo_new` whose shadows are on the wall
of the library is a guess from its length.

### What one sees on the way

`sights.py`, all of it from the level script:

- **Jump marks** (`SceneEffect`): start, landing and line of the three double jumps (`JUMPS`), gone with the next step.
- **Films far away** (`TimelineMovieData`): two deer and a building that falls. An entry in the player's `Movie_sceneMontageMap`
  repeats the beginning; `movieTime` = `lastLoop` lets the rest of it come when the player is near.
- **Birds** (`SceneEffect`): two flocks fly up when the player comes (e30338, e30570), and in three places birds sit in a row (e30626,
  e30627), those with `playAfterReconnect`. One of the three (e30626, by the building that falls) is hard to see, in the recording as well. The client takes the effect from the `entityKey`, whatever `sceneEffectIDStr` says.
- **Related terms**: the button is there when `Task_etsKeyWords` has entries, `{"word": NarrativeKeywordData, "status": n}`, 1 for the place
  where he is and 2 for where he goes. The hint 233 points at it.
- **Zev's signs**: the pictures `icon_ghost_Exclamation.png`, `icon_ghost_Thumbup.png` and `icon_ghost_Heart.png`. `Ping.EnsureAddPingData` on
  the player, with the type 50 and Zev as `targetId`, puts one in a bubble beside him. In the recording the bubble has a green frame (`bubbleType` 1
  of `NpcTalkBubbleUI`). By itself the client asks for that one only in an effect of a skill (`CreateTalkBubble`), so `hotfix.ghost_bubble()`
  gives it to these three pictures. Without `runtime/opmap.json` the bubble is that of a player. The offset for a player
  (`CHAT_BUBBLE_OFFSET`) has to go, and `GHOST_LOWER` puts it as low as in the recording.

### The doors they come from

The enemies of the theatre and the square do not appear at their posts. Each group of the level script has the place where they
come out, seen from the post: `capsuleModelBornAngleYaw`, `capsuleModelBornAnglePitch` and `capsuleModelBornDistance`. In the
theatre these places are the two doors above the stands (the script calls them "fog door, left" and "right"), in the square a
shutter and the far side. `DOORS` in `prologue.py` has them by post. An enemy is created at its door and goes to its post with
`moveMode` "Chase" (`Enemy.post`), as fast as it runs. It fights when it is there. Where the angle points at the open sky
(the default, 50 m straight up) the enemy is at its post from the start.

The dark fog at the back of these rooms belongs to the map. The script has more fog and an invisible wall in the doors
(`SceneEffect` e19234, `HollowCoverSpherical`): created as entities they show nothing and stop nobody, so they are left out.

Some come over an edge instead (`LEAPS`, State *Born*, see docs/strikes.md): `bornType` 3 jumps from `bornStepPos`, 4 walks in from
`bornPos`. The client lets them start from where the entity is created, not from the start in the state. When the state ends, it takes the
last position of the server again (`PositionRectify`): without a new one the enemy is back at its start, high up or behind a wall, until
it walks. So the server says where it lands shortly before (`LANDS`). The first two Dregs come through the window. The next four have an angle that points up to the gallery, so they jump, too.

Two traps:

- The client can ask for an entity again (`Space.RefreshAoiEntityListToClient`) that was sent a moment before. A second
  `area_create_entity` with the same id leaves a ghost that hangs there and never dies. So the first one is removed before.
- A character saved in the middle of the mission has the number of a step of `STORY`. When the steps change, that one may not
  be a checkpoint any more: `checkpoint()` takes the last one before it.

### Objectives

`Task.StartEtsTaskNode(node, kind, data, {})` shows an objective with its mark; `Task.EndEtsTaskNode(node, True)` ends it. The
same node must not start twice without an end: that is a script error. There are two kinds here:

- 1: go there (`position`, `range`). The client says when the player has arrived with `Task.TryFinishEtsTaskNode(node)`; the
  server also looks at the position (`update_pos_info`, ten times a second while the player moves).
- 4: a fight. With `killType` 2 and the `prefabIDs` of its enemies, the client marks all of them that are alive.

In `Task.StartEtsTaskNode` the big line on the screen is `nodeTitle` and the small one `nodeDesc`; `taskTitle` is not shown.

### Films

The server sets the fields of the property `Movie_curMovie`; the client answers `Movie.PlayMontageOver(movie)`. The client
listens to the fields, not to the whole property. In `iec_m1_wanjiabajian_new` the player draws the sword with two swipes (up,
then along the blade). That scene leaves the player **frozen**, sword in hand (its cue `OnMontageFreeze`), until the server
calls `Movie.FreezeTime(False)`. We do it at the first use of the ability, as in the recording. (In `iec_m2_mid01` the use
of the ability is a part of the scene: docs/unsheathed.md.)

A film can show characters of the level: those that its rows in `MontageData` name by `npcID`, which is an `entityKey`. The client
(`MovieComponent.PlayMontage`) waits up to 10 s for each of them to be there with its model, and only then goes to black. The film
of the sword names three Shanks. They are the enemies of the fight after it, so we create them one step earlier, at their place in
the level script (`actors`), and they fight from where the film leaves them (`FILM_SHANKS`). The other films of this mission name nobody;
`iec_m2_mid01` of the next one names six Wretches, and has them in the same way (`FILM_WRETCHES`).

The dead Lightbearer and the sword lie in the theatre from the start in the recording (`isStartEntity` in the level script). We put them
there when the player is on the way to it (`things`). The sword gets its button when the Ghost has finished, leaves when the screen is
black, and the body stays. In the recording it takes less than 0.7 s from the button to black.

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
- Bare hands are a weapon too, `aw00000`: a record in `Backpack_tempWeaponData`, its uid in the slot `emptyhand` of
  `Equip_weaponUid`, and `Weapon_usingSlot` `emptyhand`. The client does not show the player before he has a weapon in his hands
  (`WeaponComponent.IsEntityAndWeaponReady`), so without this one he cannot be seen until he finds the first, and in Haven not
  until he has been somewhere else. Its magazine (`bulletNumMask`) must not be empty, or the client reloads for ever.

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
