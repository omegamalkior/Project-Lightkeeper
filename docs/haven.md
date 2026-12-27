# What there is to do in Haven

Besides its people ([quests.md](quests.md)) and the football ([football.md](football.md)), Haven has things to use and to look at.
`server/haven.py` creates them. Client 1.4.64158322.

Each of them stands in one of the client's **level scripts**, with its place and most of its properties, but the client only shows
what the server creates: `THINGS` lists which ones. What one can do with a thing is not in the scripts. That is from recordings of
the live game ([recordings.md](recordings.md)), or from what the client calls. `tools/gamedata.py` saves the scripts; a missing one
only leaves out its own things, and the server's log says so.

| Thing | Class (level script) | How it works |
|---|---|---|
| benches and chairs | `InteractDressEntity` (`FootBall`) | the choice 157, *Sit*. The server puts the player into `currentUseAvatarID`, and the client seats him (`dressID`). When he moves: `AvatarLeaveDress()`, and the server empties it |
| arcade machines in the bar | `GameArcadeEntity` (`FootBall`) | `EnterGameArcade()`, then `currentUseAvatarID` as above, and the client starts its game. `LeaveGameArcade()` |
| the bounty board | `InteractEntity` (`NewHaven_npcLayout`) | the choice 178 opens the screen `Bounty` ([bounties.md](bounties.md)) |
| the archives | `InteractEntity` (`NewHaven_npcLayout`) | the choice 7 opens the films of the seasons (`DataTimelineUI`) |
| a cat | `InteractDressPairEntity` (`Haven_collection`) | see below |
| chickens | `HarmlessAnimal` (`FootBall`) | the client does it all |
| the gate to the Realm of the IX | `SceneModelEffect` (`NewHaven_npcLayout`) | hidden until the story comes to it, in 10164 ([quests.md](quests.md), "Who is away"). In front of it is a `SpaceRadar`: the live server noticed there that somebody walks in. What it did then we do not know |
| flags, birds, the globe | `SceneModelEffect` (`Haven_Flag`), `SceneEffect` (`NewHaven_npcLayout`) | birds come by now and then: `createTime` and `nextPlayTime`, after `randomMin` to `randomMax` seconds |
| the names of places | `POILandmineMgr` (`Haven_LvCtrl`) | the client shows the name when the player comes in |

All of them need their direction next to their position ([football.md](football.md)): the client looks for the player in front of an
arcade machine, and seats him that way.

## The cat

The script has 18 places for a cat, on the floor and on tables. In the recording there is one, created at the beginning of the day.
So every day has its cat (chance decides which).

| Client | Server |
|---|---|
| the choice 148 | `currentUseAvatarID`: the player kneels down |
| `CommitFish(fish)`: he gives it a fish, or `CommitFish(0)`: he only pets it | `index`, one of `succDresses` (`InteractDressPairData`): what the two of them do now. With a fish also `Destination.CommitFishResult(right, fish, type)` |
| `AvatarLeaveDress()` at the end | `index` 0 and an empty `currentUseAvatarID` |

`failDresses` are for a cat that does not like the fish ([fishing.md](fishing.md)). What it wants "changes from day to day", says the client's help: one of
the types of `ClanFishData` (`tagBodyType`, `tagColorType`, `tagPlaceType`; a fish can be of up to three). When it is the wrong fish, `type` tells the player
which one the cat wants, and he keeps his fish. For the right one there is a present (`Treasure_cat_fish`). After that he can only pet the cat
(`Destination_catExtraItemObtained`), until the next day: that is ours.
