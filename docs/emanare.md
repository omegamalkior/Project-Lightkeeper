# Emanare

`server/emanare.py`. The round board of a season, behind the button in the Ghost menu. From the core in the middle the player unlocks one node after
the other. All that it brings counts for all his characters. In the client it is "PeakBoard".

## Where what comes from

| | |
|---|---|
| `PeakBoardData[season][node]` | the nodes: their kind (`nodeType`), what hangs together (`linkNode`), the price (`consumeID`, `CostData`) and the core level that they need |
| `PeakBoardCoreNodeData`, `PeakBoardAttrNodeData` | the levels of the core and of an attribute. The row of a level has the price of the next one |
| `PeakBoardRoleNodeData`, `PeakBoardAssistRoleNodeData` | what a character brings, by its Power (`score`) |
| `PeakBoardGemNodeData`, `PeakBoardGemEffectData` | the gems, in three sets, and the attributes that they can have |
| `PeakBoardEffectData` | attribute and number |

What all of it comes to is in the client's own code (`Universal/UPropDefine/PeakBoardProperty`): `GetPeakBoardAttr`,
`GetRoleNodeAdd`, `GetAttrEffect` and `GetPeakBoardPower`. The server does the same.

## The nodes

| `nodeType` | |
|---|---|
| 1 | the core. The first level is free, the others need a stage of the season |
| 2, 3 | a character stands here (`PeakBoard.ReqNodeReplaceRole`, `ReqNodeExchangeRole`). The attribute nodes near it count for 10, 20 or 30 % more, by its Power (`includeNode`, `effectNodes`); for the characters of the season (`SeasonUpRoleData`) one step further |
| 4 | an ability that a character can take with him (`ReqAddRoleSkill`) |
| 5 | a place for a gem of one set (`ReqNodeInlayGem`) |
| 6 | an attribute with several levels |

A node can be unlocked when one of its neighbors is, the core has the level, and he can pay. `ReqNodeLevelUp` does both, unlocking and the next level. The
client gets `PeakBoard_nodeMap`: `{node: {id, level, roleID, gemUid}}`, and `PeakBoard_roleSkill`: `{character: node}`. A recording has the core alone:
`{1: {level: 1, id: 1}}`.

Gems are records of their own in the backpack, `Backpack_gemData`: `{id, effectId1, effectValue1, effectId2, effectValue2}`.

## What it does in a fight

Health, shield, Defense and Skill Strength are added to those of the team level (`combat.grow`). The bonuses for weapons, abilities and Supers are a
factor of their own.

A character can take one of the three abilities with him. The gems of its set make it better, wherever they are on the board. The numbers are in
`SkillLiteParamData` (`pb_2848_01` and so on); the texts name them wrongly for the third one.

| | | with gems |
|---|---|---|
| Battlefield Sprint | after the Light ability of a Light Ability Card, 5 % more weapon damage for ten seconds | 15 % more with one kind of weapon |
| the second one | the same with 3 % for abilities, up to two times | 5 % for an element, 7.5 % for signature abilities, 10 % for Supers |
| the third one | whoever stands still for three seconds gets 100 health every three seconds | 400 health; 10 % less from near, from far or from bosses; 10 % of his health for a kill; 30 % more healing |

Light Ability Cards are only for Mutated Shield (`docs/mutated.md`), so the first two do nothing elsewhere.

## What is ours, and not there yet

- That the bonuses of the board are multiplied with those of the artifacts. The client only has their names (`incDamageWeapon2` beside `incDamageWeapon`).
- Which step the attribute of a new gem has: by the weights of the table, whatever the rarity of the gem.
- That the gem for movement speed makes the character faster: that is the client's part. It shows no sign for the abilities either.
- That half a metre does not count as moving, for the third ability.
- The refund at the end of a season (`ReqClaimSeasonRefund`), and putting gems together.
