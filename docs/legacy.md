# Legacy

`server/legacy.py`. Activities > Adventures: clusters and enemies leave detritus. The player picks it up, up to 60, and brings it to the
Sentinel's Piece in the middle of the square. With some of it a portal opens, to a room with a boss, who has much more. When all that is needed is
there, he gets a chest. In the client its type (`ActivityRuleData.gameplayType`) is 9.

All forms of the menu are there: Arc (Fallen; activities 1400101, Heroic 1400401), Solar (Hive; 1400201, 1400501), Void (Cabal; Heroic: 1400301) and
Absorption (1400001: the first or the second), all in dungeon 320101. Which race and element a form has is in `ActivityRuleData.challengeInfoNew`.

## Where what comes from

| From the files of the game | From a recording | Ours |
|---|---|---|
| the clusters, the places of the enemies, the three rooms and their bosses, the portals, the thieves and where they steal, the chests (level script `Legacy_Sewer_mix`) | how much an enemy, a boss or a cluster leaves | which side of the square and which room: at random, the side never twice in a row |
| which enemies there are, for each of three races (folder `怪物范例`) | when enemies and clusters come, and how many | how fast the thieves steal, and that they come with every second wave |
| how much is needed: 180, or 230 in the Heroic form, and the portal at 35 or 50 (the client's `ConstData.LEGACY_SCORE_THRES`) | that the portal is open for 75 seconds, and that the way back is there from the beginning | that he may stay in the room as long as he wants, and that the run goes on without the boss if he does not go there |
| how much he can carry (`ItemData.pickupCap`), the rewards (`GameplayRewardData`) | the messages, the lines that say what to do, where he stands after the portal in the right room | that the Heroic form has clusters with an element; the recorded run had none |

The recording is one run of the Arc form in its first difficulty, one player with two bots. The other forms work in the same way here; nobody has
recorded them.

## A run

1. Four soldiers and two clusters stand near the entrance. With the first detritus that he brings it begins (`ts01055`).
2. A wave comes on one side of the square: eight soldiers, one of them a sniper if that side has a place for one, a captain, and two clusters. With no
   more than five enemies left, 3.2 seconds later the next one comes on another side.
3. With 35 the portal opens (`ts01083`, `roomAvailable`, `stageTimeout`). In the room are a boss, three elites, seven soldiers and a cluster at each
   of its places. The enemies in the square are gone.
4. After that a wave has four elites and four clusters, and the next one comes when all are dead.
5. Two thieves go to the Sentinel's Piece (`ts01077`, `LegacyThiefArea`), and take from it until they are killed (`ts01078`). While they are there two
   more clusters come.
6. With 180 it is over. The chest comes, and he is taken there if he is far away.

| It leaves | |
|---|---|
| a soldier | 1 |
| an elite | 6 |
| a cluster | 3 |
| the boss | 10 at half of his health, 10 at the end |
| a thief | 5, and what he has stolen |

## The data entity

`LegacyDataEntity`, created when the player arrives:

| Property | |
|---|---|
| `stage` | 0 before, 1 collecting, 2 and 3 over: the bar shows "MAX" |
| `collect`, `totalCollect` | what he has brought (the bright part of the bar), and that with what he still carries (the grey part) |
| `maxCollect` | the most that he has had |
| `roomAvailable`, `stageTimeout` | the portal is open, and until when |
| `collectorID` | the entity of the Sentinel's Piece (`DropItemCollectEntity`) |
| `stealing`, `stolenNumber` | a thief is at it, and what he has |

`OnPlayerStore(player, number)` on it shows "Infused Detritus +20" on the screen. How much the player carries is in his own property
`Task_etsResourceData`: `{name, icon, limit, value, nodeID}`, where `nodeID` is the name of what he brings it to. An empty one takes it off the screen.

## The clusters

`LegacyDestructibleCrystal`. At each spot the level script has one for each element and one without; only the name says which it is. The
client's page with the rules says: a Light Cluster explodes upon any damage, one with an element only when it is hit with the same. It has a tenth
of the health of a soldier, so a weapon may need more than one shot; an ability breaks it at once, which is ours.

The one without an element looks as `charid` `s4140` and `sunshinePrefabID` `Legacywuxianzhishuijing` say (from the recording). Those with one
need `charid` (an invisible model, `s3127`), the shape, `canReportIdleEffectID` for what one sees, and `customDestroyEffect`. Without `charid` the
client can't load it.

## Not there yet

- The high difficulty with a clock (the client shows one when the player has buff 1853), and perks from the Chaotic Space.
- The special rooms (`SRMA`, `SRMB`), and the clusters and enemies that the reward room has.
- What the clusters and the Sentinel's Piece look like as it fills up (effects e30929 to e30937).
- What the bosses do. The shields of the enemies ("Elemental Modifiers" in the menu) are in `docs/shields.md`.
