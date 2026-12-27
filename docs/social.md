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

| 16 | 0, `cmd` 19 | What time it is → `{"ts": seconds}` |
| 16 | | A search for players (`name`, `cursor`, `limit`) → `{"users": [{"aid"}], "cursor"}`. We go by what it holds: there are two of them |

Every other question gets `{}`. The client is content with that.

An error is a number in the header (`errorcode`). What we say without being asked (a push) is a frame with command 0, `rpcid` `P1`, `P2` and so on, and
in the header of the first one `metaData: {"first-push-packet": "1"}`.

Online is who has a connection to this service. A connection belongs to the first player that it names, and ends
when he comes with another one. **Nobody checks that he is that player**: that
has to come before the server lets in anybody from another computer. Error 500 is one of ours, when the saved friends cannot be read or written: then nothing
has happened, and nobody is told. What players write to each other is not in the log.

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

`server/mail.py`, tested by `tools/test_mail.py`; **not tried in the game yet**. The list, reading and taking are as in a recording of
the live game (2026-12-27, client 1.3.61482375). The letters come from a file that you write yourself, `runtime/mail.json`:

```json
[{"id": "hello", "title": "Hello", "text": "Welcome back", "from": "Lightkeeper", "items": {"2500023": 100}}]
```

Every character gets each letter once; an `id` that is new is a new letter. `items` are the numbers of `ItemData`. Without the file there is no mail.

- Part `igc`, `cmd` 323, asks for the list (`before_time`, `limit`, `excludeStates`) → `{"count", "has_more", "nextCursor", "data": [letter]}`; `nextCursor` is -1
  when there are no more. `cmd` 329 says what the player has done with some (`mails`: a letter and its new `states`, such as `read`), and gets each
  whole letter back as `{"mails": [{"mail": letter}]}`, with all its states and not only the new ones. Further
  questions: how many there are (→ `total`), those of a time (`beg_ts`, `end_ts`), certain ones (`mailIds`). We do not
  know the numbers of these, so the server goes by what a question holds.
- A letter (`MailInfo`): `mailId`, `uniqueId`, `title`, `content`, `type` (0: normal), `states`, `extra` (JSON as text), and `send_at` and `valid_time` in
  milliseconds. The client hides it when `send_at + valid_time` is over.
- What is in it is asked for on the game server: `Mail.GetSingleMailReward`, `Mail.GetAllMailReward` → `Mail.GetMailRewardResult` with the letters,
  and then `Item.OnReceiveItems` with the source `Mail`. After that the client marks the letter as read once more, and the answer has `rewarded` too.
- **What is in a letter** is in `extra`: `itemDict` (number of the item as text → how many), and `equipList`, `artifactFragmentList` and `moduleList` for
  weapons, artifacts and mods (empty in all four letters of the recording, so we do not know what they hold). `mailTemplateID` is the row of `MailTemplateData`
  whose texts `title` and `content` name (`TID_CA.MailTemplateData.2006.title`); 0 for a letter with texts of its own, as ours are.

## Friends

`server/friends.py`, tested by `tools/test_friends.py` with several players over loopback; **not tried in the game yet**. Saved in the folder `social` next to the characters, a file for each save
(`runtime/social/gate_db.json`). The launcher does not know it: it stays when a save is renamed, copied or deleted there.

What the questions and answers hold is from the scripts of the client (`SocialAndFriendClient`, `FriendComponent`, of an older version than Season 7).
Their numbers (`cmd`) are from the running game, see below.

| `cmd` | Question | Answer |
|---|---|---|
| 27 | Invite: `target`, `intimate_relationship`, `extra` | `invitation` |
| 29 | Invitations: `cursor`, `limit`, `received` | `invitations` |
| 31, 33 | Accept, decline: the whole `invitation`; `reason` | `invitation` |
| 41 | Status: `status` | `status` |
| 43 | Friends: `cursor`, `limit` | `friends`, `total` |
| 47 | No longer friends: `target` | |
| 49, 51 | Block, no longer block: `target` | |
| 71 | Blocked players: `cursor`, `limit` | `blacklist`, `total` |
| 55 | Note: `target`, `note` | |
| 57, 91, 85, 59, 61 | Groups: new, rename, delete, list, put somebody in one | `group`; `groups` |
| 227 | Settings: `keys` | `configs`: {name: {`v`: {any name: value}}} |

Pushes: 26 a friend comes or goes, 36 an invitation has come, 38 it was accepted, 40 declined, 46 a new friend, 54 one less; each with `user` or
`invitation`. A contributor's recordings show 38 (`status` 1) at whoever invited, and right after it 46. The client also has 222 and 224, somebody
has blocked him or no longer does, and asks for a list of those (225): we do not tell him.

Some of it goes through the game server instead (`FriendComponent`), and is answered there: `Friend.AcceptInvitation(invitation)`,
`Friend.DeleteFriend(aid, …)`, `Friend.AddBlackList(aid, entity)` and `Friend.RemoveBlackList(aid)` → `Friend.On…(aid, error)`, 0 when it went well.
`Friend.ReqSpaceOtherAvatars()` → `Friend.RespSpaceOtherAvatars([[aid, position], …])`, the players nearby.

Ours: only the player who was invited can answer; a blocked player is not told so, his invitation just does not arrive; the limits; an invitation is
kept for seven days. A player who is not here has the name card that he had when he left.

## Chat

`server/chat.py`, tested by `tools/test_chat.py`. Whispers and groups, saved with the friends, the last 200 messages of
each. Questions and answers are from the scripts (`InGameChatClient`, `ChatComponent`), the numbers from the running game.

| `cmd` | Question | Answer |
|---|---|---|
| 49 | A new channel: `targets`, `p2p`, `channelName`, `extra`. More players for a group: `channelId` or `channelInfo`, `targets` | `channelInfo` |
| 53 | Channels: `cursor`, `limit`, `type` | `channelInfo` (a list), `count`, `nextCursor` (-1: no more) |
| 55 | Say: `channelId`, `message`, `messageType`, `extra`, `at_all`, `at_aids` | `done`, `messageId` |
| 57 | Read up to: `channelId`, `ts` | `channelId` |
| 61 | Messages: `channelId`, `beforeTime`, `afterTime`, `limitTime`, `limit` | `channelInfo`, `messages`, `summary` |
| 139 | What is unread: `ts` | `fetchId`, `ts`; the channels come as push 142: `fetchId`, `infos`, `isLast` |
| 143 | Leave: `channelId` | |
| 115, 159, 289, 291, 317 | For the owner of a group: out with `targets`, a new `channelName`, a new owner `toAid`, delete it, `channelInfo.extra` | 317: `channelInfo` |
| 215 | Which part of a world channel is his: `channelId` | `channelId` |

Pushes: 132 a message (`message`; the sender gets his own as well, his client waits for it), 146 a channel (`aid`, `channelChangeType`,
`channelSummary`, `changeMembers`). Times are in milliseconds.

- The client goes by the first letter of a channel's id: `P` a whisper, `U` a group, `W` a world channel. In a summary, `type` 3 is a group.
- Error 40032 makes it forget a whisper and ask for a new one: it is the answer about any channel that the player is not in.
- `channelChangeType`: 0 left, 1 a new name, 2 sent away, 3 new `extra`, 4 joined, 5 members, 6 created, 7 and 10 voice, 8 voice state, 9 deleted,
  11 a new owner, 12 a manager. In a summary, `type` 0 is a whisper, 2 a channel of the server, 3 a group, 7 voice, 8 for a while (from recordings).
- Whoever knows the id of a group can come in, unless its owner has blocked him or sent him away (then only the owner can ask him in): the client sends it in invitations. He sees what is said from then on. What a blocked player writes in a whisper, only he sees.

The world and the place where one is: the game server says which channel that is, as properties of the player (`ChatComponent.GetChannelID`):
`Chat_officialChannels` = `{12: {"subUniChannelId": id}}` for the world, `Chat_sceneChannelId` for the place, at every arrival. A place of the
open world, such as Haven, is one channel for all; a mission is the player's own. Only who is there can read or write, the last 200 messages are
kept until the server stops, and nobody sees what a player he has blocked writes. `Chat.ReqOfficialChannelMemberUIds` to the game
server gets `Chat.RespOfficialChannelMemberUIds(channel, uids)`.

The channels of the fireteam and the clan are not there, nor is the voice chat.

### Where the numbers are

The classes `SocialFriendDataCmd` and `InGameChatDataCmd` (UniSDK, `DataCmd`) hold the numbers of all questions; the dump of the scripts does not have
them, the running client does: they are entries (name, number) of a dict, next to each other. An answer is the question's number + 1, and a push the
number of its `CmdOn…` + 1: `CmdOnRecvMessage` is 131, the message comes as 132.

With Season 7 (2026-12-26), one client: the client asked for its friends, groups, the unread, the world and Haven, took all answers without an
error, and stood in Haven. Not tried in the game yet: invitations and messages between two players.

## Rankings

`xyq-rank`, and the second tab of the titles: `docs/rankings.md`.

## What is ours

- The numbers of the parts, the address, and that the token is not signed.
- **Current Season** and **Lifetime** are the same: the server counts what the player has done, but not in which season.
- Of the stages of Operation Cordon we fill in one for each tower.

## Not there yet

- Commendations, gold medals, matches of the Crucible.
- Fireteam and clan channels, voice; the timeline (Updates), the Mentor Handbook. That somebody has blocked the player (`CmdOnUserBlocked`, its number is not known).
- What `PersonalInterface.SetRoleExpression` chooses for the poses.
- One or a few impressions that the client has not released make it report an error if somebody owns them. We only saw that by giving a test
  character every single one.
