"""The shops: what they sell, and what the player buys.

The client has the shops (VendorType) and their goods with prices and limits (VendorItem). The server says which shops
are open, what is on sale, and how often the player has bought something with a limit. How it answers a purchase is read
from recordings of the live game (docs/recordings.md)."""
import datetime

import gate
import rewards

# UConst.VendorRefreshTypeCls (VendorItem.refreshType): the property that counts what the player buys in a day, a week and so
# on. purchaseLimit is the most that is allowed, -1 as much as one likes
DAY, WEEK, MONTH, LIFE, PASS, SEASON = range(1, 7)
RECORDS = {DAY: "dailyRecord", WEEK: "weekRecord", MONTH: "monthRecord", LIFE: "lifeRecord", PASS: "battlePassRecord", SEASON: "seasonRecord"}


def period(refresh):
    """The number of this day, week, month or season. A day begins at 4:00 (rewards.today), and a week on Monday."""
    day = rewards.today()
    if refresh == DAY:
        return day
    if refresh == WEEK:
        return (day + 3) // 7  # day 0, the first of January 1970, was a Thursday
    if refresh == MONTH:
        date = datetime.date(1970, 1, 1) + datetime.timedelta(day)
        return date.year * 12 + date.month
    return gate.SEASON if refresh in (PASS, SEASON) else 0


def _positive_key(key):
    return isinstance(key, str) and key.isascii() and key.isdigit() and not key.startswith("0")


class Shops:
    """The shops for a session's player."""
    def __init__(self, session):
        self.session = session

    def open(self):
        """Every shop (VendorType) that is not part of an event is open, with all its goods (VendorItem).
        The client has their names and prices in its own tables; what is on sale comes from the server:
        ReceiveGoodsInfo, and ShopVendor_shopRefreshData for a shop whose goods change (scheduleID)."""
        session = self.session
        vendor_types = gate.game_table("VendorType")
        vendor_items = gate.game_table("VendorItem")
        shops = {}
        if isinstance(vendor_types, dict):
            for key, shop in vendor_types.items():
                if _positive_key(key) and isinstance(shop, dict) and "eventNo" not in shop:
                    shops[int(key)] = shop
        goods = {shop: [] for shop in shops}
        if isinstance(vendor_items, dict):
            for key, item in vendor_items.items():
                if _positive_key(key) and isinstance(item, dict):
                    shop_id = item.get("shop")
                    if type(shop_id) is int and shop_id in goods:
                        goods[shop_id].append(int(key))
        changing = {key: goods[key] for key, shop in shops.items() if "scheduleID" in shop}
        session.set_props(session.avatar_id, {"ShopVendor_openShopData": dict.fromkeys(shops, 1), "ShopVendor_shopRefreshData": changing})
        session.entity_call("ShopVendor.ReceiveGoodsInfo", {g: {} for key in goods for g in goods[key]}, eid=session.avatar_id)

    def _count(self, goods, refresh):
        """Current-period purchase count for one goods ID in O(1)."""
        if refresh not in RECORDS:
            return 0
        saved = self.session.avatar.get("bought")
        if not isinstance(saved, dict):
            return 0
        record = saved.get(str(goods))
        if not isinstance(record, (list, tuple)) or len(record) != 2:
            return 0
        times, when = record
        if type(times) is not int or times < 0 or type(when) is not int:
            return 0
        return times if when == period(refresh) else 0

    def bought(self):
        """What counts towards a limit today: {property: {goods: how often the player has bought them}}."""
        counts = {name: {} for name in RECORDS.values()}
        saved = self.session.avatar.get("bought")
        if not isinstance(saved, dict):
            return counts
        periods = {}
        for goods, record in saved.items():
            if not _positive_key(goods) or not isinstance(record, (list, tuple)) or len(record) != 2:
                continue
            times, when = record
            if type(times) is not int or times <= 0 or type(when) is not int:
                continue
            row = rewards.entry("VendorItem", goods)
            refresh = row.get("refreshType") if isinstance(row, dict) else None
            if refresh in RECORDS:
                current = periods.get(refresh)
                if current is None:
                    current = periods[refresh] = period(refresh)
                if when == current:
                    counts[RECORDS[refresh]][int(goods)] = times
        return counts

    def props(self):
        """The properties for the login."""
        return {"ShopVendor_" + name: counts for name, counts in self.bought().items()}

    def buy(self, shop, goods, times):
        """The player buys something, one or more times. The answer closes the dialog."""
        session = self.session
        avatar = getattr(session, "avatar", None)
        if not isinstance(avatar, dict) or session.avatar_id is None:
            return

        def reject():
            session.entity_call("ShopVendor.BuyResult", shop, goods, times, False, 0, eid=session.avatar_id)

        if type(shop) is not int or shop <= 0 or type(goods) is not int or goods <= 0 or type(times) is not int or times <= 0:
            return reject()
        data = rewards.entry("VendorItem", goods)
        if not isinstance(data, dict) or type(data.get("shop")) is not int or data.get("shop") != shop:
            return reject()
        currency = data.get("currency")
        unit_price = data.get("currencyNum")
        item_id = data.get("itemId")
        unit_count = data.get("count")
        most = data.get("purchaseLimit", 0)
        weapon_level = data.get("weaponLevel")
        refresh = data.get("refreshType")
        if (type(currency) is not int or type(unit_price) is not int or unit_price < 0
                or type(item_id) is not int or type(unit_count) is not int or unit_count <= 0
                or type(most) is not int or (most != -1 and most < 0)
                or (weapon_level is not None and (type(weapon_level) is not int or weapon_level < 0))):
            return reject()
        name = RECORDS.get(refresh)
        if name and "bought" in avatar and not isinstance(avatar["bought"], dict):
            return reject()
        if "items" in avatar and not isinstance(avatar["items"], dict):
            return reject()
        total = self._count(goods, refresh) + times
        if (most != -1 and total > most) or not rewards.fits(item_id):
            return reject()

        cost = unit_price * times
        owned = avatar.get("items")
        if cost > 0:
            cls, bag, _ = rewards.items().get(currency, (None, None, 0))
            if cls not in rewards.WALLET and (bag not in rewards.BAGS or rewards.BAGS[bag] not in session.rewards.bags):
                return reject()
            had = owned.get(str(currency), 0) if isinstance(owned, dict) else 0
            if type(had) is not int or had < cost:
                return reject()

        grant = unit_count * times
        item_cls, item_bag, item_most = rewards.items().get(item_id, (None, None, 0))
        item_row = rewards.entry("ItemData", item_id)
        direct_use = isinstance(item_row, dict) and bool(item_row.get("directUse"))
        if not direct_use and (item_cls in rewards.WALLET or item_bag in rewards.BAGS):
            if item_bag in rewards.BAGS and rewards.BAGS[item_bag] not in session.rewards.bags:
                return reject()
            had_item = owned.get(str(item_id), 0) if isinstance(owned, dict) else 0
            if type(had_item) is not int or had_item < 0 or type(item_most) is not int:
                return reject()
            if item_most > 0 and had_item - (cost if item_id == currency else 0) + grant > item_most:
                return reject()

        gear_level = (
            session.rewards.gear()
            if (weapon_level is None or weapon_level == 0)
            and item_bag == rewards.WEAPON
            and not (isinstance(item_row, dict) and item_row.get("weaponItemID"))
            else weapon_level
        )
        vendor_types = gate.game_table("VendorType")
        shop_row = vendor_types.get(str(shop), {}) if isinstance(vendor_types, dict) else {}
        source = shop_row.get("showType", "BuyInShop") if isinstance(shop_row, dict) else "BuyInShop"

        updates, draft = session.rewards._draft()
        maps = [avatar] + [avatar[key] for key in ("items", "bought", "wardrobe", "rewardCounts", "pub_info")
                           if key in avatar and isinstance(avatar[key], dict)]
        undo = [(mapping, mapping.copy()) for mapping in maps]

        def rollback():
            for mapping, key, previous in reversed(draft._undo):
                if previous is rewards._MISSING:
                    mapping.pop(key, None)
                else:
                    mapping[key] = previous
            for mapping, previous in undo:
                mapping.clear()
                mapping.update(previous)

        try:
            if cost > 0 and not draft.pay(currency, cost):
                rollback()
                return reject()
            if name:
                avatar.setdefault("bought", {})[str(goods)] = [total, period(refresh)]
                updates.set_attr(session.avatar_id, ["ShopVendor_" + name, goods], total)
            split = len(updates.changes)
            got = draft._collect((), {source: {(item_id, gear_level): grant}})
            shown = got.get(source, {})
            delivered = (sum(shown.get(rewards.BAG_OTHER, {}).values())
                         + sum(len(v) for k, v in shown.items() if k not in (rewards.BAG_OTHER, rewards.LEVELS)))
            if delivered <= 0 if direct_use else delivered < grant:
                rollback()
                return reject()
            gate.DB.save()
        except Exception:
            rollback()
            raise

        if updates.weapons:
            session.weapons.update(updates.weapons)
        for bag, things in draft.moved.items():
            session.rewards.moved[bag].extend(things)
        for send, args in updates.changes[:split]:
            send(*args)
        session.entity_call("ShopVendor.BuyResult", shop, goods, times, True, 0, eid=session.avatar_id)
        for send, args in updates.changes[split:]:
            send(*args)
        for call, args in updates.later:
            call(*args)
        session.rewards._announce(got)
        session.quests.event("ShopBuy", shopId=shop)
