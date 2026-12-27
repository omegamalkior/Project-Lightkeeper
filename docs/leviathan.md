# Showdown on the Leviathan

`server/leviathan.py`. Activities > Season: the raid of Season 7 for up to six players, in four parts that are activities of their own. In the client
its type (`ActivityRuleData.gameplayType`) is 999.

| Activities | Dungeons | |
|---|---|---|
| 1090101 to 1090104 | 200901 to 200904 | Grandmaster Fair Play |
| 1090001 to 1090004 | 200901 to 200904 | Endgame Challenge |
| 1090201 to 1090204 | 200911 to 200914 | a form in between (`GH2平衡版中等版`) |
| 1090301 to 1090304 | 200921 to 200924 | Normal Fair Play |

## The rules, and where they come from

| Part | Folder of the level script | What it asks for |
|---|---|---|
| 1 Prow | `Part1` | six braziers show their element for a few seconds. When enemies are dead there are crystals, and each one belongs in a brazier of its element. The player can carry one |
| 2 Narrow Encounter | `Part3` | enemies leave motes of an element. A brazier that is full gives an orb of energy. The player picks it up and throws it at an enemy with a shield of the same element, which breaks. There are four of those |
| 3 Cornered | `Part4` | Dadaak cannot be hurt from half of his health on, until the war beast is dead |
| 4 Endgame | `Part2` | Zau'ul cannot be hurt from two thirds on, until a crystal from the sewers is at the device, and from one third on until the six braziers burn. Meanwhile the device has to last |

| From the files of the game | From [a public video](https://www.youtube.com/watch?v=DgFAxpvD4qQ) of a run in Normal Fair Play, and its description | Ours |
|---|---|---|
| where everything stands, who is in each group (its name says it) and in which wave (level scripts `LeviathanFlagship` and `LeviathanFlagship3`) | the rules above, and which text is on the screen when | all numbers below |
| the texts, the messages (`MessageData` de00033 to de00039), the buffs (`BuffInfo` 3548 to 3575) | that the braziers show their element for nine seconds, with the warning after five | where the crystals lie: the scripts have all of them in one spot |
| the counters of the motes (`fragmentNumMap`), and what a mote is (`ItemData` 9200030 to 9200032) | Leviathan's Gaze: one more every 4.5 seconds, and none near a burning brazier | what the most of it does: it costs health |
| the four enemies with a shield (`Head…` of `Part3`), and the braziers | an enemy leaves three motes | how many a brazier needs (9) |
| | that the crystals come when the enemies are dead | the end of the last part: the video stops before the boss is dead |

There is no recording of it. **The live raid is for six players, and here one has to do it alone.** So the crystals of the Prow come in three pairs,
one for each group of enemies, he can take another one as soon as he has put one down, and there are never more than 14 enemies at the same time.

The six braziers of the Prow are where the script has a fire at the beginning (`初火`). Those of the Endgame are the places of the six Scorpius of the
first wave: each stands on one, and the only fire of that part that is not where it was in the Prow is there as well.

**One player's enemies do half the damage**, because they are made for a team of six (`ALONE`; ours).

The map (space 6054) is also one of the open world. Its level scripts have areas where one dies in the middle of the raid; that of the raid has the same ones
somewhere else. So in the raid the client only gets the areas of the raid's own script.

That script too has places where one has to turn back or dies (`OfflineLandMineData`). Eight of them are not there from the start: one lies just above the upper
braziers of the Narrow Encounter, and Cornered begins inside it. So they belong to single parts, but the script does not say to which. We leave out those that come
within 8 metres of a place where a player has to go or an enemy of the part stands; the others stay, and catch who falls.

## The orbs of the Narrow Encounter

`server/orbs.py`. An orb is a `RaidSeductionFragment`, a thing that lies somewhere, is carried, and flies (`MissileEntity`).

| Who says it | What |
|---|---|
| client, `Interact.OnInteractEnd` | the player has taken it. He gets another form (`SkillLiteTransformData` 10016) with a weapon of its own and the button that throws, as with the orbs of The Pit |
| client, `MissileEntity.CalibrationEntityPosition` | where it is, many times a second from the throw on. The client aims and flies by itself |
| client, `MissileEntity.OnHitEnemy(entity, place)` | it has hit something of the classes in `filterEntityTypeList`: our server breaks the shield if the element is the same |
| client, `MissileEntity.OnHitScene(place)` | it has hit something else: it lies there |

From the files of the game: its three models, the bullet, the marker (prefabs `LeviathanFlagshipBallArc`, `…Solar` and `…Void`), and the form. The prefabs name
only the targets of the older raid in `filterEntityTypeList`; that enemies are in it as well is ours, because otherwise an orb never reports one.

Ours: there is one orb at a time, one that has not hit lies there for 15 seconds and is back at its brazier then (the client counts down), and it is back there at
once when its carrier dies.

## The data entity

`RaidLeviathanDataEntity`. Of its own it has only `avatarFragmentData`, `{player: {fragmentNumMap: {1: Arc, 2: Solar, 3: Void}}}`. The client looks at it
five times a second and shows the counters when one of them changes.

## Buffs

| | |
|---|---|
| 3572 | Leviathan's Gaze, up to 10 |
| 3565, 3566, 3567 | Arc, Solar and Void Crystal, on the player |
| 3575 | Leviathan Interdict: he cannot take another one |
| 3548, 3550, 3552 | an enemy that cannot be hurt, by element |

The device that has to last (`DCProtectedDevice`) names no model in the level data, and without `charid` the client cannot make it. It gets the shape
without a model that some clusters of Legacy have (`s3127`), so one sees nothing there.

## Not there yet

- Others in the fireteam.
- The stands on which the live game puts the orbs (`RaidSeductionCandlelabrum`), and throwing one to another player.
- The key and the protected platform of the Endgame (`RaidHopeKey`), and the bubble around the device.
- The scene has small blue flames on the braziers, which the live game hides. Here they are always there.
- "Fair Play" makes everybody equally strong in the live game. Here the player keeps what he wears.
- What the bosses do besides shooting and striking, the leaderboard, and the display of the first fireteam.
