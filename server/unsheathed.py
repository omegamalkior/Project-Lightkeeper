"""Mission M2, "Unsheathed" (dungeon 601901, docs/unsheathed.md): the story that prologue.Prologue runs, see there for what a
step can have. The places and the order are those of the client's level script `Sword`, the objectives those of a recording.
How many enemies are in each group is ours: the script does not say it, and the sum is that of DungeonMonstersData."""
from missions import some

DREG, SHANK, VANDAL, ELITE, WRETCH, CAPTAIN, SERVITOR, SABIKIS = (
    "Common_Fallen_Dreg_Pistol_Normal", "Common_Fallen_Shank_Pistol_Normal", "Common_Fallen_Vandal_Rifle_Normal",
    "Common_Fallen_Vandal_Rifle_Elite", "Common_Fallen_Wretch_Spear_Normal", "M2_Fallen_Captain_Rifle_Elite_Hp1.5",
    "M2_Fallen_Servitor_Default_Elite_AlwaysShield", "M2_Fallen_Captain_Launcher_SecondCombat")

ENTRANCE, DETOUR = "Find the entrance to the Old City's sewage facility.", "Find another way into the sewage facility."
SEWAGE, PLANT = "Defeat the Fallen combatants in the sewage facility.", "Defeat the Fallen combatants."
HAMMER = "Resonate with the Giant Hammer to unleash your Light."

# The Wretches that the film in the middle shows: their keys in the level script, and where it leaves them (MontageData)
FILM_WRETCHES = {"7D9oBbwiEBmhPZdQAYMefY": (-116.3, 24.9, -222.3), "A3zaTW6PAnSeSLiLqHaWPa": (-110.8, 25.0, -224.7),
                 "ijpLwS7ub93nHdpztXzTjT": (-105.4, 26.1, -225.2), "y6UqZmiN8cz6i7XLjTY9cm": (-101.1, 26.4, -228.2),
                 "BH4jQcDVZ54mu4WzMxogTJ": (-95.7, 27.5, -228.6), "N7gNxUTHm3uVKSjQZmyLNS": (-89.3, 28.9, -230.8)}

STORY = [
    {"movie": "iec_m2_intro_new", "back": ((-269.6, 77.9, 150.9), -2.967), "floor": 30},
    # 1: the way down to the sewers
    {"quest": "To the Giant Hammer", "go": ENTRANCE, "at": (-274.2, 67.0, 114.6), "range": 7},
    {"go": ENTRANCE, "at": (-240.7, 60.8, 78.2), "range": 5, "back": ((-255.0, 59.4, 90.9), 2.496)},
    {"go": ENTRANCE, "at": (-204.7, 50.3, 67.5), "range": 6, "back": ((-209.8, 49.1, 84.6), 2.286)},
    {"quest": "Detour", "go": DETOUR, "at": (-219.2, 48.0, 40.3), "range": 6},
    {"go": DETOUR, "at": (-224.3, 46.5, 7.2), "range": 6, "back": ((-216.4, 46.5, 42.5), -1.78)},
    {"go": DETOUR, "at": (-216.8, 36.0, -34.6), "range": 6, "back": ((-224.0, 45.8, 13.4), 3.037), "floor": 20},
    {"go": DETOUR, "at": (-179.7, 42.7, 2.8), "range": 5, "back": ((-223.7, 34.9, -28.5), 2.269)},
    # 2: the sewers
    {"quest": "Into the Sewage Facility", "fight": SEWAGE, "back": ((-168.4, 41.1, 11.2), 1.361), "enemies": [
        *some(2, SHANK, (-155.6, 43.3, 20.0), -25), *some(4, DREG, (-140.5, 42.2, 4.8), -25)]},
    {"go": SEWAGE, "at": (-118.4, 45.0, 3.6), "range": 5},
    {"go": SEWAGE, "at": (-98.0, 41.3, -10.7), "range": 5, "back": ((-104.3, 41.3, -2.3), 2.077)},
    {"fight": SEWAGE, "enemies": [
        (WRETCH, (-84.6, 41.1, -16.8), 27), *some(2, WRETCH, (-86.7, 41.1, -18.0), -18), *some(2, VANDAL, (-95.1, 40.2, -28.2), -10)]},
    {"go": SEWAGE, "at": (-98.1, 41.0, -36.7), "range": 5},
    {"go": SEWAGE, "at": (-109.8, 32.7, -62.6), "range": 5, "back": ((-111.2, 31.4, -56.8), 2.967)},
    {"fight": SEWAGE, "guard": True, "enemies": [
        (SERVITOR, (-109.6, 32.2, -90.9), 27), *some(2, DREG, (-113.4, 30.8, -86.0), 27), *some(2, DREG, (-111.3, 30.8, -82.6), 27),
        *some(2, DREG, (-108.4, 30.8, -83.6), 27), *some(2, DREG, (-106.9, 30.8, -86.4), 27)]},
    {"go": SEWAGE, "at": (-107.1, 33.0, -118.0), "range": 6, "back": ((-106.5, 32.8, -118.0), -3.124), "floor": 5},
    {"go": "Approach the Sentinel's Piece and observe the Light.", "at": (-104.7, 25.5, -195.3), "range": 7},
    {"go": "Resonate with the Sentinel's Piece to unleash Wolf's Light.", "at": (-134.0, 27.0, -206.6), "range": 6,
     "back": ((-108.6, 25.3, -200.4), -1.763), "actors": FILM_WRETCHES},
    {"movie": "iec_m2_mid01", "freezes": True},  # it has the lesson of Wolf's Strike: the player casts it
    # 3: the factory
    {"quest": "Underneath the Old City", "fight": "Proceed onward.", "back": ((-126.5, 23.9, -213.9), 2.199), "enemies": [
        (WRETCH, at, -65) for at in FILM_WRETCHES.values()]},
    {"go": "Proceed onward.", "at": (-82.8, 29.0, -237.3), "range": 5},
    {"go": "Proceed onward.", "at": (-77.0, 28.8, -253.0), "range": 3, "back": ((-83.3, 28.9, -231.7), 3.089)},
    {"quest": "Water Purification Plant", "go": PLANT, "at": (-70.0, 17.5, -263.0), "range": 6, "back": ((-78.3, 28.8, -249.8), 2.897)},
    {"fight": PLANT, "back": ((-68.3, 17.0, -264.9), 2.967), "enemies": [
        (CAPTAIN, (-63.8, 17.7, -289.5), 17), *some(3, DREG, (-43.1, 17.0, -313.1), 20)]},
    {"fight": PLANT, "back": ((-61.9, 17.9, -287.0), 2.199), "enemies": [
        (CAPTAIN, (-43.6, 19.0, -320.4), 17), *some(3, WRETCH, (-42.9, 17.0, -312.5), 12), *some(4, DREG, (-44.0, 17.0, -311.0), 20)]},
    {"fight": PLANT, "enemies": [(VANDAL, (-34.1, 14.9, -349.2), 20), (DREG, (-35.6, 14.9, -349.2), 20),
                                 (VANDAL, (-42.8, 14.9, -351.2), 20), (DREG, (-41.3, 14.9, -351.2), 20)]},
    {"go": PLANT, "at": (-37.3, 16.0, -366.0), "range": 6},
    {"fight": "Defeat Sabikis's minions.", "back": ((-39.3, 14.9, -369.8), -1.745), "enemies": [
        (CAPTAIN, (-68.8, 17.4, -382.8), 107), (CAPTAIN, (-70.7, 17.4, -369.1), 107),
        *some(2, DREG, (-60.6, 14.9, -379.1), 96), *some(2, DREG, (-62.5, 14.9, -369.2), 108)]},
    {"go": "Continue forward.", "at": (-73.5, 18.0, -382.9), "range": 4},
    {"go": "Continue forward.", "at": (-95.6, 15.5, -387.9), "range": 5},
    {"quest": "Underneath the Old City", "go": "Find a way to the Giant Hammer.", "at": (-122.2, 10.0, -402.2), "range": 5,
     "back": ((-97.3, 14.9, -387.4), -1.431), "floor": -30},
    {"go": "Find a way to the Giant Hammer.", "at": (-144.6, -2.0, -404.7), "range": 6, "back": ((-120.8, 9.1, -405.6), -2.531)},
    # 4: the hammer
    {"quest": "To the Giant Hammer", "go": HAMMER, "at": (-168.0, -9.0, -384.0), "range": 7, "back": ((-143.2, -2.4, -408.0), -0.401)},
    {"go": HAMMER, "at": (-357.5, -35.7, -388.8), "range": 6, "floor": -60},
    {"movie": "cj_m2_wanjiachajian_001"},
    {"quest": "Almost There", "hold": 65, "text": "Stay close to Zev and defend against the Fallen.", "at": (-352.4, -36.0, -389.5),
     "zev": (-352.4, -34.5, -389.5),
     "back": ((-345.1, -36.1, -389.2), 1.623), "waves": [
         (0, [(WRETCH, (-331.7, -37.0, -393.2), -90), (WRETCH, (-329.0, -37.1, -390.8), -90), (WRETCH, (-328.9, -37.0, -387.6), -90),
              (WRETCH, (-332.2, -36.9, -384.9), -90), *some(3, DREG, (-328.3, -37.2, -381.6), -90), *some(3, DREG, (-327.7, -37.2, -396.0), -90),
              (CAPTAIN, (-320.3, -36.6, -389.3), -90)]),
         (18, [*some(3, SHANK, (-328.3, -34.5, -381.6), -90), *some(3, SHANK, (-327.7, -34.5, -396.0), -90),
               *some(3, DREG, (-320.3, -36.6, -386.3), -90), (CAPTAIN, (-319.4, -38.0, -391.5), -90)]),
         (38, [*some(5, DREG, (-328.3, -37.2, -381.6), -90), *some(4, DREG, (-327.7, -37.2, -396.0), -90),
               (CAPTAIN, (-320.3, -36.6, -385.3), -90), (CAPTAIN, (-320.3, -36.6, -393.3), -90)])]},
    {"movie": "iec_m2_mid02_new"},
    # Sabikis falls back to the second and the third platform; his escort is the `help`
    {"quest": "Take Hold of the Light", "fight": "Defeat Sabikis, the Patroller.", "back": ((-345.1, -36.1, -389.2), 1.623),
     "enemies": [(SABIKIS, (-321.7, -36.7, -388.6), -90)], "help": [
         (1.0, [*some(4, DREG, (-328.3, -37.2, -381.6), -90), *some(4, DREG, (-327.7, -37.2, -396.0), -90),
                *some(3, WRETCH, (-314.0, -36.8, -380.5), -90), *some(3, WRETCH, (-314.0, -36.8, -396.5), -90)]),
         (0.66, [*some(5, DREG, (-324.6, -35.6, -365.8), 183), *some(5, DREG, (-287.1, -35.1, -365.8), 186),
                 *some(2, VANDAL, (-304.0, -36.8, -374.1), 206), *some(2, WRETCH, (-320.0, -35.8, -369.0), 183),
                 *some(2, WRETCH, (-292.0, -35.3, -369.0), 186), *some(4, SHANK, (-304.0, -33.8, -371.0), 206),
                 (ELITE, (-311.0, -34.5, -357.0), 183)], (-307.4, -34.5, -356.5)),
         (0.33, [*some(5, DREG, (-281.2, -35.6, -397.8), -90), *some(5, DREG, (-304.6, -36.1, -408.0), 0),
                 *some(2, VANDAL, (-294.2, -37.0, -398.0), -37), *some(2, WRETCH, (-284.0, -36.7, -395.0), -45),
                 *some(2, WRETCH, (-301.9, -36.7, -408.0), 0), *some(4, SHANK, (-294.2, -33.5, -400.0), -37),
                 (CAPTAIN, (-295.0, -35.0, -410.0), -37)], (-291.0, -35.0, -410.0))]},
    {"quest": "Unsheathed", "movie": "iec_m2_outro_new"},
]
