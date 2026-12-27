# Recordings of the live game

Recordings of real sessions show what the live server answers, in which order and when. That replaces guesses in the
emulator. `tools/recording.py` prints one as text. It only reads files that are already readable; it does not record and
decrypts nothing.

**Recordings are private.** They hold account ids, and the names and characters of other players. They never go into the
repository, an issue or a pull request. Write down what you learn from them instead.

## Reading one

```powershell
python -I tools\recording.py C:\path\to\recording.zip --out runtime\recording.txt
python -I tools\recording.py C:\path\to\recording.zip --grep "Gacha|OnReceiveItems"
```

```
  558   10.0 client  me.Gacha.StartGacha(1002, True)               the client calls the server
  558   10.0 server  me.Gacha.MultiGachaResult(1002, {...})        the server calls the client
  558   10.0 server  me.Gacha_featuredGachaCount = 48              a property has a new value
  271    4.0 server  new Monster3 {'maxhp': 3619.5, ...}           something appears
```

`me` is the player who recorded it. Methods and properties travel as numbers. Their names come from two files that everybody
makes from his own copy of the game, with the game running (they stay in `runtime/`):

- `runtime/rpc_names.json`: `tools/pydump.py PID runtime/dump.json`, then `tools/rpcnames.py runtime/dump.json
  runtime/rpc_names.json`. The dump only has code that the client has loaded, so make it in a place, not at the login.
- `runtime/tables/UPropertyPath.json`: `tools/livetable.py PID Universal.UPublic.UPropertyPath --out
  runtime/tables/UPropertyPath.json`.

## Your own character

A recording that begins before the login has everything that the player owns: it comes to the client in one piece. `tools/character.py`
brings that over, so that you can go on with your character in the emulator:

```powershell
python -I tools\character.py C:\path\to\recording.zip --look    says what is in it, and changes nothing
python -I tools\character.py C:\path\to\recording.zip           puts it into runtime\gate_db.json; close the emulator first
```

The server also does it by itself: put your recording into `runtime\recordings`, and start the game as usual. When the server starts, it brings
over the characters in there that it does not have yet (`server/newcomers.py`), and leaves everything else as it is; `runtime\server.log` says
what it found. Put only your own recordings there.

The character is next to those that the emulator has already: when there are several, the client asks at the login who it shall be.

- His characters with their levels and looks, weapons, artifacts, weapon mods, bags, wardrobe, draws, finished quests, tutorials and so on
  become what the emulator saves about a character.
- So does what he has done in the season, its Battle Pass, Operation Cordon, the Realm of the Nine and the Legendary Campaign, as long as it is
  the same season and the same cycle here. What is counted by the week or the day begins anew.
- What the emulator does not run, but the client shows (achievements, titles, statistics, the fish he has caught), is kept as it was:
  `KEPT` in the tool, `kept` in the database, and the client gets it back at the login (`Characters.props`).
- Nothing about other players is taken over: no friends, no clan, no chat, no mail.

It needs the two files from above and the client's tables (`tools/gamedata.py`). Tested only with a new character so far (issue #78).

## The files

One file for each message: `NNNN_c2s.bin` or `NNNN_s2c.bin`, with `[u32 length] [u16 message] [protobuf]`, sometimes several
in a row, and an `index.json`. What to know:

- The direction in the name is not reliable. The message is: `0x8000` is from the client, with a message for the game server
  inside (`gate.GAME_SERVICE`); everything else is from the server (`gate.CLIENT`): 8 `update_aoi_info`, 9 `update_aoi_guid`,
  10 `update_aoi_props`, 12 `area_create_entity`, 14 `set_space_data`, 15 `traceroute`, 16 `ping`.
- What the server sends is there two or three times. The reader leaves out the copies.
- A long message is several files of up to 128 KB, one after the other in its direction, and only the first begins with a length. That of a player who
  has played for long is one of these. The reader puts them together.
- `index.json` has the time of each message (`t_ms`), unless the recorder was stopped the hard way. Then the reader goes by
  the pings, which are 2 seconds apart.
- Somewhere in the middle there is a stretch of older messages, from about two and a half minutes earlier. The reader
  prints a line where the time jumps back, and where it goes on.
- Everything about a player comes once, at the login. A recording that starts later does not have it.

## How the live server talks

Different from what the emulator sends, although the client understands both:

- **Its calls are inside `update_aoi_props`.** A `PropItem` with `oper` 48 is no property but a call: field 5 is the
  `AreaMessage` (entity, method, arguments) that `entity_method` would have. So calls and changes of properties keep their
  order, and an ability is one message.
- **Names of properties are numbers.** Field 8 of a `PropValue` is the place of the name in `UPropertyPath.Data`, from 1.
  In `area_create_entity` they are text.
- **What kind a property is** is its `oper` in `area_create_entity`: 39 int, 40 float, 41 str, 42 list, 43 map. The client wants that
  kind in every change (6 to 10), or it reports a `TypeError` and the property stays as it was.
- **Lists.** With the path of a list: `oper` 12 empties it, 20 (int), 22 (str) and 26 (list) add an element, 25 removes the
  one at the index in the name, 29 (int) and 31 (str) replace it.
- **Ammunition**: `Backpack_weaponData.<uid>.bulletNumMask` after every shot: the number of the shot `<< 10 |` the bullets
  left in the magazine; after a reload minus the full magazine. `ammoNum` is the reserve.
