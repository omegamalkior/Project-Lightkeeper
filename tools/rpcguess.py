"""Names for calls of the client that the emulator's log has only by number ("#1567368857"): python -I tools/rpcguess.py runtime/server.log

The number is a hash of "Component.Method" (gate.rpc_index), so a name that we make up can be checked. This tries verb + noun for many
components, with what is given as further words. A hit is no proof: with seven million names, one number in 300 fits by accident. So look at
whether it makes sense for the arguments. Words of your own: --component Ghost --word RoleGhost"""
import argparse
import hashlib
import itertools
import re

COMPONENTS = """Dress Vehicle Emote AIEmote DressSuit Role Exterior Ghost Sticker Equip Skin Reliquary RoleDress Avatar Character Mail Match Team
Achievement Friend Plaque PersonalInterface Backpack Weapon Dungeon Gameplay Destination Trove""".split()
VERBS = """Change Set Equip Use Switch Apply Req Request Update Save Try Put PutOn Wear Select ReqChange RequestChange TryChange ReqSet ReqEquip
ReqUse TryEquip TrySet TryUse Modify Replace Clear Delete Unlock Buy Reset TakeOff Get Confirm Cancel Start Finish""".split()
WHOSE = ["", "Role", "Player", "Avatar", "Current", "Cur", "Using", "New", "Single", "One"]
NOUNS = """Vehicle Dress DressItem DressSlot Part Slot Skin Ghost GhostSkin Helmet HelmetMask TeleportEffect Teleport Reliquary ReliquarySkin Relic
Emote EmoteSlot SettleEmote SettleEmoteSlot BadgeEmote BadgeEmoteSlot BubbleEmote BubbleEmoteSlot AIEmote AIEmoteSlot SayHiEmote DefaultSayHiEmote
Suit SuitName DressSuit Scheme Item Exterior Sticker StickerColor VehicleFlame WeaponSkin Ready State Mail Reward""".split()
ENDS = ["", "ToAllRole", "ToAllRoles", "ForAllRole", "AllRole", "ToAll", "Request", "ID", "Id", "Item", "ItemID", "Color", "Success"]


def number(name):
    b = hashlib.md5((name + "0").encode()).digest()
    return (b[-4] & 0x7F) << 24 | b[-3] << 16 | b[-2] << 8 | b[-1]


def find(wanted, components=(), words=()):
    """The names that have one of these numbers: (number, name)."""
    for component in dict.fromkeys([*components, *COMPONENTS]):
        for parts in itertools.product(VERBS, WHOSE, dict.fromkeys([*words, *NOUNS]), ENDS):
            name = f"{component}.{''.join(parts)}"
            if (index := number(name)) in wanted:
                yield index, name


if __name__ == "__main__":
    ask = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ask.add_argument("what", nargs="+", help="logs of the emulator, or numbers")
    ask.add_argument("--component", action="append", default=[])
    ask.add_argument("--word", action="append", default=[])
    asked, wanted = ask.parse_args(), set()
    for one in asked.what:
        if one.isdigit():
            wanted.add(int(one))
        else:
            with open(one, encoding="utf-8", errors="replace") as f:
                wanted |= {int(index) for line in f for index in re.findall(r"<- \S*?\.#(\d+)\(", line)}
    print(f"{len(wanted)} numbers without a name")
    for index, name in find(wanted, asked.component, asked.word):
        print(index, name)
