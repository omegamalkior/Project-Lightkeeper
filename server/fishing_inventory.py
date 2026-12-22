"""Fishing adapter for the offline equipment_v1 role store.

The character creation form never owns balances. Only modify the returned
inventory from a GateDb.transact callback, then publish after the save succeeds.
"""
import re


ANGLER_TOKEN = "2500017"
MAKESHIFT_BAIT = "5810001"
TOKEN_HOLD_LIMIT = 999999


def is_fish(item):
    return isinstance(item, str) and bool(re.fullmatch(r"580[0-9]{4}", item))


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


def _load(state, role):
    """Read the legacy prototype on demand. Never combine two sets of balances."""
    avatar = state["avatars"][role]
    owners = state.get("equipment_v1", {})
    if not isinstance(owners, dict):
        raise ValueError("Invalid inventory store")
    owner = owners.get(role, {})
    if not isinstance(owner, dict) or not isinstance(owner.get("items", {}), dict):
        raise ValueError("Invalid inventory")
    # Preserve actual weapon copies, selections and unrelated material stacks.
    bag = {**owner, "items": dict(owner.get("items", {}))}
    if "fishing" in owner:
        stats = owner["fishing"]
        if not isinstance(stats, dict) or not isinstance(stats.get("receipts"), dict):
            raise ValueError("Invalid fishing counters")
    if "fishing" in avatar:
        old = avatar["fishing"]
        if not isinstance(old, dict) or not isinstance(old.get("fish"), dict):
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
    if not isinstance(stats["receipts"], dict):
        raise ValueError("Invalid receipts")
    if count(week) < count(stats["week"]):
        raise ValueError("Outdated period")
    count(stats["earned"])
    count(stats["bundles"])
    if week > stats["week"]:
        stats.update(week=week, earned=0, bundles=0)
    return bag


def stage(state, role, week, receipt, operation):
    """Called only on the private staged snapshot, never on a live save."""
    key = str(role)
    bag = _load(state, key)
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
    state["avatars"][key].pop("fishing", None)
    state.setdefault("equipment_v1", {})[key] = bag
    return bag


def saved_week(db, role):
    return count(_load(db.data, str(role)).get("fishing", {}).get("week", 0))


def snapshot(db, role, week):
    """Read counts and limits without writing a reset or exposing receipts."""
    stored = _load(db.data, str(role))
    bag = {"items": dict(stored["items"])}
    if "fishing" in stored:
        bag["fishing"] = dict(stored["fishing"])
    _period(bag, week)
    del bag["fishing"]["receipts"]
    return bag
