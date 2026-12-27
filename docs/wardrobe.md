# The wardrobe and the emotes

The pages of a character for his looks. `server/wardrobe.py`, tested by `tools/test_wardrobe.py`. **Not tried in the game yet.**

Read from the scripts of the client (`DressComponent`, `EmoteComponent`, `ExteriorUitls`; `UConst.DressSlot` has the slots).

| Property | What |
|---|---|
| `Role_roleData[role].dresses` | {slot: item}: `roleDress`, `ghost`, `vehicle`, `reliquary`, `teleportEffect`, `helmet` |
| `… .dressSuit1` to `dressSuit4`, `dressSuitIndex` | his saved outfits, and the one that he wears; -1: none |
| `… .roleEmoteSlots`, `roleSettleEmoteSlots`, `roleBadgeEmoteSlots`, `roleBubbleEmoteSlots` | {place: item}: emotes, those after an activity, badges, and those of the chat. The client has its own for an empty place |
| `Dress_dressData` | what one sees now: {slot: item} |

| Call | Answer |
|---|---|
| `Dress.ChangeMultiPartsDress(role, {slot: item})`: a whole set | `Dress.OnEquipMultPartsSuccess(role)`; until then the screen is locked |
| `DressSuit.SwitchSuit(role, number)`: a saved outfit | `Dress.OnSwitchSchemeSuccess(role, number)`; the same |
| `Vehicle.PutOnRoleVehicle(item, role, everybody)` | `Vehicle.OnRoleVehicleChanged(item, role)` (`docs/sparrow.md`) |
| `Dress.ChangeDressRedDotState(item)`, `Dress.ChangeDressSuitRedDotState(suit)`: he has looked at it | the sets of bits `dressItemRedDotState` (by `bitSetIndex`) and `dressSuitRedDotState` |

## Calls whose names are worked out

The scripts for changing one thing at a time, for saving an outfit and for choosing an emote were not in memory when they were read. The client sends a
call as a number, a hash of its name, so a name can be checked once the client has sent it. That is how we know `Vehicle.PutOnRoleVehicle`: it was
recorded as 1567368857. The answers are in the scripts (`Ghost.OnRoleGhostChanged`, `Emote.OnChangeEmoteSlotResult(role, place, emote)`, …), and from
them come the names in `GUESSED` and `Emote.Change…Slot`, `Emote.Apply…ToAllRole`, `DressSuit.SaveSuit`. **None of these has been seen yet.**

If something does not change in the game, the log of the server has a line such as `<- ….#123456789('h308', 3, 6400018)`. Then

```powershell
python -I tools\rpcguess.py runtime\server.log
```

looks for names that fit such numbers. One in 300 fits by accident, so it has to make sense as well.

## What is ours

- What a character cannot wear, or the player does not have, is left out. An emote only has to be one of its kind: we do not know which ones everybody
  has from the beginning.
- When he changes something by himself, or a saved outfit does not fit as a whole, he wears none of his outfits any more.
- Emotes for all characters: they get the same ones in the same places, and lose their own in the others.

## Not there yet

- Colours (`Dress.SaveChromatic` and others), stickers, plumes of the Sparrow, looks of weapons, and the emotes that one makes oneself (`AIEmote`).
- The greeting (`defaultSayHiEmote`), and names for the outfits.
