# Relic Enchantment

`server/enchant.py`. The second button beside the season in the Ghost menu, from Team Level 100 on. Each of the three elements has twelve shards: four
for the Super and four for each of the two signature abilities. All characters of an element share them. An Enchantment Stone puts another shard in the
place of one of them, and the player says whether he keeps it.

## Where what comes from

| | |
|---|---|
| `ReliquaryEnchantModuleData[season group][shard]` | the shards: element, quality, what they do (`skillID`, `value`, `params`), their Power (`baseScore`) and the columns with weights |
| `ItemData` (type 2000) | the stones. `clsParam.group`: the season; `clsParam.isExtra`: which column of weights (2 to 4: more often Arc, Solar, Void; 5 to 7: always) |
| `ConstData` `RELIQUARY_ENCHANT_...` | four places, the shards at the beginning, and what four of the same quality bring: 1, 5, 10 or 20 % |
| `CostData.ReliquaryEnchantment_cost` | 60000 Glimmer for each stone |

The recordings that we have do not show this page in use. They do show the Power that it gives a new player, 1500. The shards at the beginning come to the
same number: twelve times 100, and three times 100 for four of the same quality.

## Calls and properties

`ReliquaryEnchantment.StartEnchantRefine(stone, element)`: the stone and the Glimmer are gone. The server says which place has been chosen
(`pendingEnchantRefines`) and calls `OnStartEnchantRefineRes(element)`, so that the light runs over the places and the page of the result opens.
`ConfirmEnchantRefine(element, keep)` and `OnConfirmEnchantRefineRes(element, keep)`: the player has decided. "Not now" leaves it open, also over a login.

- `ReliquaryEnchantment_enchantData`: `{element: {slot: [{quality, modules}, ...]}}`, with the slots 1 (Super), 21 and 22
- `ReliquaryEnchantment_pendingEnchantRefines`: `{element: {slotID, slotIndex, newQuality, newModules}}`
- `ReliquaryEnchantment_enchantEssenceBag`: the stones, `{uid: {uid, itemID, modules, getTime}}`, and `Backpack_bagEnchant`

## What the shards do

| `skillID` | |
|---|---|
| 2811 | more damage of the ability that has the shard |
| 3136, 3140, 3144 | after its use, all abilities, the signature abilities or the Super do more damage for eight seconds. It adds up two or three times |
| 3152, 3153, 3154 | after its use, a chance of 20 % that the next ability, signature ability or Super does more damage |

A shard of another element than that of the character does nothing. That is what the text behind the "?" says.

## What is ours, and not there yet

- A stone has one shard. The page could show more of them, and no table says how many there are. One in each place fits the recorded Power.
- Each of the twelve places is as likely as the others.
- All of these numbers are added up, and multiplied with the bonuses of the artifacts and of Emanare.
- The client shows no sign for the effects that last eight seconds.
