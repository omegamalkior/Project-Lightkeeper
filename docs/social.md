# The second service: profile, name cards (and later rankings, mail, friends)

The client is logged in to two servers at once. Most of the game runs over the game server (`server/gate.py`). A second one, "UniSDK" or
"SocialMatrix" in the client's scripts, has everything about other people: name cards, rankings, mail, friends, the chat, the timeline of the
profile. `server/social.py` is ours. Without it the profile says "Loading…" for ever.

All of this was read from the scripts of the client (`Client/UniSDK/SocialMatrix/`), and checked by letting the client talk to it. Nothing of it
comes from the live service.

## How the client gets there

It asks the game server for a token (`UniSDK.GetLoginToken`) and gets a JWT (`UniSDK.GetLoginTokenRet`). The client only reads the middle part:

```json
{"aid": "4816142224", "tcp": {"addr": "social.drloader.local:5222", "rc4": false}, "config": {}}
```

`aid` is the account on this service: the `uid` of the character as text. The address is the one that the client connects to. Like every
connection of the client it ends up at `server/drserver.py`, which knows the name. The token is not signed: only our own client reads it.

## On the wire

- We begin with a hello: `u32` size (12 with itself), two bytes and three `u16`, all 0. They stand for encryption and the lengths of its texts. The
  client answers with a hello of its own, ten bytes without encryption.
- After that both send frames: `u32` size with the head, `u16` part, `u8` command, then JSON.
- Part 0 is the protocol itself: the client says which version and compression it knows, we say `{"code": 0}`.
- Everything else is a question with an answer. The client sends `{"header": {"rpcid": …, "aid": …}, "body": {"cmd": n, "payload": …}}`, the
  payload is JSON in base64. We answer with the same part and command, the same `rpcid`, `errorcode` 0 and `cmd` n + 1.

| Part | Command | What |
|---|---|---|
| 1 | 1 | Keep alive |
| 1 | 3 | Which parts there are, and their numbers. The client uses the numbers that we give: 16 `svc-user`, 17 `saf` (friends), 18 `igc` (mail, chat), 19 `ngsocial` (timeline), 20 `mesh`, 21 `namecard`, 22 `socialmatrix_base` |
| 1 | 4 | Accounts: `{"aids": […]}` → `{"data": [{"aid", "name", "is_online"}]}` |
| 1 | 5 | The client's versions |
| 16 | 0, `cmd` 1 | Login → `{"client_info": …}`. If the accounts (1.4) stay empty, the client tries again every eleven seconds |
| 20 | 2 | A web service through this connection: `service`, `uri`, `post_body` (base64) → `status_code`, `response_body` (base64) |

Every other question gets `{}`. The client is content with that: no friends, no mail.

## Name cards

`xyq-namecard/GetData` says what one player's profile shows, `GetMultiData` the same for several. The client asks through part 20, or by HTTPS
(`/xyq_service/xyq-namecard/GetData`, answered in `drserver.py`) when the profile is open. It names the player (`id`, the `aid`) and the `fields`, and gets
`{"msg": "ok", "code": 0, "data": {…}}`. What we know is in `PlayerCard.fields` (`server/playercard.py`). `id` has to be the id of the player's entity: that is how
the client sees that it is his own profile.

**Stats** has a field for each kind of activity and season (`troveBattleSeason_7`) and one for all times (`troveSimpleTotal`). In each stands how often and how well:

| Activity | Field | How often | How well |
|---|---|---|---|
| Shifting Gates | `trove` | `playTimes` | `best`: the Season Rank |
| Gauntlet: Onslaught | `gh` | `passTimes` | `goldTimes`: gold medals |
| The Expanse | `abyssNew` | `passTimes` | `towerBestFloors`: {tower: floor} |
| Operation Cordon | `realmStrike` | `passTimes` | `periodData`: {cycle: {`levelA1`, `levelA2`, `levelB1`, `levelB2`}} |
| Control | `pvp` | `playTimes` | `kills` |
| Grandmaster | `grandmaster` | `passTimes` | `best` |

## Emblem, impression, title, theme

They are properties of the player on the game server (component `Plaque`), so the social service only repeats them. What one has are sets of bits
(`Plaque.BitsetAutoSyncFunc`, sent after the first arrival), a second set has the orange dots. Titles are a map instead: 0 new, 1 seen; some are only valid for a
time. The items (classes `plaque`, `title`, `themeSkin`) come out of rewards like all others. An emblem brings its impression along (`EmblemData`).

What a new character has (the emblem Wolfborn, two impressions, the default theme) is from a recording.

Name (`Name.Rename`) and intro (`PersonalInterface.SetSignature`) can be changed on the same page: the first new name is free, any other costs a Rename
Card; the intro five times a month, as the client says.

## Mail

`server/mail.py`, tested by `tools/test_mail.py`; **not tried in the game yet**. The letters come from a file that you write yourself, `runtime/mail.json`:

```json
[{"id": "hello", "title": "Hello", "text": "Welcome back", "from": "Lightkeeper", "items": {"2500023": 100}}]
```

Every character gets each letter once; an `id` that is new is a new letter. `items` are the numbers of `ItemData`. Without the file there is no mail.

- Part `igc`, `cmd` 323, asks for the list (`before_time`, `limit`, `excludeStates`) → `{"count", "has_more", "nextCursor", "data": [letter]}`. Further
  questions: how many there are (→ `total`), those of a time (`beg_ts`, `end_ts`), certain ones (`mailIds`), and what the player has done with some
  (`mails`: a letter and its new `states`, such as `read`). We only know the number of the first, so the server goes by what a question holds.
- A letter (`MailInfo`): `mailId`, `uniqueId`, `title`, `content`, `type` (0: normal), `states`, `extra` (JSON as text), and `send_at` and `valid_time` in
  milliseconds. The client hides it when `send_at + valid_time` is over.
- What is in it is asked for on the game server: `Mail.GetSingleMailReward`, `Mail.GetAllMailReward` → `Mail.GetMailRewardResult` with the letters.

How a letter shows its items before they are taken is not known: that part of the client was not in memory when its scripts were read. So say it in the
text. If the button for taking them does not appear either, the items cannot be had yet.

## Rankings

`xyq-rank`, and the second tab of the titles: `docs/rankings.md`.

## What is ours

- The numbers of the parts, the address, and that the token is not signed.
- **Current Season** and **Lifetime** are the same: the server counts what the player has done, but not in which season.
- Of the stages of Operation Cordon we fill in one for each tower.

## Not there yet

- Commendations, gold medals, matches of the Crucible.
- Friends (`saf`), the timeline (Updates), the Mentor Handbook.
- What `PersonalInterface.SetRoleExpression` chooses for the poses.
- One or a few impressions that the client has not released make it report an error if somebody owns them. We only saw that by giving a test
  character every single one.
- Name cards of players who are not online on this server.
