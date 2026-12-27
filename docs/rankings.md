# The rankings and their titles

The page RANKINGS of the Ghost menu, and the leaderboards of the activities. `server/rankings.py` answers; the players on them are those of this
server, online or not. All of this was read from the scripts and tables of the client. **It has not been tried in the game yet.**

## What the client asks

It is a web service like the name cards (`docs/social.md`): `/xyq_service/xyq-rank/…`, answered with `{"msg": "ok", "code": 0, "data": {…}}`.

| Path | Question | `data` |
|---|---|---|
| `/get_rank` | `board`, `uid`, `start_pos`, `limit` | `rank`: a list of `{uid, score, info, pos}`, and `score`, `info`, `pos` of the player `uid` |
| `/get_board_info` | `board` | `{"board_size": n}` |
| `/query_rank_with_score` | `board`, `uids` ("1,2") | `{uid: {score, info, pos}}`, for friends |
| `/get_entity_detail` | `board`, `uids` | `{uid: info}` |

- `board` is `<server>@cur_board_<RankData>`. `season_board` (earlier seasons) and `lbs_season_board` (regions) are always empty here.
- `pos` counts from 0, and -1 is nobody. The best one has the most points. On boards with `reverse` (times) the client turns the sign around, so
  the scores are negative.
- `info` is the text of a Python dictionary (`UniSDKUtils.UnserializeData`: `ast.literal_eval`). The names of the fields can be shortened to
  numbers, but do not have to be. The own `info` must be a text: a dictionary is ignored there.
- The rows look up `rankID` and `roleID` in it without asking whether they are there. `name` is for players without a name card, who are not
  online. Boards of fireteams (`isMulti`) need `teamMembers` and `teamData` {uid: {…}}.

## The boards

| Board | What counts | Score |
|---|---|---|
| 2010 | Shifting Gates | The points of the Season Rank, of this season |
| 2017 to 2020 | Sparrow races, one for each track (`RankConfig.space2sparrow`) | The best time; `costTime` and `vehicleID` in `info` |
| 2026, 2126 | Operation Cordon, the tower of `RankData.gameplayID`, this cycle | The stage × 100,000,000 + its points |
| 2037 to 2040 | A fish each (`FishRankData`) | The heaviest one in kg; `size` in `info` |
| 2041 to 2044 | The Expanse, a row of towers each (`DCRoleTowerData`) | Floors × 100,000 + 36,000 − tenths of a second. More than 90 floors: × 1,000,000 + 216,000 |
| Others with `reverse` | The activity `RankData.gameplayID` (operations, raids) | The best time |

The best times on the tracks are only kept from now on (`tracks` of the character); before, there was one time for all four. The scores of
Operation Cordon come from `best` in its save (#198). Without that, its two boards are empty.

## The titles

Second tab of the titles in the profile. `RankTitleData` says which places of which board have one; `RankLevel` 1 is the whole server, the others are
regions. Properties: `Plaque_rankTitleData` {title: {`isNew` (1: new), `rank`}} and `Plaque_curRankTitle` {`titleID`, `rank`}, which is also `rankTitle` on
the name card. Calls: `Plaque.PutOnRankTitle(title)`, `PutOffRankTitle()`, `RankTitleNotIsNew(title)`. The client can put on the best one by itself.

## What is ours

- A player has the title as long as he has the place. The live game gave them out at the end of a season. They are looked at when he logs in and
  when he opens a board.
- For The Expanse, that the floors and times of all towers of a row are added up. How they fit into the score is the client's.
- That the points decide within a stage of Operation Cordon. The client only shows the stage.
- Fireteams are one player: nobody else can be with him yet.
- For times and The Expanse, the character shown is the one he plays now; which one it was is not saved.

## Not there yet

- Boards about what the server does not keep: clans (4016), 2051, characters, recharging. They are empty.
- Regions, earlier seasons, and the rewards for a place.
- `RankingUI.py`, the page itself, is not in the scripts that we have, because nobody has opened it there. Only its rows and what fetches them are.
  So whether it needs more, such as the property `Rank_rankData`, has to be seen in the game.

`tools/test_rankings.py` tries all of it without the game.
