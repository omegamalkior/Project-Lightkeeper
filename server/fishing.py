"""Local fishing transactions. Only trusted server code supplies policy and week."""
from dataclasses import dataclass, field
from typing import Mapping

import fishing_inventory as inventory
from fishing_inventory import ANGLER_TOKEN, MAKESHIFT_BAIT, count as _count

FISHING_SHOP = 110
MAKESHIFT_OFFER = 11020
TOKEN_PRICE = 10
BAIT_PER_BUNDLE = 5
WEEKLY_BUNDLES = 2


def _fish(item):
    if not inventory.is_fish(item):
        raise ValueError("Invalid catch ID")


@dataclass(frozen=True)
class FishingShop:
    # Load per-item prices from the operator's own local catalog. Never
    # derive a price from the display name, rarity, weight or stack size.
    payouts: Mapping[str, int] = field(default_factory=dict)
    weekly_cap: int | None = None

    def record_catch(self, db, role, receipt, week, fish):
        """Accept one confirmed catch from a local completion handler only."""
        _fish(fish)

        def award(bag):
            inventory.give(bag, fish, 1)

        return _apply(db, role, receipt, week, ["catch", fish], award)

    def sell(self, db, role, receipt, week, fish, quantity=1):
        """Sell only an owned, priced stack. Never silently forfeit excess tokens."""
        _fish(fish)
        return self.sell_stacks(db, role, receipt, week, {fish: quantity})

    def quote(self, bag, stacks):
        """Check the full proposed basket before removing a single fish."""
        if not isinstance(stacks, dict) or not stacks or len(stacks) > 128:
            raise ValueError("Invalid basket")
        reward = 0
        for fish, quantity in stacks.items():
            _fish(fish)
            if inventory.quantity(bag, fish) < _count(quantity, 1):
                raise ValueError("Insufficient fish")
            reward += quantity * _count(self.payouts.get(fish), 1)
        earned = _count(bag["fishing"]["earned"])
        if self.weekly_cap is not None and earned + reward > _count(self.weekly_cap, 1):
            raise ValueError("Weekly token limit")
        if inventory.quantity(bag, ANGLER_TOKEN) + reward > inventory.TOKEN_HOLD_LIMIT:
            raise ValueError("Angler Token inventory full")
        return reward

    def sell_stacks(self, db, role, receipt, week, stacks):
        if not isinstance(stacks, dict) or not 0 < len(stacks) <= 128:
            raise ValueError("Invalid basket")
        for item, quantity in stacks.items():
            _fish(item)
            _count(quantity, 1)
        ordered = sorted(stacks.items())
        # Preserve receipt compatibility with the original one-stack API.
        operation = (["sell", *ordered[0]] if len(ordered) == 1 else
                     ["sell_many", [list(pair) for pair in ordered]])

        def sale(bag):
            reward = self.quote(bag, dict(ordered))
            for fish, quantity in ordered:
                inventory.take(bag, fish, quantity)
            bag["fishing"]["earned"] += reward
            inventory.give(bag, ANGLER_TOKEN, reward)

        return _apply(db, role, receipt, week, operation, sale)

    def buy_makeshift(self, db, role, receipt, week, bundles=1):
        """Charge the token offer only. Other offers have different prerequisites."""
        _count(bundles, 1)
        cost = bundles * _count(TOKEN_PRICE, 1)

        def purchase(bag):
            if inventory.quantity(bag, ANGLER_TOKEN) < cost:
                raise ValueError("Insufficient Angler Tokens")
            if _count(bag["fishing"]["bundles"]) + bundles > WEEKLY_BUNDLES:
                raise ValueError("Weekly purchase limit")
            inventory.take(bag, ANGLER_TOKEN, cost)
            bag["fishing"]["bundles"] += bundles
            inventory.give(bag, MAKESHIFT_BAIT, BAIT_PER_BUNDLE * bundles)

        operation = ["makeshift"] if bundles == 1 else ["makeshift", bundles]
        return _apply(db, role, receipt, week, operation, purchase)


def _apply(db, role, receipt, week, operation, change):
    _count(week)
    if not isinstance(receipt, str) or not receipt.strip():
        raise ValueError("Missing transaction ID")

    def stage(state):
        bag = inventory.stage(state, role, week, receipt, operation,
                              reward_stacks=isinstance(db, inventory.RewardStacks))
        if bag is None:
            return False
        if operation[0] == "makeshift":
            bought = state["avatars"][str(role)].get("bought")
            if bought is not None and (not isinstance(bought, dict)
                                       or str(MAKESHIFT_OFFER) in bought or MAKESHIFT_OFFER in bought):
                raise ValueError("Conflicting shop purchase ledger")
        change(bag)
        bag["fishing"]["receipts"][receipt] = operation
        return True

    return db.transact(stage)
