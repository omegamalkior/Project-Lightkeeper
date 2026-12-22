"""Reward producers for the offline build. No save files or connections at import."""


def grant_primary_once(db, role, character, copy_id, definition):
    """Forward only new drops to the combined build's grant-and-equip handler.

    Earlier handlers also selected an existing copy, so retrying A after a
    switch to B could undo the player's choice. A copy belongs to the role,
    not to the current playable character. The existing writer owns the
    transaction, including stale-writer rejection. Propagate write failures.
    """
    role = str(role)
    if role not in db.data["avatars"]:
        raise ValueError("Unknown role")
    if not isinstance(copy_id, str) or not copy_id.strip():
        raise ValueError("A stable weapon copy ID is required")
    if any(type(n) is not int or n <= 0 for n in (character, definition)):
        raise ValueError("Invalid character or weapon definition")
    bag = db.data.get("equipment_v1", {}).get(role, {}).get("weapons", {})
    if copy_id in bag:
        if type(bag[copy_id]) is not int or bag[copy_id] != definition:
            raise ValueError("Conflicting weapon copy")
        return False
    # The original writer returned None on success. Check the resulting bag
    # instead of treating its return value as proof of delivery.
    db.grant_and_equip_primary(role, character, copy_id, definition)
    saved = db.data.get("equipment_v1", {}).get(role, {}).get("weapons", {})
    if type(saved.get(copy_id)) is not int or saved.get(copy_id) != definition:
        raise RuntimeError("Weapon award was not recorded")
    return True


class TeamRewards:
    """Read the combined build's existing team receipts. Never write the bag."""
    def __init__(self, db):
        self.db = db

    def known(self, role):
        return role in self.db.data["avatars"]

    def paid(self, role, key):
        team = self.db.data.get("team_progress", {}).get(role, {})
        receipts = team.get("receipts", {})
        if key not in receipts:
            return None
        value = receipts[key]
        return value if type(value) is int else 0  # Malformed receipts must not reopen a chest.

    def award(self, role, key, amount):
        return self.db.award_team_xp(role, key, amount)


class ProfileRewards:
    """Alternative adapter for the standalone shared progress library.

    Use one adapter per profile. The supplied credit(draft, amount) must
    change only the supplied draft and return True. Never make an external
    grant or start a second transaction from this callback.
    """
    def __init__(self, profile, credit):
        self.profile = profile
        self.credit = credit

    def known(self, role):
        return role in self.profile.roles()

    def paid(self, role, key):
        view = self.profile.read(role)
        if view.claimed("loot", key):
            value = view.system("loot").get(key)
            return value if type(value) is int else 0
        return None

    def award(self, role, key, amount):
        if type(amount) is not int or amount <= 0:
            raise ValueError("Expected positive Team XP")

        def grant(draft):
            if self.credit(draft, amount) is not True:
                return False
            draft.system("loot")[key] = amount
            return True

        return self.profile.apply_once(role, "loot", key, grant)
