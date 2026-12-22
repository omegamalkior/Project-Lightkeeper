"""Partial updates for existing, permanent completion records."""


def advance(record, changes):
    """Merge absolute counters and flags without losing newer progress.

    Only existing leaf paths may be changed. Never pass resettable counters,
    current holdings, event deltas or user-provided fields to this function.
    """
    if type(record) is not dict or type(changes) is not dict:
        raise TypeError("Expected a record and a partial mapping")
    result = record.copy()
    for key, value in changes.items():
        old = record[key]
        if type(old) is dict:
            result[key] = advance(old, value)
        elif type(old) is bool and type(value) is bool:
            result[key] = old or value
        elif type(old) is int and type(value) is int and min(old, value) >= 0:
            result[key] = max(old, value)
        else:
            raise ValueError("Expected matching flags or nonnegative counts")
    return result


def update_completion(db, role, field, changes):
    """Update a trusted completion field using the fork's transaction API.

    No fallback to character creation or unguarded whole-file writes.
    """
    if not callable(getattr(db, "transact", None)):
        raise RuntimeError("Completion updates require transactional storage")

    def apply(staged):
        avatar = staged["avatars"][role]
        current = avatar[field]
        updated = advance(current, changes)
        if updated == current:
            return False
        avatar[field] = updated
        return True

    return db.transact(apply)
