"""Opt-in game-window inventory. Only a current local choice commits a trade."""
import json
import os
from pathlib import Path
import re
import uuid

import fishing_inventory as inventory
from fishing import (BAIT_PER_BUNDLE, FISHING_SHOP, MAKESHIFT_OFFER, TOKEN_PRICE,
                     WEEKLY_BUNDLES, FishingShop)
from fishing_inventory import ANGLER_TOKEN, MAKESHIFT_BAIT, count, quantity


def _read_policy(folder):
    configured = os.environ.get("LIGHTKEEPER_FISHING_RATES")
    path = Path(configured) if configured else folder / "rates.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        if configured:
            raise
        return FishingShop(), None
    if not isinstance(data, dict) or data.keys() - {"week", "weekly_cap", "payouts"}:
        raise ValueError("Invalid fishing policy")
    rates = data.get("payouts", {})
    if not isinstance(rates, dict) or any(not inventory.is_fish(k) for k in rates):
        raise ValueError("Expected a fishing item ID")
    for amount in rates.values():
        count(amount, 1)
    cap = count(data["weekly_cap"], 1) if "weekly_cap" in data else None
    week = count(data["week"]) if "week" in data else None
    return FishingShop(rates, cap), week


def _names(path):
    if not path:
        return {}
    data = json.loads(Path(path).read_bytes())
    if not isinstance(data, dict):
        raise ValueError("Invalid fishing catalog")
    result = {}
    for key, value in data.items():
        if (value == "Sell" and isinstance(key, str) and len(key) == 42
                and key.startswith("TID_CA.ItemData.580")
                and key.endswith(".useTypeDescription")):
            item = key[16:23]
            if not (item.isascii() and item.isdigit()):
                continue
            # Some priced, sellable IDs have no English name. Keep the ID visible.
            label = data.get(f"TID_CA.ClanFishData.{item}.name") or data.get(
                f"TID_CA.ItemData.{item}.name") or "Fish"
            if not isinstance(label, str):
                raise ValueError("Invalid fishing item label")
            result[item] = " ".join(label.split()).replace("&", "&&")[:48]
    return result


class FishingMenu:
    """One current local player. Every menu choice is bound to a saved view."""
    def __init__(self, db, role, folder, catalog=None):
        self.db = db
        self.role = str(role)
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.request = self.folder / "request.txt"
        self.shop, week = _read_policy(self.folder)
        self.names = _names(catalog)
        if catalog and self.shop.payouts.keys() - self.names.keys():
            raise ValueError("Unknown fishing item in local rates")
        # No verified time zone or reset boundary. Keep the current period
        # until the offline operator supplies a higher index on login.
        self.week = inventory.saved_week(db, role) if week is None else week
        self.publish("")

    def owned_items(self):
        """Return only fishing stacks for the active role, never receipts or a save."""
        bag = inventory.snapshot(self.db, self.role, self.week)
        items = bag["items"]
        return {int(k): items[k] for k in inventory.fishing_keys(items) if count(items[k])}

    def _retire_confirmation(self):
        # A rejected replacement retires the old quote, not the regular menu.
        if self.has_confirmation:
            self.version = None

    def propose_sale(self, items):
        self._retire_confirmation()
        # Inventory sends {item ID: count}, not a price or a receipt. Never
        # turn a repeated, unnumbered network request into a second charge.
        if not isinstance(items, dict) or not 0 < len(items) <= 128:
            raise ValueError("Invalid selection")
        if any(type(k) is not int for k in items):
            raise ValueError("Expected numeric item IDs")
        stacks = {str(k): count(v, 1) for k, v in items.items()}
        self.publish("", ("sale", stacks))

    def propose_purchase(self, shop_id, uid, bundles):
        self._retire_confirmation()
        if (type(shop_id) is not int or type(uid) is not int or
                (shop_id, uid) != (FISHING_SHOP, MAKESHIFT_OFFER)):
            raise ValueError("Unsupported shop or offer")
        self.publish("", ("purchase", count(bundles, 1)))

    def publish(self, status, proposal=None):
        bag = inventory.snapshot(self.db, self.role, self.week)
        balance = quantity(bag, ANGLER_TOKEN)
        bait = quantity(bag, MAKESHIFT_BAIT)
        stats = bag["fishing"]
        remaining = max(0, WEEKLY_BUNDLES - stats["bundles"])
        ticket = uuid.uuid4().hex
        lines = [ticket, f"0\tAngler Tokens  {balance}     Makeshift Bait  {bait}"]
        choices = {}

        def line(label, action=None):
            index = 0
            if action is not None:
                index = len(choices) + 1
                choices[index] = action
            lines.append(f"{index}\t{label}")

        if status:
            line(status)
        if proposal:
            kind, selection = proposal
            if kind == "sale":
                reward = self.shop.quote(bag, selection)
                line(f"Confirm inventory sale of {sum(selection.values())} for {reward} tokens",
                     proposal)
            elif kind == "purchase":
                if selection > remaining or selection * TOKEN_PRICE > balance:
                    raise ValueError("Offer unavailable")
                line(f"Confirm {BAIT_PER_BUNDLE * selection} Makeshift Bait for "
                     f"{TOKEN_PRICE * selection} tokens", proposal)
        line(f"Buy {BAIT_PER_BUNDLE} Makeshift Bait for {TOKEN_PRICE} tokens   ({remaining} left)",
             "buy" if remaining and balance >= TOKEN_PRICE else None)
        cap = self.shop.weekly_cap
        if not self.shop.payouts:
            line("Sales unavailable until local payouts are loaded")
        else:
            limit = f" / {cap} (local limit)" if cap is not None else ""
            line(f"Tokens earned this week  {stats['earned']}{limit}")
        catches = sorted(k for k in bag["items"] if inventory.is_fish(k))
        if not catches:
            line("No fish in this inventory")
        for item in catches:
            amount = quantity(bag, item)
            if not amount:
                continue
            label = f"{self.names.get(item, 'Fish')}  #{item}  x{amount}"
            price = self.shop.payouts.get(item)
            if price is None:
                line(label)
            elif cap is not None and price + stats["earned"] > cap:
                line(label + "   Over weekly limit")
            elif price + balance > inventory.TOKEN_HOLD_LIMIT:
                line(label + "   Angler Token inventory full")
            else:
                line(f"Sell 1 for {price} tokens    {label}", item)
        pending = self.folder / "offer.next"
        try:
            pending.write_bytes(("\n".join(lines) + "\n").encode("utf-8"))
            os.replace(pending, self.folder / "offer.txt")
        except BaseException:
            pending.unlink(missing_ok=True)
            raise
        self.ticket, self.choices = ticket, choices
        self.has_confirmation = proposal is not None
        self.version = self.db.data

    def poll(self):
        if not self.request.is_file():
            if self.version is not self.db.data:
                self.publish("")
            return
        with self.request.open("rb") as handle:
            raw = handle.read(65)
        match = re.fullmatch(rb"([0-9a-f]{32}) ([1-9][0-9]{0,3})\n", raw)
        status = "Inventory changed. Reopen to review."
        success = None
        if (match and match[1].decode() == self.ticket and
                self.version is self.db.data and int(match[2]) in self.choices):
            action = self.choices[int(match[2])]
            args = (self.db, self.role, "fishing:" + self.ticket, self.week)
            try:
                if isinstance(action, tuple):
                    kind, selected = action
                    if kind == "sale":
                        changed = self.shop.sell_stacks(*args, selected)
                        status = f"Sold {sum(selected.values())} from inventory"
                        success = ("sale", sum(selected.values()))
                    else:
                        changed = self.shop.buy_makeshift(*args, selected)
                        status = f"Bought {BAIT_PER_BUNDLE * selected} Makeshift Bait"
                        success = ("purchase", selected)
                elif action == "buy":
                    changed = self.shop.buy_makeshift(*args)
                    status = "Bought 5 Makeshift Bait"
                    success = ("purchase", 1)
                else:
                    changed = self.shop.sell(*args, action)
                    status = f"Sold 1 fish for {self.shop.payouts[action]} tokens"
                    success = ("sale", 1)
                if not changed:
                    status = "Already saved"
                    success = None
            except (ValueError, OSError):
                status = "Trade failed. No change. Review and try again."
            except RuntimeError:
                status = "Save changed on disk. Restart the local server."
        # Never acknowledge an operation before the committed balances are visible.
        self.publish(status)
        self.request.unlink(missing_ok=True)
        return success
