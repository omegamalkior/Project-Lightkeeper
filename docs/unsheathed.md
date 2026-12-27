# "Unsheathed" (mission M2)

The second mission of the story: dungeon 601901, map 6019. Wolf and Zev go through the sewers and a water plant to the Giant
Hammer, and beat Sabikis there. `server/unsheathed.py` is its story, `server/prologue.py` runs it (`MISSIONS`), as it does
the first mission. Here the player has the weapons and the abilities he has in the open world.

## Sources

| What | From |
|---|---|
| Start, exit, difficulty (`combatSceneId` "M2") | `DungeonData["601901"]` |
| Where to go, checkpoints, where the enemies are, where Sabikis goes | the client's level script `Sword` (`tools/livetable.py`) |
| Which enemies, and how many in all | `DungeonMonstersData`: 71 Dregs, 30 Wretches, 16 Shanks, 8 Vandals and an elite one, 9 Captains, a Servitor, Sabikis |
| Objectives and their order, the scenes between them | a recording of the live game |
| How many enemies in each group, how long the defence lasts (65 s), when its waves come | **ours**; the sums are those of `DungeonMonstersData` |

## Course

1. `iec_m2_intro_new`; down to the entrance of the sewers, which is blocked; around, over the cliff and through a pipe.
2. Three rooms. In the last one **the Servitor makes the others immune** until it is dead (`guard`).
3. The Sentinel's Piece: `iec_m2_mid01`.
4. The plant: three fights in the hall, then two Captains with their men; a vent and a cave to the hammer.
5. `cj_m2_wanjiachajian_001`; the defence of Zev; `iec_m2_mid02_new`.
6. Sabikis. His health bar has three parts, and the script three places for him: with every part he goes to the next one,
   where others wait. `iec_m2_outro_new`, "Mission Complete", back to Haven.

## The lesson in `iec_m2_mid01`

This scene has the lesson of Wolf's Strike in it: the client stops at a panel, then waits for the player to use the ability,
all by itself. At its end it reports `Movie.PlayMontageOver` and stops the time (`State.Handle(236, {speed: 0.01})`).
Without an answer everything stands still, actors of the scene included, while the objectives go on. After
`Movie.FreezeTime(False)` the scene ends, and stops the time, **once more**; the second answer sets the player free.

It shows six Wretches of the level script `Sword` (`MontageData`), and waits up to 10 s for each that is not there. They are the enemies of
the fight after it, created one step earlier: see "Films" in [prologue.md](prologue.md).

## Weapons of the enemies

Captains, the Servitor and Sabikis shoot only with `SunshineData/MonsterSkillData/MS_Captain_Rifle_10`,
`MS_Servitor_Default_13` and `MS_Captain_M2_04` in `runtime/tables`. The client loads them when it meets the first one, so
play up to Sabikis once, then make a dump (`tools/pydump.py`) and
`tools/tables.py DUMP "SunshineData/MonsterSkillData/*" --out runtime/tables`.

Blows need `MS_Wretch_Spear_05` to `_09`, `MS_Dreg_Pistol_01`, `MS_Vandal_01` and `MS_Captain_02` from the same place. The
client loads them when an enemy strikes, or all at once with `DRGATE_LEVELS=1` ("Fights" in `port.md`). Without them a blow is
only shown and does not hurt.

## Not there

- The Skiffs that bring the enemies of the defence, and doors: enemies appear at their places, gates stand as the map has them.
- The Solar shields of the Captains (and the lesson about them), and the short scenes of the Ghost and of Fallen at work.
- "Stay close to Zev": the time goes on wherever the player is, and Zev cannot be hurt.
- The choice to leave at the end; the player goes after 5 seconds. Who leaves in the middle starts again.
