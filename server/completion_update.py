"""Partial updates for permanent completion records."""


def advance(record, changes, *, shape=None):
    """Merge absolute counters and flags without losing newer progress.

    With a trusted shape only declared paths may change. Without one all
    paths must already exist. Shape values specify types, never starting
    progress. A missing flag or count starts at False or zero. Avoid resettable
    counters, current holdings, event deltas or user-provided fields here.
    """
    if type(record) is not dict or type(changes) is not dict:
        raise TypeError("Expected a record and a partial mapping")
    result = record.copy()
    for key, value in changes.items():
        template = shape[key] if type(shape) is dict else None
        if key in record:
            old = record[key]
            if template is not None and type(template) is not type(old):
                raise ValueError("Stored completion field has the wrong type")
        elif type(template) in (bool, int, dict):
            old = type(template)()
        else:
            raise KeyError(key)
        if type(old) is dict:
            if type(value) is dict and not value:
                raise ValueError("Empty completion path")
            updated = advance(old, value, shape=template)
        elif type(old) is bool and type(value) is bool:
            updated = old or value
        elif type(old) is int and type(value) is int and min(old, value) >= 0:
            updated = max(old, value)
        else:
            raise ValueError("Expected matching flags or nonnegative counts")
        if updated != old:
            result[key] = updated
    return result


def update_completion(db, role, field, changes, *, shape=None):
    """Update a trusted completion field using the fork's transaction API.

    No fallback to character creation or unguarded whole-file writes.
    """
    if not callable(getattr(db, "transact", None)):
        raise RuntimeError("Completion updates require transactional storage")

    def apply(staged):
        avatar = staged["avatars"][role]
        current = avatar.get(field, {})
        updated = advance(current, changes, shape=shape)
        if updated == current:
            return False
        avatar[field] = updated
        return True

    return db.transact(apply)
