"""Fishing adapter for the offline equipment_v1 role store.

The character creation form never owns balances. Only modify the returned
inventory from a GateDb.transact callback, then publish after the save succeeds.
"""
import re


ANGLER_TOKEN = "2500017"
MAKESHIFT_BAIT = "5810001"
TOKEN_HOLD_LIMIT = 999999
_FISH = re.compile(r"580[0-9]{4}")
_CATCH_OR_BAIT = re.compile(f"{_FISH.pattern}|581000[1-7]")


class RewardStacks:
    """Explicitly use server-owned avatar items in an atomic role store.

    Only the host can opt in, after establishing the provenance of the
    reward inventory. Never wrap a character creation form or a plain save.
    """
    def __init__(self, store):
        if not callable(getattr(store, "transact", None)):
            raise TypeError("Reward stacks require a transactional store")
        self.store = store

    @property
    def data(self):
        return self.store.data

    def transact(self, change):
        return self.store.transact(change)


def is_fish(item):
    return (isinstance(item, str) and len(item) == 7 and item.startswith("580")
            and item.isascii() and item.isdigit())


def fishing_keys(items):
    """Skip unrelated stacks without matching each one against both patterns."""
    for key in items:
        if not isinstance(key, str):
            raise ValueError("Invalid inventory item ID")
        if key == ANGLER_TOKEN or (len(key) == 7 and (
                (key.startswith("580") and key.isascii() and key.isdigit())
                or (key.startswith("581000") and "1" <= key[6] <= "7"))):
            yield key


def count(value, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError("Invalid inventory quantity or period")
    return value


def _key(item):
    if not isinstance(item, str) or not item.strip():
        raise ValueError("Missing item ID")
    return item


def quantity(bag, item):
    return count(bag["items"].get(_key(item), 0))


def give(bag, item, amount):
    bag["items"][item] = quantity(bag, item) + count(amount, 1)


def take(bag, item, amount):
    left = quantity(bag, item) - count(amount, 1)
    if left < 0:
        raise ValueError("Insufficient inventory")
    if left:
        bag["items"][item] = left
    else:
        del bag["items"][item]


def _load(state, role, reward_stacks):
    """Read the legacy prototype on demand. Never combine two sets of balances."""
    avatars = state.get("avatars") if isinstance(state, dict) else None
    if not isinstance(avatars, dict) or role not in avatars or not isinstance(avatars[role], dict):
        raise ValueError("Unknown role")
    avatar = avatars[role]
    owners = state.get("equipment_v1", {})
    if not isinstance(owners, dict):
        raise ValueError("Invalid inventory store")
    owner = owners.get(role, {})
    if not isinstance(owner, dict) or not isinstance(owner.get("items", {}), dict):
        raise ValueError("Invalid inventory")
    # Older item-only inventories lack both maps. A partial pair is a
    # damaged loadout; filling either map would silently discard state.
    if ("weapons" in owner) != ("primary" in owner):
        raise ValueError("Invalid equipment map")
    equipment = owner.get("items", {})
    rewards = avatar.get("items", {})
    if not isinstance(rewards, dict):
        raise ValueError("Invalid reward inventory")
    # The reward reader converts digit keys to integers. Refuse aliases
    # rather than let two keys denote the same displayed stack.
    if any(not isinstance(k, str) or ((not k.isascii() or k.startswith("0")) and k.isdigit())
           for k in rewards):
        raise ValueError("Invalid reward item ID")
    selected, other = (rewards, equipment) if reward_stacks else (equipment, rewards)
    # Never import a creation form, merge balances or create a second ledger.
    if (reward_stacks and "fishing" in avatar) or any(fishing_keys(other)):
        raise ValueError("Conflicting inventories for this role")
    bag = {**owner, "items": dict(selected)}
    if "fishing" in owner:
        stats = owner["fishing"]
        if (not isinstance(stats, dict) or not isinstance(stats.get("receipts"), dict)
                or not {"week", "earned", "bundles"} <= stats.keys()):
            raise ValueError("Invalid fishing counters")
    if "fishing" in avatar:
        old = avatar["fishing"]
        if (not isinstance(old, dict) or not isinstance(old.get("fish"), dict)
                or not {"tokens", "makeshift", "week", "earned", "bundles", "receipts"} <= old.keys()):
            raise ValueError("Invalid legacy inventory")
        if "fishing" in owner or any(k in bag["items"] for k in (ANGLER_TOKEN, MAKESHIFT_BAIT)):
            raise ValueError("Conflicting inventories for this role")
        for item, amount in old["fish"].items():
            if item in bag["items"] or not is_fish(item):
                raise ValueError("Invalid legacy fish ID")
            if count(amount):
                give(bag, item, amount)
        for item, key in ((ANGLER_TOKEN, "tokens"), (MAKESHIFT_BAIT, "makeshift")):
            if count(old[key]):
                give(bag, item, old[key])
        bag["fishing"] = {k: old[k] for k in ("week", "earned", "bundles", "receipts")}
    return bag


def _period(bag, week):
    stats = bag.setdefault("fishing", {"week": week, "earned": 0, "bundles": 0, "receipts": {}})
    if (not isinstance(stats, dict) or not isinstance(stats.get("receipts"), dict)
            or not {"week", "earned", "bundles"} <= stats.keys()):
        raise ValueError("Invalid fishing counters")
    if count(week) < count(stats["week"]):
        raise ValueError("Outdated period")
    count(stats["earned"])
    count(stats["bundles"])
    if week > stats["week"]:
        stats.update(week=week, earned=0, bundles=0)
    return bag


def stage(state, role, week, receipt, operation, *, reward_stacks=False):
    """Called only on the private staged snapshot, never on a live save."""
    key = str(role)
    bag = _load(state, key, reward_stacks)
    receipts = bag.get("fishing", {}).get("receipts", {})
    if receipt in receipts:
        if receipts[receipt] != operation:
            raise ValueError("Transaction ID reused for a different operation")
        return None
    _period(bag, week)
    # The shared character store validates both equipment maps on every
    # write, even if the first owned item is a fish. Never select a weapon.
    for section in ("weapons", "primary"):
        if not isinstance(bag.setdefault(section, {}), dict):
            raise ValueError("Invalid equipment map")
    owners = state.setdefault("equipment_v1", {})
    if reward_stacks:
        # Bind the private draft's counts and receipts to the same commit.
        state["avatars"][key]["items"] = bag["items"]
        owner = owners.setdefault(key, {})
        for section in ("weapons", "primary", "fishing"):
            owner[section] = bag[section]
    else:
        state["avatars"][key].pop("fishing", None)
        owners[key] = bag
    return bag


def saved_week(db, role):
    stored = _load(db.data, str(role), isinstance(db, RewardStacks))
    return count(stored.get("fishing", {}).get("week", 0))


def snapshot(db, role, week):
    """Read counts and limits without writing a reset or exposing receipts."""
    stored = _load(db.data, str(role), isinstance(db, RewardStacks))
    bag = {"items": stored["items"]}
    if "fishing" in stored:
        bag["fishing"] = dict(stored["fishing"])
    _period(bag, week)
    del bag["fishing"]["receipts"]
    return bag
