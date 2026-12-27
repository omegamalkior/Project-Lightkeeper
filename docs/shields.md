# Shields of the enemies

In many activities the elites have a shield of an element. This page is about how it works; the code is `server/shields.py`.

## Where it comes from

- The recording of The Pit (Heroic) has all of the first table below, with numbers.
- `ActivityRuleData.challengeInfoNew` says which elements an activity has, for example `voidSolar`. For Operation Cordon it is `challengePerk` in
  `RealmStrikePeriodData`, for these weeks and each difficulty. `GameChallengeInfoData` says what such a name stands for (`monsterAffixId`).
- `CombatUtils.CalcDamageRateForHPShield`, which the live server shared with the client, and `DamageHPShieldData` say what a hit costs.

## Elemental shields

| What | How |
| --- | --- |
| who | elites and leaders (`rank` Elite and Head), if their prefab has `shieldModifierAvaliable` and `shieldEffects`. A Captain with the Molten Welder has none, nor has a Servitor |
| which element | `shieldTag` `Principal`: the first one of the activity (Void of `voidSolar`), `Vice`: the second one (Solar) |
| properties | `shieldType` (1 Arc, 2 Solar, 3 Void, -1 none), `shield`, `maxshield`, `finalValue.maxShield` |
| how much | 0.4 of the health of an elite, 0.18 of that of a leader |
| a hit of the same element | takes 2.5 times its damage from the shield (weapon), or 3 times (skill) |
| a hit of another one | half of its damage (weapon, with an element or without), or twice (skill with an element) |
| the rest of the hit | goes to the health |
| the shield breaks | `Behavior.RpcNotifyShieldExplode(same element, 1.0, who)`. With the same element it bursts and takes 67 % of the whole shield from the health (`MONSTER_ELMENTAL_SHIELD_BREAK_DAMAGE_PERCENT`) |
| it comes back | 6 seconds after the last hit it grows, in 3 seconds from nothing to full. A broken one is back at once and full, 9 seconds after the last hit |
| the numbers on the screen | `Behavior.ShowDamageHintList` with 87 (element of the hit), 89 (element of the shield), 90 (it has hit a shield) and, for the burst alone, 91 |

The recording fits the tables to the last digit for weapons: a shot that costs 16,280 health takes 8,140 from a shield of another element, and with the
same element it breaks one of 24,589 and takes 6,444 health. The rates of skills are only from the table.

Some activities have more of it, and `GameplayModifierData` has the numbers: with `eleResist` (the higher stages of Operation Cordon) a hit of another
element takes a quarter less from a shield. With `…Surge` characters of an element do 25 % more damage, or weapons of a kind 50 % more.

## Shinkas

22 prefabs with `_Shinka_` in their name have a shield of another kind (`shinkaShieldType`). No recording has one. What the game's own texts say about them:
nothing hurts them until the shield is broken, abilities do not touch it, one kind of weapon breaks it faster, then they are stunned, and
after a while the shield is back. The numbers are in `MonsterDifficultyConfigData` (row `DifficultyTemplate` of the prefab), the spots in
`MonsterWeakSpotData`, and the kind of a weapon is `GunTypeData.weaponRole`. The client draws the shields, the drones and the bar by itself.

| Kind | Weapon | Shield | Here |
| --- | --- | --- | --- |
| 1 Rapid-Fire | `weaponRole` 1 | `ROFShield` 80 | counts hits, no matter of which weapon: a rapid one just has more of them. It grows again after 2.5 seconds without a hit |
| 2 Spread | 2 | `AOEShield` 0.04 of the health, for each of the seven drones (`AOE01` to `AOE07`) | the drones have to go one by one. A spread weapon does three times the damage, and a shot at the body reaches three of them |
| 3 Piercing | 3 | `PENShield` 1.5 | only the spot above the head counts: two hits of a piercing weapon, six of another one |
| 4 Impact | 5 | `IMPShield` 0.5 of the health | an impact weapon does three times the damage. From farther than 8 metres it is a quarter |

Within 4 metres of an Impact Shinka its shield costs the player a twentieth of his health every second.
In some activities the level script has Shinkas of one kind and the table wants others (`dynShinkaType1` and `2`): then another Shinka of the
same race comes in its place.

A broken one does nothing for 5 seconds and stands there dazed (state 269, and 270 when it is over). Its shield is back 10 seconds after it broke
(`SHINKA_SHIELD_CD_TM`).

## What is ours

- Everything in the last column of the table of the Shinkas, how long they are dazed and what that looks like. What the numbers 80 and 1.5 count is a guess, too.
- Which groups have the first element and which the second one: the level scripts do not say so. Enemies that come at the same time have the same one,
  as in the recording, and the rest is chance.
- Rams of the Sparrow do not touch the shield.

## Not there yet

- Shields of bosses, if they had any.
- Of the Shinkas: the missiles that a Piercing one shoots back at who hits its spot, its shield as something that stops
  shots from the front, the lessons in the Training Ground, and Shinkas where the level script does not place any.
