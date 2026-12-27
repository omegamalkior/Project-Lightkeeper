# Shifting Gates

`server/trove.py`, with the quests in `contracts.py`, the detectors in `detectors.py`, the Prime Anomalies in `anomaly.py` and `trials.py`, and the
events in `surprises.py`. The tutorial is `lesson.py`. Activities > Season, 7000103 (and 7000101 for high ranks), dungeon 490101. In the client it
is "Trove", `gameplayType` 20.

Six fireteams of three collect Data for eight minutes. **Here is one player and nobody else**, so he plays against the clock.

## A match

1. He begins at the bottom of the tower. In his first match the client shows Donovan's film (`iec_trove02_intro`) by itself.
2. The lift takes him to the top. 30 seconds after the beginning (and the film) the six gates there open. Each leads into another sector.
3. Enemies leave Data. He picks it up, not more than 100, and stores all of it at a Transmission Terminal.
4. Two gates in each sector lead to the other two. They go only one way, and the level script says where in their names, "A1(→B1)".
5. When he dies he loses up to 25 pieces, which lie there for 30 seconds.
6. In the last 90 seconds everything leaves twice as much, and he can carry 200.
7. When the time is over what he still carries does not count. He is on top of the tower, the page with the result comes, and there is a chest.

## Quests

A beacon stands on the right and on the left side of the sector. Whoever starts one has to

- shoot three spheres in the air (8 pieces of Data), or
- find a chest nearby (5), or
- hold a point (8). Now and then a few enemies come.

Then there is another one on the same side. In the last four minutes there is a golden one as well: five spheres (20), or two points (10 each).

The names in the level scripts say this: where each thing is, "掉落块8" what lies there afterwards, "10%干扰怪" how often enemies come, and "右1" to
"右4" and "左1" to "左4" in which order they go on.

## Detectors

There is one in the middle of each sector. Whoever holds the point under it makes it work for 75 seconds, and it throws out Data every five. Enemies
come three times. Ten seconds before the end the client says that it will soon shut down, and a minute later there is one again.

The level script `S2_Trove_play` has the 75 and the 5 seconds, how far the Data flies (6 to 12 metres) and all places.

## Prime Anomalies and the Data Nucleus

Three minutes after the beginning, when the client's clock says "Hunt the Prime Anomaly", two gates open in the Ice Field. They lead into the Shifting
Shrine, an arena high above the sector, with a boss. A second one comes 105 seconds later in one of the other two sectors.

A beaten boss leaves a Data Nucleus. Whoever picks it up has to stay alive for 60 seconds, and then it is translated: it counts for the result, and 50
pieces of Data lie there. When he dies before, the nucleus lies there for 30 seconds. After the fight four gates lead back into the sector.

| Sector | Bosses |
|---|---|
| Aeronautic Campus | Captain, Hydra, Walker |
| Ice Field | Ogre, Harpy, Shrieker |
| Arcology | Servitor, Minotaur, Wizard |

They fight like other enemies of their kind. No table says what the Walker and the Shrieker can do: the live server chose. But the client has the
skills (`MS_Walker_Default_00` to `15`, `MS_Shrieker_Default_00` to `04`), and the names of their bullets say whose they are ("Trove_Hive_Shrieker_Boss").
Which ones they use, from how far and how often is ours (`SECRET` in `server/combat.py`). Both stay where they are. `tools/gamedata.py` saves these
skills with `DRGATE_LEVELS=1`; whoever has made the files before needs them once more, or these two do nothing.

### What is special about each of them

`server/trials.py`. The level script `S2_Trove_play` has a folder for each boss with what belongs to his fight. It does not say when it happens and
what it is for, because the live server knew that. So the things, the enemies and their places are the game's, and the rules are ours, guessed from
the things. Mostly it begins when the boss has 60 % of his health left. Then nothing hurts him until the player has done his part.

| Boss | What is in his folder | What we do with it |
|---|---|---|
| Harpy | four Minotaurs, four domes of the Void, an effect on each Minotaur | beat the four |
| Wizard | three phantoms, one of each element; a crystal above her with three orbs and rays; its shards; eleven Hive traps; places for groups | beat the three, then the crystal breaks. Four traps at a time: one pulls the player in and holds him, until he shoots it or for six seconds. At 30 % Cursed Thralls |
| Shrieker | three points to hold, each with a ray to him; places for groups | hold each for six seconds, Acolytes come |
| Hydra | three platforms, a Cyclops and an arc skull on each | beat a Cyclops, take his skull and break the shield with its ray (40 hits) |
| Minotaur | six lenses, an effect on him, a Harpy | shoot the six |
| Servitor | four places called "split" | four small ones come out of it, beat them |
| Walker | five Shanks and then seven, three rocket launchers high up, a fan that carries one there, warning lights | the first ones at 66 %, with the launchers and the fan, the others at 33 % |
| Captain | electric rays, two groups at two heights | they come in turn, all the time, two seconds after one sees where. The client says when the player touches one |
| Ogre | a shield and four balls to throw, but far away from his arena | nothing |

## Events

`server/surprises.py`. `TroveGameplayEventData` has two kinds. One of the first kind is chosen for each match, and the client shows its card at the
beginning (`gameplayEvent`):

| | |
|---|---|
| 2 Data Split | enemies leave twice as much |
| 3 Hunting Ground | a third Prime Anomaly, 105 seconds after the second |
| 4 Data Stream | the detectors throw out twice as much, and there are some in the last part, too |
| 5 Ammo Emissary | High-Value Targets come and leave heavy ammunition |
| 6 Super Powered | the Super comes back twice as fast |

Two of the second kind come during a match and stay for a minute (`dungeonEventID` of the `TroveDataEntity`: the client says what it is):

| | |
|---|---|
| 101 Danger Zone | one sector is closed (`destructArea`). Whoever is still there after 20 seconds loses health, and the gates into it are shut |
| 102 Counterattack | in each sector a cover with three weapons under it: rocket launchers in the Aeronautic Campus, Hive swords in the Ice Field, arc skulls in the Arcology. A shot opens it |
| 103 Restricted Submission | the two terminals of each sector are gone, and a third one is open |
| 104 Plasma Trap | pools in each sector that hurt |

The level script `S2_New_Trove` has all places (its folder "突发事件资源"): 58 for pools, three in each sector for the weapons, and the third
terminals. What the rockets and the skulls do to an enemy is in `FixPerkData` (o1027, o1031).

Ours: when an event comes and how long it stays, which pools are there at the same time, how far they reach and how much they hurt, how a closed
sector hurts, what a blow with the sword does, and that he can keep a weapon for 40 seconds.

## Catapults

`TroveParabolaLauncherPad`, two in each sector. The level script has three throws for each, and the names of the states say when: to the Prime Anomaly,
to the detector and to a gate (`Status_state` 1, 2 and 3 << 32). So they throw to the boss while his gates are open, else to the detector while there is
one, else to a gate. The client turns the catapult and makes the flight by itself.

## The tutorial

Activity 7000102, dungeon 490100, level script `Trove_beginner`, for one player. The side quest 20303 brings him there: the mark of its step on the
map (`tempEntrance_type` 3) calls `Task.TryTeleport`. Donovan-17 leads him through everything once. What he says
(`game_Trove_Beginner01` to `038`) tells the course, and the level script has the places:

1. The tower. Then the Aeronautic Campus: Dregs, the first Data, a High-Value Target.
2. A quest: start it at its beacon, hold the point, get 8 pieces of Data.
3. The first Transmission Terminal.
4. The gate to the Ice Field, a catapult, and the door to the Shifting Shrine.
5. The Ogre, his Data Nucleus and its translation.
6. The second terminal, and the top of the tower with the chest.

Ours: which enemies stand in a group and how many (the level script has a Dreg, an Acolyte and a Knight as examples), when Donovan says which line, and
that the nucleus takes 20 seconds and not 60. In the live game two rivals wait after the boss (his lines 22 to 24). They are not there.

## Rewards

Besides what every activity gives, the chest on the tower has the reward `trove_lv_1` to `trove_lv_5`. The level comes from points (`ConstData`): 400
for the first place, and 50 to 550 for what one has stored (1, 101, 151, 301, 400, 501 and 701 pieces of Data). From 200 points on it is level 2, then
400, 700 and 900. As there are no other fireteams the player is always first, so it is never less than 3.

## Where it comes from

There is no recording of a match.

| What | From |
|---|---|
| the rules above | the game's own tutorial (`GuideContent` 10055 to 10058, 40068, 40098), and `ConstData`: `TROVE_READY_TIME`, `TROVE_PLAY_TIME`, `TROVE_STAGE_DISPLAY_TIME`, `TROVE_AVATAR_DEATH_DROP_COUNT` |
| where everything stands: the tower, gates, terminals, groups of enemies, the points where one comes back to life | level scripts `S2_New_Trove`, `S2_Born_Trove`, `S2_Trove_monster` |
| what an enemy leaves: 1, an elite 5 | `S2_Trove_monster`: they have the reward `Battle_52`, one piece of Data, once or five times |
| pieces of 1, 4 and 10 | `ItemData` 9200007, 9200017 and 9200010, and buff 1718 (`BuffInfo`, `InitialStackNum`) |
| which enemies there are | the examples in `S2_Trove_monster`, by race |
| how many come, how many at the same time, when a group is there again, which race is in which sector | ours |
| High-Value Targets: who and where | `S2_Trove_monster`. One at a time, a minute between two, and 20 pieces are ours |
| which gate of the tower leads where | ours |
| quests: seconds to hold a point, until the next one, and when the golden ones begin; that one hit is enough for a sphere | ours |
| that the first boss comes in the Ice Field, after 180 seconds, and is announced 30 seconds before | message ts01166, and the parts of a match in `TROVE_STAGE_DISPLAY_TIME` |
| the gates, where they lead, who the bosses are | level script `S2_Trove_play` |
| the nucleus: 60 seconds, and that one loses it by dying | `GuideContent`, and buff 2454 (`TrovePredator`) |
| when and where the second boss comes, what a nucleus is worth, and that a boss has a sixth of his health, because two fireteams of three fight him in the live game | ours |
| detectors: when they are there, seconds to hold the point, two pieces at a time, and the enemies | ours |

`S2_Trove_monster` and the quests (`S2_Trove_area_1` to `3`) are in no list of the client's tables, so the server names them itself for
`DRGATE_LEVELS` (`tools/gamedata.py`). Whoever made the files before needs them once more: without them the activity does not open.

## What the client wants

| | |
|---|---|
| `matchData.avatarData` | `troveRank`, or the loading screen stops for good. `gameplayEvent`: a number of `TroveGameplayEventData`. Without it the film never ends for the client, and the page with the result cannot be closed |
| `TroveDataEntity.startTime`, `endTime`, `doubleTime` | the clock; until when everything counts twice |
| `TroveDataEntity.troveScore` | `{camp: {campID, teamScore, preScore, ranking, blueprints}}`. `preScore` is what he carries |
| `TroveDataEntity.showIcons`, `hideIcons` | what the map shows, by the keys of `Ets2Data/TroveMapIconData`. Gates and terminals need nothing, and `hideIcons` takes one away. `showIcons` (`{key: 1}`) is for what comes and goes, the quests and the detectors: with a gate or a terminal in it the client fails, and shows none of the others either |
| `Trove_areaFlag` of the player | 1 Arcology, 2 Ice Field, 3 Aeronautic Campus: opens the list on the left |
| `camp` of the player | 101, the first of `ActivityRuleData.teamCamp`. After the match it is 2 again |
| buff 1718 | its stacks are the Data that he carries |
| `OccupyPointPVE` | `statusCode` (`UConst.OccupyStatus`), `entityIDList` with the player, and `CProgress_point`, `_rate` (per second) and `_refreshTime`: the client counts on by itself |
| `Destructible` (a sphere) | `Status_state` 0 is its look, an effect. It needs a `charid`, also an empty one (`s3127`), or the client cannot make it |
| `TroveDataEntity.activeMiners` | `{key: {entityKey, startTime, endTime}}`: the clock on the left. `nextDropTime` of the `TroveMiner`: it opens |
| `TroveDataEntity.bossStatus` | `{key of the boss: {bossID (the same key), bossIcon, bossState (`UConst.TroveBossState`), countdownTime, camps: [camp]}}`. The pictures are called `icon_boss_captain` and so on. `camps` has to be a list |
| buff 2454 | he carries a nucleus: the shield, the clock and the entry on the left |
| `Trove.OnBlueprintSuccess(player, area)` | "... translated a Data Nucleus" |
| `SpaceDrop.PickSceneDrops([ids])` | he has walked over Data (other things on the ground come with `PickDrops`). The answer is `PickSceneDropSuccess(id)` |
| `Interact.OnInteractEnd(1015)` | he has used a terminal |
| `Dungeon.Succeed` | `campRanking`, and 4009 in `avatarInfo`: the Data that he has stored |

The client's own list of the events (`TroveRandomTipsUI.ShowTip`) reports an error of its own at the end of its turning; the card with the event comes
all the same.

## The page: rank, Season Rank, weekly challenges, Talent Deck

`server/research.py`. The client draws all of it from properties of the player, `Trove_` and:

| Property | What |
|---|---|
| `rank`, `rankScore`, `maxRank`, `rankRewards` | the rank (`TroveRankData`), the score, and the ranks whose reward waits (`Trove.GetTroveRankReward`) |
| `seasonLevel`, `seasonExp`, `rewards` | the Season Rank (`TroveSeasonLevelData`), and the levels whose reward waits (`Trove.GetSeasonLevelReward`, 0 for all) |
| `weeklyTask`, `targetData` | the challenges (`TroveTaskData`, `TargetListenData`): 0 in progress, 1 done, 2 claimed (`Trove.GetAllTaskReward`); and how far each is |
| `cardBag`, `cardPages`, `case`, `point` | the cards he has (`TroveCardData`), the four decks, the one in use, and his Research Emblems |

- The four tables come with `tools/gamedata.py`. XP for the Season Rank and Research Emblems are items of the rewards (classes `troveExp` and `troveTalent`).
- A recording has a player with one challenge of each of the four groups, the cards 1001, 2001 and 3001, and 1001 in his first deck. So does a new one here.
  In another one the reward of a rank is claimed.
- The deck opens after the side quest 20303. The fourth place in it needs Season Rank 5.
- A place in a match is worth `baseScore` of the rank, and `streakScore` for one win after the other. That these two are added up, and nothing else, is ours:
  `playScore`, `activeScore` and `eloKValue` are not used. A new season begins at `resetRank`; that its score is the lowest of that rank fits the scores of
  other players in recordings.
- The cards do what their texts say. Ours: the parts of the damage are added up, how far the zone of a detector reaches (25 m), that Central Excitation gets
  a stack for each enemy defeated while a quest is active, and that an "overshield" fills up the shield. Those about Lightbearers (2001 to 2008 but 2006) have
  nothing to do here.

## Not there yet

- The other fireteams, and so the ranking: he is always first.
- On the big map only the gates are to be seen, although the list on the left knows the detector.
- The shield that a golden quest gives, and the walls around a detector.
- What is special about the Ogre.
- Three of the events for a whole match: Proliferating Echoes and Close Range Support are about other players, and for Lockdown nothing says which
  half of the map is closed. That there is less heavy ammunition elsewhere during the Ammo Emissary.
- The server now sends the selected deck's passive `TroveCardData.addSkills` records during ordinary matches.
  It removes them on exit or deck changes and leaves weapon slots alone. The client effects still need verification,
  including whether they stack with the existing server effects.
- The cards Adapter, Boogieman, Group Work and half of Academic Pirate: abilities that charge faster, running faster, coming back sooner. Weekly challenges that
  want friends or other players are left out.
