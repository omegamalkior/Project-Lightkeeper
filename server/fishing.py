"""Local fishing transactions. Only trusted server code supplies policy and week."""
from dataclasses import dataclass, field
from typing import Mapping


def _count(value, minimum=0):
    if type(value) is not int or value < minimum:
        raise ValueError("Invalid fishing quantity or period")
    return value


@dataclass(frozen=True)
class FishingShop:
    # September and October 2025 screenshots, see docs/haven-fishing.md.
    # No default sale price or weekly earnings cap has been established.
    payouts: Mapping[str, int] = field(default_factory=dict)
    weekly_cap: int | None = None

    def record_catch(self, db, role, receipt, week, fish):
        """Accept one confirmed catch from a local completion handler only."""
        if not isinstance(fish, str) or not fish.strip():
            raise ValueError("Missing fish type")

        def award(bag):
            bag["fish"][fish] = _count(bag["fish"].get(fish, 0)) + 1

        return _apply(db, role, receipt, week, ["catch", fish], award)

    def sell(self, db, role, receipt, week, fish, quantity=1):
        """Sell only an owned, priced stack. Never silently forfeit excess tokens."""
        if not isinstance(fish, str) or not fish:
            raise ValueError("Missing fish type")
        _count(quantity, 1)

        def sale(bag):
            price = _count(self.payouts.get(fish), 1)
            cap = _count(self.weekly_cap, 1)
            owned = _count(bag["fish"].get(fish, 0))
            if owned < quantity:
                raise ValueError("Insufficient fish")
            reward = quantity * price
            if _count(bag["earned"]) + reward > cap:
                raise ValueError("Weekly token limit")
            bag["fish"][fish] = owned - quantity
            bag["earned"] += reward
            bag["tokens"] = _count(bag["tokens"]) + reward

        return _apply(db, role, receipt, week, ["sell", fish, quantity], sale)

    def buy_makeshift(self, db, role, receipt, week):
        """Buy one five-piece bundle at the documented token offer."""
        def purchase(bag):
            if _count(bag["tokens"]) < 10:
                raise ValueError("Insufficient Angler Tokens")
            if _count(bag["bundles"]) >= 2:
                raise ValueError("Weekly purchase limit")
            bag["tokens"] -= 10
            bag["bundles"] += 1
            bag["makeshift"] = _count(bag["makeshift"]) + 5

        return _apply(db, role, receipt, week, ["makeshift"], purchase)


def _apply(db, role, receipt, week, operation, change):
    _count(week)
    if not isinstance(receipt, str) or not receipt.strip():
        raise ValueError("Missing transaction ID")

    def stage(state):
        avatar = state["avatars"][str(role)]
        bag = avatar.setdefault("fishing", {
            "fish": {}, "tokens": 0, "makeshift": 0, "receipts": {},
            "week": week, "earned": 0, "bundles": 0,
        })
        receipts = bag["receipts"]
        if receipt in receipts:
            if receipts[receipt] != operation:
                raise ValueError("Transaction ID reused for a different operation")
            return False
        if week < _count(bag["week"]):
            raise ValueError("Outdated period")
        if week > bag["week"]:
            bag.update(week=week, earned=0, bundles=0)
        change(bag)
        receipts[receipt] = operation
        return True

    return db.transact(stage)
