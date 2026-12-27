"""Who stood in which group of a level script, from recordings of the live game: {the group's key in the level script: "number kind, ..."}.
The level scripts have the places of the groups, but not who is in them. For all others that is worked out from the names (missions.cast), or a
guess (steps.Fight). A kind is a name of MonsterPrefab without "Common_"; those that do not begin with that have a "=" before them."""

CREWS = {
    # Ikora_Quest02_JSC: the second quest of Ikora (20803)
    "ZEy7ThCugc7zJotKXWmhnB": "5 Fallen_Dreg_Pistol_Normal",
    "QiMUziro9eZ3ch9YFjRsk9": "2 Fallen_Vandal_Rifle_Elite",
    "pHqpZBippjKCegobcdq99H": "4 Fallen_Dreg_Pistol_Normal",
    "SbPk3qrnoKjEY8jbzDZRVk": "1 Fallen_Servitor_Default_Elite",
    "SdonPYoJAfSG9a2wiiXa9Z": "2 Fallen_Dreg_Pistol_Normal",
    "xd5c9qXeoLJYZNAJ5jvBB7": "3 Fallen_Dreg_Pistol_Normal",
    "EXKPXCTuCs2fXKF8cjTnWk": "1 Fallen_Captain_MoltenWelder_Elite, 1 Fallen_Dreg_Pistol_Normal",
    "nFEPSCTHFxFWoPwRi7dCRA": "1 Fallen_Vandal_WireRifle_Elite",
    "tkK9RJY7BunHhsAxDQHzM3": "2 Fallen_Vandal_Rifle_Normal",
    "M87dCyn8uQN5TNM73hSAmA": "1 Fallen_Captain_MoltenWelder_Elite, 3 Fallen_Dreg_Pistol_Normal",
    "SnXfA6HNzQkXT35VJfqrjR": "5 Hive_Thrall_Default_Normal",
    "73zNZau8eVuFo22q3MYEME": "1 Hive_Shrieker_Default_Normal",
    "XRrY3g2VaoCTp5j9wfcx2H": "4 Hive_Thrall_Default_Normal",
    "9NKRD8sdkUVsHWPUvv9Q3b": "1 Hive_Knight_Cleaver_Elite",
    "dQVLsHH6PeLQJMqQtXtKST": "4 Hive_Thrall_Default_Normal",
    # Ikora_Quest03_JSC: the fourth one (20805), before its mission
    "FjzfysoB7QFaVFXo3V64Sb": "1 Hive_Knight_Boomer_Elite, 7 Hive_Acolyte_Shredder_Normal",
    "eHo7jUFcDUZEwyX2y8L7yS": "4 Hive_Thrall_Default_Normal",
    "MRVNDbaKgVnPJ8KKLXT5Bh": "1 Hive_Wizard_Default_Elite",
    "kVxomoiymKbioAi3K32bPP": "4 Hive_Thrall_Default_Normal",
    # Ikora_Quest03_AR: its mission (604201)
    "kpezyarFjfdafcWRcXXm2Q": "1 Hive_Wizard_Default_Elite",
    "TXhefEZtTa9dvmfnNc98EA": "3 Hive_Acolyte_Shredder_Normal",
    "5RBHRz79KzvBAJ9zDxKT4C": "1 Hive_Knight_Cleaver_Elite, 4 Hive_Thrall_Default_Normal",
    "H3VUFqdn6D3WELaLDWbCHL": "3 Hive_Acolyte_Shredder_Normal",
    "9kLEWzTfEPKbUNRYBxc3yj": "1 Hive_Wizard_Default_Elite",
    "AkvD79oWz2uz3pyW3naC8S": "1 Hive_Wizard_Default_Elite",
    "3Vyux4Use8WxUTidHuxYCG": "4 Hive_Thrall_Default_Normal",
    "w3imxkg4mey5qRE9AkLkQB": "2 Hive_Knight_Cleaver_Elite",
    "5TBW343gNgfBWpcAwbNnEX": "4 Hive_Thrall_Default_Normal",
    "AGdgW6zRP6UmyWREc5SSkJ": "1 Hive_Ogre_Default_Head",
    "L9pQUPPQP7VcQULn8279xS": "1 Hive_Knight_Cleaver_Elite",
    "rLosJNMtBapUP7oL22XhFo": "4 Hive_Thrall_Default_Normal",
    "KZPJU3QTretZd8V2KBgBwY": "4 Hive_Thrall_Default_Normal",
    "3SRkhktxafBQ32PB59jMyD": "1 Hive_Wizard_Default_Head",
    "S7yGLGxGtATzt4gCpzPGQK": "3 Hive_Thrall_Default_Normal",
    "Uhmk4Sau5cXtMs5tABDU8b": "3 Hive_Thrall_Default_Normal",
    "b6ZndiDmXFSVyYQMjDMvQH": "1 Hive_Knight_Cleaver_Elite_WithShield, 4 Hive_Thrall_Default_Normal",
    "W8wfQ4CyKYCB3WBToo6FsV": "1 Hive_Knight_Cleaver_Elite_WithShield, 4 Hive_Thrall_Default_Normal",
    # 500535, 500323, 500319, 500432, 500513, 500543: rooms of the Realm of the Nine
    "QHYU7UnDSwL9XDYvQQogx2": "2 Hive_Thrall_Default_Normal",
    "dFbhxpsv5F4EBjAdbkJLrU": "2 Hive_Thrall_Default_Normal",
    "jtiqxUpbEE9NigZBBYfq7h": "1 Hive_Acolyte_Shredder_Normal",
    "5W2oc3YkpbGQ2FF998xPSU": "1 Hive_Knight_Boomer_Elite",
    "9tjEWvEtig5gigUQLnV7y8": "1 Hive_Acolyte_Shredder_Normal",
    "cJ5vjVPsGn6uCk5igrQfuD": "1 Hive_Knight_Boomer_Elite",
    "hrydpznytjt2pNzBb5Qnfm": "1 Hive_Acolyte_Shredder_Normal",
    "vthxbJziggsuzvzeGcvMyS": "1 Hive_Acolyte_Shredder_Normal",
    "pgTmQVLQsDvGPJmEqHR64m": "1 Hive_Acolyte_SoulfireRifle_Normal",
    "tnqH4b23zSaMmCakeksgYm": "1 Hive_Acolyte_SoulfireRifle_Normal",
    "Uqky2GQpsVzQ3j32XAHfzE": "3 Hive_Acolyte_Shredder_Normal",
    "o8zPFWmst7QG4rSuBFR2rQ": "1 Hive_Acolyte_SoulfireRifle_Normal",
    "zxrRJGJGJPBo3YRGAq2toL": "3 Hive_Acolyte_Shredder_Normal",
    "RxK4SY3BpgKZLxQ2PSQ68d": "1 Hive_Knight_Boomer_Elite",
    "jPMmsoc5ijB4UtDGyM5RHG": "3 Fallen_Vandal_Rifle_Normal",
    "2Hrk55j4Ur9ZUufRXGSXKm": "3 Fallen_Vandal_Rifle_Normal",
    "utH22CTGJHbcXLPr24ebL5": "3 Fallen_Dreg_Pistol_Normal",
    "xHc554QzNjAfMKsWP8vwdH": "1 Fallen_Shank_Sniper_Elite",
    "ot3uK23fUxXsxuW64Yt6ET": "1 Fallen_Shank_Sniper_Elite",
    "v6tTXLe7AZfaWoRPL8JuyM": "3 Fallen_Dreg_Pistol_Normal",
    "ofTHURoMhKHKFQjYAcJrbc": "2 Fallen_Shank_Exploder_Normal",
    "8zakzumWGKMx97XvYcku6U": "3 Fallen_Dreg_Pistol_Normal",
    "AghocCTqVP8bLkFzQHq79F": "2 Fallen_Shank_Exploder_Normal",
    "Wn59Kg7dK2aQiKX2uwgNdJ": "2 Fallen_Vandal_Rifle_Elite",
    "42JhRcXr3jH9GUiztWwPbB": "2 Hive_Acolyte_Shredder_Normal",
    "2bPc5SbNbs5Vu2jH2JSqeB": "2 Hive_Acolyte_Shredder_Normal",
    "GkJVVTr44b7rrHwj744qVL": "2 Hive_Thrall_Cursed_Normal",
    "eKpg4yNbsdXCiQ9grBG9aN": "3 Hive_Acolyte_Shredder_Normal",
    "GyByLhv9mp4UtfLSKArR8j": "2 Hive_Thrall_Cursed_Normal",
    "RcCTmA86EKRaj93adZV7JX": "3 Hive_Acolyte_Shredder_Normal",
    "xiBWbJVLuBFhS6vhoD7RaF": "1 Hive_Knight_Boomer_Elite",
    "JstKqZmgkYhmbtMzSxkAdd": "1 Hive_Acolyte_SoulfireRifle_Normal",
    "KrYfGpvRgRMRSMwYMUbZQn": "3 Hive_Acolyte_Shredder_Normal",
    "3EDMWKVqm7Z4TJSSE2YQc8": "1 Hive_Acolyte_SoulfireRifle_Normal",
    "V3CSedPRHYBD9Tn2pBa6MN": "1 Hive_Ogre_Default_Elite",
}

# What somebody says in a step of a quest without a conversation: {the step's key: [(seconds, DialogData)]}. The level scripts begin it.
LINES = {
    "DrvsonwELGdZLiJi53PUPG": [(0.5, "side_char_Ikora_quest02_01")],
    "iSkRj3Hg8yYjTaiEk2dW9V": [(0.1, "side_char_Ikora_quest02_02")],
    "N8vGA4rFaJZGhGi2jYdvok": [(0.1, "side_char_Ikora_quest02_06"), (5.0, "side_char_Ikora_quest02_04")],
    "8Rw7ykuXEUcvcZpNSAhGLa": [(0.1, "side_char_Ikora_quest02_11")],
    "xYSmGzN4QbTNHYoXWcmFF5": [(0.1, "side_char_Ikora_quest02_19"), (43.8, "side_char_Ikora_quest02_16")],
    "MvUvdgXhdhTJXkFYtv6jQg": [(0.1, "side_char_Ikora_dialog02_01")],
    "nppKwSAGYj7fHsdgouZjDg": [(1.3, "side_char_Ikora_quest03_02")],
    "BGuRJJdCJTaTUZXqW7Z5Kg": [(0.1, "side_char_Ikora_quest03_07")],
    "bNFZ6YcBMJFb4CTkZFHuYd": [(0.1, "side_char_Ikora_dialog03_02")],
}


def crew(key):
    """The enemies of a group: [prefabs], or None if nobody has recorded it."""
    if key not in CREWS:
        return None
    found = []
    for part in CREWS[key].split(", "):
        number, kind = part.split(" ")
        found += [kind[1:] if kind.startswith("=") else "Common_" + kind] * int(number)
    return found
