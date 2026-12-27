# Upgrades: how a character gets stronger

`server/relics.py`, `server/artifacts.py`, `server/feats.py`, `server/talents.py`, `server/traits.py`, `server/weaponry.py`, `server/conditions.py`. Client 1.4.64158322: Relic Abilities, the Talent Tree, Ascend,
artifacts, weapons with their mods, the Power, and the conditions that the client waits for.

## The pages

The Characters screen has six pages: Overview, Relic Abilities, Artifacts, Talent Tree, Ascend (mythic characters) and Lore. All but the last are functions
that the server opens, `FunctionOpen_funStateDict`: 0 is open, 2 is hidden. Elsewhere a function that the server does not mention is open; on this screen it
is locked (`CharacterUIManager.InitFuncOpenState`).

| `FunOpenData` | |
|---|---|
| 1001 | Overview |
| 2011 | Relic Abilities |
| 1009 | Talent Tree |
| 2009 | Artifacts |
| 2042 | the Power |
| 2014 | the levels of weapons |

The live server opened them one by one, when the player had come so far in the Handbook and in his quests (`unlockCond`, `UnlockConditionData`). Here they
are open from the start, because most of those quests are not there yet.

## Where the levels are

`Role_roleData[role].reliquaryData.levelData` has a number for each place (`UConst.ReliquarySlotIDConf`); `ReliquaryData` says what a character has there:

| Place | Field of `ReliquaryData` | |
|---|---|---|
| 1 | `superAbility` | the Super, level 1 to 18 |
| 21, 22 | `activeSkill_1`, `_2` | the two abilities, level 1 to 18 |
| 23, 24 | `activeSkill_3`, `_4` | the melee attack and the finisher: always 1 |
| 25 | `awokeSkill` | not there yet |
| 31 | `passiveSkill` | always 1 |
| 41 to 45 | `passive2_1` to `_5` | the steps of Weapon Mastery: 0 or 1 |
| 51 to 53 | `speciality_1` to `_3` | the traits: 0 or 1 |
| 61 to 66 | `talent_1` to `_6` | the Talent Tree: 0 or 1 |
| 71 to 77 | `halo_0` to `_6` | what comes after it for four of the characters |

`Reliquary_nowReliquaryDataDict["skillActiveLevelData"]` has the same once more for the character that the player is now, by the numbers of the abilities. The
client asks it in a fight (`ReliquaryComponent.GetSkillLevel`, `IsPerkUnlocked`).

## Upgrading

| Call | Answer | What it takes |
|---|---|---|
| `Reliquary.TrySkillLevelUp(role, ability, level)`; 0: one more | `Role.RoleSkillUp(role, ability, level)` | `RoleData.skillLvUpCosts`; the level has to be allowed by the team level (`RoleTeamLevelData.skillLevel`), 17 and 18 from team level 80 on |
| `Reliquary.UnlockPassiveSkill2(role, step)`, from 0 | `Role.RolePassiveSkill2Unlock(role, step)` | `weaponMasteryUpCost1` to `5`; the first three a Power that the character has had once, the others team level 66 and 80 |
| `Reliquary.UnlockSpecialNode(role, number)`, from 0 | `Role.RoleSpecialityUnlock(role, number)` | `traitUnlockCost1` to `3`; team level 15, 46, 71 |
| `Reliquary.UnlockTalentNode(role, number)`, from 0 | `Role.RoleTalentUnlock(role, number)` | the character's Light Crystals (`TalentUnlockData`): 6 for all of a mythic character, 12 for a legendary one |
| `Reliquary.UnlockHaloNode(role, number)`, from 0 | `Role.RoleHaloUnlock(role, number)` | one Light Crystal; the first is free, and comes with the sixth talent |
| `RolePrime.UpgradePrime(role, common)` | `primeLevel` in `Role_roleData` | 40 to 70 pieces of the character's condensate (`RolePrimeLevelData`, `RoleFragmentData`); `common`: the universal one for the rest |

The names of the prices are in `RoleData`, what they are in `CostData`. The Talent Tree does not look for the crystals in the inventory but in
`Reliquary_specialityItemDict` (role: how many).

**Missing materials.** With *Auto-Compensate Materials* on, the client looks for a way to make what is missing (`ItemUtil.SmartCheckCostMachine`), shows it, and
then sends the same call: the server has to do it as well (`rewards.ways`): a chest that has the material to choose from (`PanelJumpLogic`), a recipe
(`ItemComposeData`: three Relic Shards and 300 Glimmer make one of the next kind), or something that is dismantled into it.

**Steps back.** `ReqSkillLevelReset`, `ResetPassiveSkill2`, `ResetSpecialNode` and `RequestResetAllSkill` give back all that was paid (the client shows it before;
the reward is called `RoleSkillLevelReset`). The answers are `RoleSkillReset`, `RolePassiveSkill2Reset`, `RoleSpecialReset` and `RoleAllSkillReset`. That ends
with chapter 7-2 of the Handbook, number 22 ([condition](#conditions) 85001).

**The Overview page** has two small buttons with calls of their own: `Role.SetStarRole(role, on)`, a star for the player's favorites, which come first in the
list (`Role_starRoleList`), and `Dress.SetHelmetShowFlag(role, on)`, with or without the helmet (`showHelmet` in `Role_roleData`).

## What the levels do

`SkillLiteParamData` has the numbers of the abilities for each level (`PVEVal`, `PVEVal_2` to `PVEVal_18`), and in `skillID` whose level counts. At level 18 an
ability does four times the damage of level 1. The client itself adds nothing to that (`SkillParamFormulaData`: all of them are `base`), so we do not know how
the live server came to its damage.

**The team level** makes a character stronger as well (`RoleTeamLevelData`): `baseHp`, `baseShield`, and Defense and Skill Strength on the Overview page
(`baseDefence`, `baseAbility`). Constants for those two are in the client (`ConstData`), but no formula. We use them like this (`combat.toughness`, `.skilled`),
and **the formulas are ours**:

- an ability does `1 + Skill Strength / ABILITY_EFFECT_RATIO (125)` times its damage;
- a hit costs the player `1 - Defense / (Defense + DEFENSE_LEVEL (15) * level of the enemy + DEFENSE_CONST (250))` of what it would.

Nothing changes at team level 1, where both are 0. At level 60 abilities do 3.17 times as much, and 0.76 of a hit gets through. It fits the enemies: at level 60
they have 8.5 times the health of level 1, a weapon of that gear level does 3.9 times the damage, and an ability with the level that is allowed then 7.8 times.

**What talents, traits, Weapon Mastery and Ascend do in a fight** (`server/talents.py`, `server/traits.py`). `SkillLiteParamData` has their numbers. The name
of a number does not always say whose it is: `102_t6_01` belongs to the *third* talent of Ikora, `204_t4_03` to the fifth of Jolder. `TEXT_TOKEN` in
`SkillInfo` says which numbers the text of a skill has, and that is what counts. What the texts say in English is from the Destinypedia, whose pages of the
characters quote them (`destinypedia.com/Wolf/Rising` and so on). Both agree with each other for all that is here. Some numbers are left over from older
versions and in no text (`204_t4_11`, a shorter recharge time for Jolder).

| Talents that always count | |
|---|---|
| one ability hurts more | the Super: Ikora the Hidden 5, Siorra 5, Umeko 4, Efrideet 3, Estela 5; another one: Ikora 3, Gwynn 3 and 5, Tan-2 4, Ikora the Hidden 4, Kabr 5, Jolder 5, Xuan Wei 5, Maru 5, Finnala 2, Kabr (211) 4, Ning Fei 3, Wolf 3, Umeko 3 |
| one ability is ready sooner | Tan-2 3, Attal 4, Kabr 4, Xuan Wei 3, Finnala 3, Kabr (211) 3 and 5, Siorra 3, Wolf 4: `rateData` of its slot, from which the client counts by itself |
| others | Wolf 5: what burns, burns 12 seconds instead of 8. Gwynn 4: more healing |

| Talents and traits that wait for something | |
|---|---|
| Ikora, trait 2 | Nova Bomb hurts more for each enemy that it reaches |
| Tan-2, talent 1 | more damage in Duskstar, hits hurt less in Dawnstar |
| Attal, trait 1 and talent 6 | Mint heals him during the Super; more damage after Mint Mend in the Super |
| Estela, talent 1; Siorra, talent 2; Jaren, trait 2 and talent 2 | hits give health: of enemies with Misfortune, of those with Corrupt (and when one of them dies), with abilities, after Emergency Evasion |
| Maru, trait 3 | who dies in his Super makes it longer |
| Finnala, trait 1; Ning Fei, trait 1; Efrideet, talent 1 | a kill gives an ability energy back (and Efrideet health) |
| Ning Fei, trait 2 and talent 2 | the Super hurts more with each hit in a row; more damage after the invisibility of Sidetrick |
| Wolf, trait 3 | more damage to elites that burn |
| Helhest, talent 3 | more for his Weapon Mastery |

**Weapon Mastery** works for the six whose text is "so much of the shot besides", and only waits for something that the server knows: Gwynn (4 seconds after
an ability, longer with step 4), Ning Fei (6 shots after an ability), Wolf (enemies that burn), Helhest (6 seconds after Salvo), Umeko (Shadow's Curse) and
Siorra (Corrupt).

**Ascend** gives more damage (`308_prime_1`, five levels), and for Tan-2, Jolder, Kabr (211), Helhest and Tariq hits also hurt less (`_prime_2`), while:

| | |
|---|---|
| for 6 seconds | Gwynn after a Void Spirit (a kill, or the Super), Tan-2 after Twilight Shift, Ikora the Hidden after an Overshield (with trait 2: after an ability) |
| while it is there | Estela's illusion, a barrier of Kabr (211), a drone of Helhest, the clone of Ning Fei |
| the enemy | burns (Wolf), has Corrupt (Siorra) |
| others | Jaren for 8 seconds after Emergency Evasion, Tariq for 15 after Cyclone Ablaze has hit, Jolder from a hit that she takes until her health comes back, Maru and Efrideet after an ability has hit until they are hurt |

Ours: that shares for everything are added up, and those for one ability and the part of Weapon Mastery multiply; that this part is not a hit of its own; that
what somebody has put up stands for its whole time and he is near it; 10 seconds for Resonance and Competitive Advantage, which the server does not know; and
how much energy an ability has by now when it gets some back (what the client has counted since its last use). A new recharge time comes with the next
weapon that he takes into his hands. Tested with simulated fights (`tools/test_feats.py`, `tools/test_traits.py`), not in the game yet.

**Not there yet:** Cassian, and Ascend for him (the server does not know his Sacred Flames); a second use of an ability ("max charges"), which nobody has seen
yet in what the server sends; Overshields; what depends on Rage, Resonance, Flare, Night Energy, Neutron Rebirth or the marks of Tariq; Jaren's third
talent, whose number is in no table that we know; the other steps of Weapon Mastery; the halo; and what the client shows of all this.

## Artifacts

A character wears one artifact in each of four places: `Role_roleData[role].artifactDict`, {place: id in `Backpack_artifactFragmentData`}. Nobody else can wear
the same one; the client asks before it takes one away from another character.

An artifact has points for some attributes (`randAttr`; `ArtifactAttrLaunchData`), a gear level, and a skill of its own (`ArtifactModuleLaunchData`). From
season 4 on the gear level never changes. What the points of all four come to is sent for the character that the player is now:

- **`Artifact_effectAttr`**, {attribute: points}. The client makes shares of them (`ArtifactComponent.ChangePropertyParam`). There are two kinds: so much for
  each point (`value_PVE`), or `formulaX * points / (0.55 * points + 90)`, with `1.15 * (team level - 80)` more below the line after level 80.
- **`Artifact_skillLevel`**, {skill: level}: for the skills of the artifacts, all with the level that the sum of the points reaches (`ArtifactS4LevelUpData`),
  and for the skill of each attribute (`ArtifactS4AttrLevelUpData`). Both tables have a page for each gear level; the highest one that he wears counts.
- **`Artifact_suitSkillLevel`**, the same for suits (`suitID`, `ArtifactS5SuitData`): level 1 with two artifacts of a suit and 5 with four.
- **`finalValue`**: `maxHP` and `maxShield` with everything, while `maxhp` and `maxshield` stay those of the team level. From team level 71 on the sum of the
  points also makes an artifact class (`ArtifactS4ClassLevelExpData`): so much more health, shield, defence and damage. Then health is
  `(maxhp + addHp) * (1 + share of attribute 104)`, and the shield the same with 105.

Other players in our recordings show all of this, and the server gets the same levels and health for them: for example 1877.876 health at team level 109.

| Call | Answer |
|---|---|
| `Artifact.PutOnArtifactFragment(role, place, id, inherit, force)` | `Artifact.PutOnRefresh(role, place, id, the one before)` |
| `Artifact.PutOffArtifactFragment(role, place)` | `Artifact.PutOffRefresh(role, place, id)` |
| `Artifact.PutOnArtifactFragmentQuick(role, {place: id}, inherit)` | `Artifact.PutOnAllRefresh(role, {place: id})` |
| `Artifact.PutOffArtifactFragmentQuick(role)` | `Artifact.PutOffAllRefresh(role)` |
| `Artifact.RefineArtifact(id, {item or id: how many})` | `Artifact.StrengthenArtifactRes(id)` |
| `Artifact.RevertRefine(id)` | `Artifact.RevertRefineCB(id)` |
| `Artifact.RandAttrID(id, another id)` | `Artifact_attrRandResult[id]` = [an attribute of it, a new one] |
| `Artifact.RandAttrIDConfirm(id, take)` | that entry goes |
| `Artifact.TransferAttr(id, another id, refined)` | `Artifact.TransferArtifactRes(id)` |
| `Backpack.SetArtifactTag(id, tag)`: 0 nothing, 1 locked, 2 to throw away | `Backpack_artifactTag[id]` |

**Ascend** (`refine` in the code, `enLevel` in the data; the stars) takes Artifactual Dust and other artifacts of the same place, and half a Glimmer for each
point (`EquipUtils.GetArtifactEnhanceResult`): from gear level 60 on, up to three stars there, four at 70 and five at 80, each worth 20 % more points
(`ArtifactStarLevelUpData`). What is too much for the last star comes back as `ArtifactEquipLevelOver`. When a star is taken back, or the artifact is dismantled,
all of it comes back in dust, and above gear level 60 only 70 %.

**Attribute Transfer and Point Transfer** use up another artifact with the same name and quality, and what `CostData` says (`artifact_transfer_3` to `_6`). The
first one puts "one not-repeated attribute at random" in the place of another one, and the player decides whether he takes it. The second one gives the
attributes the points that the other artifact has, in the order of their numbers.

**In a fight** the server uses the shares that need no more than a number: how fast health comes back, healing, the damage of Primary and Power weapons, of
abilities, Supers and elements, and how much less a hit hurts, from near and from afar. That they are added up is ours.

**What the skills do in a fight** (`server/feats.py`). `SkillInfo` has an entry for each of the 100 skills of artifacts and the 19 of attributes, and
`SkillLiteParamData` its numbers (`Artifact_Att_<skill>_<name>`), with a note what each is and a value for every level (`PVEVal`, `PVEVal_2` and so on). We have no
English texts of them. So the server only does what the name and the notes say without doubt:

| Skill | |
|---|---|
| 1559, 1562, 1567 | more damage in the air, while standing (and hits hurt less), while moving |
| 1564, 1565 | more weapon damage in the air; more ability damage while moving |
| 1615, 1617, 1677 | hits hurt less while standing, in the air, while moving |
| 1618 | more damage for each tenth of his health that is gone |
| 1664 | body shots hurt more, precise ones less |
| 1671 | more weapon damage from 20 m on, and again from 30 m on |
| 1672 | more weapon damage for 10 seconds after a signature ability |
| 1682 | hits hurt less for 3 seconds after a reload that has brought bullets |
| 1943 | more damage of explosions of weapons; that he also moves faster is not there |
| 1556, 1597, 1593 | less health for more shield; the other way round; less health, but hits hurt less |
| 1573 | a kill with an ability heals, one of an elite more |
| 1390, 1537 | below 50 % health he is healed at once, below 30 % for 6 seconds; again after 30 and 40 seconds |

Ours: that they are added up and multiply the rest; that at least a fifth of a hit gets through; half a second without a step is standing; the healing of 1537
comes once a second; a skill that an artifact and a suit have counts once, with the higher level; and that they do nothing in Bulwark Ops, like the perks
(his health and shield change when it begins and when he has left it).
Tested with simulated fights and the tables of client 1.0.55905540 (Season 7), not in the game yet.

**Not there yet:** the other skills: those with Light shields, stacks of buffs, summoned things, dashes, melee or rapid fire, those for allies, and those where the
notes do not say what sets them off. What the client shows while one is active. Refactor (from gear level 80 on), locking by itself (`SetAutoLock`), the wish list (`SetArtifactWish`), and the items that choose an attribute.

## Weapons

The Weapons page of a character has three pages behind it. All of them wait for the property that changes, in `Backpack_weaponData[id]`; there are no answers.

| Call | Changes | What it takes |
|---|---|---|
| `WeaponEnhance.EnhanceWeapon(id, [], star)` | `enhanceLevel` | `WeaponStarAcquisitionData[quality][star].cost`: a price for each kind of weapon (`GunTypeData.weaponRole`); a gear level (`WeaponStarData`): 15, 41, 61, 71, 80 |
| `WeaponEnhance.PeelOffWeaponEnhance(id)` | `enhanceLevel` 0 | gives the price of all stars back (`EhancePeelOff`), of a mythic or an exotic weapon only 90 % of the Glimmer |
| `WeaponEnhance.InfusionWeapon(id, {id or item: how many})` | `level`, `exp` | see below |
| `WeaponModule.SetWeaponModule(id, slot, id of a mod or "")` | `moduleDict`, and `usingWeapon` of the mod | nothing |
| `WeaponModule.RefiningResult(kind of mod, level, ids)` | `refining` of all mods of that kind | `WeaponModuleRefiningCostData[quality][level]` |
| `Backpack.FocusItem(id, on)` | `isFocus` | nothing: a locked weapon is neither dismantled nor used up |
| `Backpack.SetWeaponModuleTag(id of a mod, tag)` | `Backpack_weaponModuleTag[id]` | nothing: 1 locks the mod in the same way |

**Stars.** Each one makes the weapon hurt more (`weaponDamageIncRate`: 70 % with all five, an exotic weapon 100 %): the client shows the damage of the bullet times
`WeaponLevelAttr.incValue` times one and that share, and the server counts the same (`combat.better`). Client 1.4 has no visible button to take them back.

**Gear level.** Other weapons of the same rarity bring points, if their gear level is higher than the one that this weapon has by then, and for mythic and
exotic weapons also cores (`weaponExp`); every point costs 0.8 Glimmer. `WeaponLevelData` says how many a level takes, what a weapon of that level is worth, and
which team level it needs (`EquipUtils.GetWeaponInfusionResult`). From 80 on all five stars are needed and there is one level for each season; in the highest
one of the season the stars begin anew with one (`WeaponElevationUtils._GetTargetEnhanceLvAfterElevation`).

**Mods** are for a scope, a magazine or ammunition (slots 1 to 3) of certain kinds of weapons (`WeaponModuleData`). One mod can be in several weapons, but a
weapon can only have one that is an adept mod. All mods of one kind are refined together: `WeaponModule_refiningLevel`, {kind: level}; the page waits for this
property. From level 11 on some of the mods themselves are part of the price (`sameModuleNum`). In a fight the server uses their shares for the damage of all
hits, body shots, precise hits and explosions, against weak and strong enemies, and by the distance. That they are added up is ours.

A weapon that comes to the player also has the perks of its kind now, `fixPerk` and `masterWorkPerk` (`WeaponData.fixPerkPropID`, `featurePerk`), as in the
recordings: the second one is shown first under *Traits & Perks*, and counts for the Power.

**Ours:** the points that are too many for the highest gear level come back in cores (`WeaponEquipLevelOver`), where there are some for that rarity.

**What perks do in a fight** (`server/perks.py`). `PerkItemData` has a text (`perkDesc`; `perkBaseDesc` in Chinese for those whose English text we did not
find) and its numbers (`descParam`, `num_0` and so on) for each perk. "101et1" is the enhanced form of "101": a weapon has it when `perkLevel` says so for that
place of `perkList`. The server reads the numbers from there, and does itself what the text says for about 110 perks: those that change the damage, the magazine
or the reserve. It knows of every shot, hit, kill, reload and change of weapon, and when the player is hurt.

Ours: everything that makes a hit stronger is added up. How long "temporarily" is (5 seconds), what "rapid" is (1.5 seconds), when a fight is over (6 seconds
after the last hit), and the other numbers that no text says: they are together at the top of the file. A shot that has hit nobody by the next one has missed.

22 of these have only a Chinese text, so the code has their numbers and no names: 173, 195, 286, 287, 291, 295, 309, 311, 329, 331, 368, 373, 389, 393, 613, 628,
629, ot108, and e158, e181, e211 and e212 of exotic weapons. What they need besides: heavy blows with a sword, whether these were charged (`Abilities.swing`),
and when a shield breaks (`Shields.catch`). Ours: that 173 waits ten seconds after it has ended ("interval: 10 seconds"); that who has not moved for half a second
stands still (613); that each enemy hit by a light blow counts for 286 and 629; and that "150 % precise damage" is half as much more (311). A miss with the last bullet of a magazine gives none back (295):
only the next shot tells that it was one. Of 173 to ot108 the
server only does the damage and the bullets: not the faster blows (331, e212), the energy of the sword (629) or the larger explosion and faster shots (373).
Tested with simulated fights (`tools/test_perks.py`), not in the game yet.

**Not there yet:** perks for handling, stability and reload speed, those that need allies, and most of those of exotic weapons. What the client shows while a perk is
active. What mods do besides ("reload faster after a kill"), and what comes at team level 80 (Perk Echo).
Forging and inheriting are switched off in this client.

### Exotic Resonance

`server/resonance.py`, the last tab behind "Modify". Three slots, which all weapons of a kind share: Harmonic (1), Mastery (2, from gear level 90 on) and
the third one, "PACT" in the client. Each has a tier from 1 to 3, an attribute that belongs to the weapon (in the third slot its talent, if it has one)
and one to four that are rolled. The numbers are in `WeaponExoticResonanceData`, `WeaponExoticStarLevelData`, `WeaponExoticFixStarValue`,
`WeaponExoticAffixPoolData` and `WeaponExoticOtherConfig`.

| call (`WeaponExoticResonance.`) | |
|---|---|
| `UnlockExoticSlot(weapon, slot)`, `UpgradeExoticStar(weapon, slot)` | the first tier, the next one. What has been rolled stays; only the next rolls can be better |
| `WashExoticAffix(weapon, slot, locked)` | new attributes for those that are not locked (an Anchor Rune for the first, then 3, then 6). One more comes with a chance of 20 %, at the latest with the tenth roll |
| `ApplyExoticWash(weapon, slot)` | the player takes them |

`WeaponExoticResonance_exoticResonance` is `{weapon: {slot: {isUnlocked, starLevel, fixedAffix, randomAffixList}}}`, and `_exoticWashTmp` has what he has not
taken yet. The pages only look again when a slot, its `starLevel` or that list changes on its own.

Ours: which attributes a kind of weapon can have (swords have some of their own, blast radius and the like only launchers). The server counts those that
change the damage of a hit; the rest is up to the client. No recording has this page. The talents of the third slot count for the Power, but do nothing in
a fight yet.

### Exotic Refinement

`server/catalysts.py`, the tab with the catalyst. `WeaponCatalyst.WeaponCatalystUnlock(weapon, group, weapons to give away)` unlocks the next node of a group
(`WeaponCatalystNodeData`: price, condition, weapons of the same kind, Power). The first one takes the catalyst of the weapon (`WeaponCatalystData`).
`WeaponCatalyst_weaponCatalyst` is `{weapon: {group: its last node}}`, and the page waits for `OnCatalystNodeUnlock(weapon, group)`.

**What catalysts do in a fight.** Seven nodes only make some hits stronger (`STRONGER`). 23 more are in `server/perks.py`, which takes the nodes that he has
unlocked for perks of the weapon (`Catalysts.perks`). The record of an exotic weapon names the perk of its catalyst (`WeaponData.featurePerk`) even while that is
locked, so it does not count from there.

| | |
|---|---|
| more damage | 01s02, 03s02 and 03s02_02, 04s02, 04s03_01, 05s03_02, 06s02_01, 08s04_01, 10s01_01, 12s02_02, 14s01_01, 15s01, 15s02_01 and _02, 16s05_01 and _02 |
| bullets | 05s03, 06s02, 08s05_01, 09s02, 10s04 |
| the explosion of a shield, health | 10s01_02; 11s02 |

(All begin with `ctaw`.) Ours: that three enemies near him surround him (04s02); that 16s05 is at its most after ten hits, and 11s02 for two kills in three seconds;
that 05s03 fills the whole magazine; and that the time without a shot counts from half a second on (03s02). Not there: the three bullets that 03s02 gives each
second, the shorter charge time of 04s02 and 11s02. Tested with simulated fights, not in the game yet.

**Ascend** has a number for each of its five levels (`SkillLiteParamData`, `308_prime_1`: more damage, `211_prime_2`: less damage taken). When they count is only in
texts that we have not read, and those of three characters (103, 305, 308) are larger than the others, so the server does not use them yet.

**Not there yet:** what the other catalysts do in a fight. How one gets a catalyst (the wish list, the kills that
its task counts) is missing, too: they come from Synthesis and from rewards that have them.

## Synthesis

`server/synthesis.py`, the second tab of the inventory: engrams, catalysts, Enchantment Stones, gems and a few exotic weapons out of materials. A recording
(Season 7) has one: `ItemCompose.ComposeItemNew(recipe, item, how many, {material: how many}, False)`, then the counts, `BagItemChanged` and `OnReceiveItems` with
`ComposeItem`.

| Table | What it says |
|---|---|
| `ItemComposeData` | the materials (`cost1` to `cost4`, `costNum1` to `costNum4`, `costCurrency`), the gear level (`equipLv`), the condition (`unlockCond`), and how often: `limitNum` in a week, a month or ever (`countType`) |
| `ComposeMaterialData` | for some, the price of the nth one; it starts again after `resetType` |

The client counts for itself with `Item_lifeComposeRecord` (always), `Item_weekComposeRecord` and `Item_monthComposeRecord` (the limits), and
`Item_weekComposeRTRecord` and so on (the prices).

## Engrams

Those for weapons and artifacts have a bag of their own, with the gear level in the name: `Backpack_bagCrystal.grids["5030602_110"] = 1`, and a reward says it
once more (`OnReceiveItems`: `1002: {5030602: {110: 1}}`). `Item.UseItem(engram, how many, {"equipLvInfo": {engram: {level: how many}}, "index": {key in RewardDrop: how
many}})` opens them; `index` only where the player chooses:

* `equipLvCrystalRandom`: one of the list (`clsParam.dropId`, `RewardDrop`) by its weight. "Has a higher chance of granting an unacquired weapon": we double the
  weight then, which is our guess.
* `equipLvCrystalChoose`: the one he likes.
* `equipLvCrystalDecode`: at Bazinet's in Haven ("Decrypt Engrams"), one that he has had before. The page shows it by `Equip.acquiredEquipItems` and its button by
  `Item.itemHasReceived`, two sets of bits that we send one by one after the login.

What he has looked at loses its orange dot: `Backpack.itemRedDotState`, a set of bits, and for engrams the list `Backpack_equipLvRedDotItemList` (2061110 is level 110 of
`bitSetIndex` 2061).

## Conditions

"Reach Team Lv. 21": the client does not look itself whether the player may do something. It asks a set of bits (`ConditionListenComponent.IsConditionUnlocked`),
by the numbers in `UnlockConditionData`: for the weapons 32006 (stars), 30304 (gear level), 30301 (mods) and one for each level of a mod; for the goods of some
shops; and for many pages. The live server sends the bits at the login, in a form that we cannot read (`ConditionListen__BITSET_unlockCondData`), and then one by
one, as we do from the start: `ConditionListen.BitsetAutoSyncFunc("unlockCondData", number, True)`. `EventConditionUnlock` then opens the page.

`server/conditions.py` looks at them after the login and whenever something changes that the Handbook waits for as well. It knows the team level, the chapter
of the Handbook, targets (`TargetListenData`), quests, missions, characters and their Power; `orLogic` says whether one of several is enough. What needs a
season, the clan or the battle pass is never met.

## Power

The yellow number over a character (`CharacterUtil.GetRoleScore`): the team level (`RoleTeamLevelData.score`), his two weapons, his abilities
(`RelicScoreData`), 4000 or 3500 for the Talent Tree of a mythic or a legendary character, and his artifacts (`ScoreUtils.CalArtifactScoreNew`). A weapon
counts what `WeaponLevelAttr` says for its level and quality, its stars (`enhanceScore`), its perks by their rarity, and its mods (`power` and `eachPower`,
times their level). With this the server gets the Power that a recording of a new player shows (6930). `Role_roleData[role].maxScore` is the highest one that the
character has had.
