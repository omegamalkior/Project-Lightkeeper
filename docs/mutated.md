# Mutated Shield

Activities > Season > Mutated Shield (activities 4600101 to 4600104): eight operations and strikes in which some enemies have a shield that only a Light
ability can break. One needs a Light Ability Card to get in. The code is `server/mutated.py`. Nobody has recorded it, so everything here is from the
game's own files, or ours.

## What the game's files say

| Table | What |
| --- | --- |
| `ActivityRuleData` | 4600101 and so on stand for one of several activities a day (`gamePlayListRotate`), of type 46 with `enableMutatedShield`. Which one it is today is ours, as for the raids |
| `MutatedShieldGameplayData` | for each of these: the kind of shield (`shieldType`), how much of it (`shieldValue`: 1,000 or 10,000), and what else its owner does (`perkID`) |
| `MutatedShieldTagData` | the six kinds. 1 Red Flare, 2 Extreme Lightning and 3 Void Erosion want an ability of the same kind. 4 Incineration, 5 Blinding Light and 6 Venom Miasma want one of the easy kinds first (`baseShieldTag`) |
| `MutatedShieldSkillItemData` | the 420 cards (items of type 549): the skill, the task (`targetID`), and what a hit takes from a shield (`value`: 100, 1,000 or 10,000, by the quality) |
| `TargetListenData` | the tasks, such as ten Cabal with a machine gun: weapon (`gunType`), race or kind of enemy (`prototype`), or an element for those with an ability |
| `SkillLite/SkillInfo` | the skills 2960 to 2962 and 2966 to 2968, with `mutatedShieldTag`. They are on a button of their own, where the fist was, and come back after 36 seconds |
| `GameplayModifierData` | the perks: `msAegis01` nothing hurts the others near him every now and then, `msHeal01` they get 5 % of their health back every 10 seconds, `msOverload01` they hit harder, `msCage01` he locks up a player |

The cards drop in Heroic and harder strikes and operations (`Skill_Card_3`, `Skill_Card_4` and others in `RewardDetail`), and the shop of the season sells a
bundle with one (item 5180024). The server had both already.

## How the client and the server talk

- `Player.HasAnySkillCard`: START MATCHING is grey until the player has a card in his backpack.
- `SkillCard.EquipSkillCard(item)` and `SkillCard.UnequipSkillCard()`; the property `SkillCard_skillCardItemID` is the card that he has equipped.
- An enemy has `mutatedShieldType`, `shield` and `maxshield`. The client shows him as protected while the shield is there.
- With the first owner of a shield somebody says which kind it is: the `dialog` of `MutatedShieldTagData`, put into `Dialog_dialogData`.
- The ability of the easy cards works around the player: the client only says that he has used it, not whom it reached.

The Light Card objective uses its own `lightcard` entry in `Task_taskUIControlNodes` with the strike counter style.
Matching kills advance it toward `TargetListenData.targetValue`. Unlocking the ability, including by timeout, or
leaving the activity removes only that entry. Simultaneous display with a strike objective needs client verification.

## What is ours

- Who has such a shield: mini bosses and bosses, and where there are none the leaders.
- Without a card equipped the player gets the best one that he has when the activity begins. A card is used up when he has won ("Consumable").
- Once the task is done he has the ability until the end. After a minute with the owner of a shield he gets it in any case: maybe nobody is left to defeat.
- The hit of one player counts for three, and an ability of the wrong kind takes a tenth, because no other player is there who could have the right one.
  With the harder kinds one card is enough.
- How far the ability reaches (8 metres), and that `msOverload01` makes the hits half as strong again. The table says 5, which would be death.

## Owner loot

On a shield owner's death, the server checks `mutatedShieldParams[0].dropID` independently of Light Card progress.
It assumes the same format as combat scene loot. A named `RewardDrop` pool yields one weighted selection.
Items with pickup handlers appear at the enemy's position. Ordinary items go directly to inventory. Both use `item_count`. A `RewardDetail` name goes through the regular reward system. Unknown IDs and unsupported shapes add nothing.
This is additional to ordinary enemy drops. The field location, format and frequency still need in-game verification.

## Not there yet

- `msCage01`, the leaderboard and the points, and a second shield (`perkPool`, `shieldPool`).
- What the client shows when one chooses a card has not been tried: only the calls are answered.
