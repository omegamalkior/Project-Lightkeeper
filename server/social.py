"""Offline social state. The caller selects the acting role in a trusted local tool."""
import argparse
import json
import sqlite3
from contextlib import closing
from pathlib import Path


SCHEMA = """
CREATE TABLE IF NOT EXISTS links (
    a TEXT, b TEXT, sender TEXT NOT NULL,
    state TEXT NOT NULL CHECK(state IN ('pending','friends')),
    PRIMARY KEY(a,b), CHECK(a < b AND sender IN (a,b))
);
CREATE TABLE IF NOT EXISTS blocks (
    actor TEXT, target TEXT, PRIMARY KEY(actor,target)
);
CREATE TABLE IF NOT EXISTS clans (
    id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS members (
    player TEXT PRIMARY KEY, clan INTEGER NOT NULL REFERENCES clans ON DELETE CASCADE,
    rank TEXT NOT NULL CHECK(rank IN ('owner','deputy','member'))
);
CREATE UNIQUE INDEX IF NOT EXISTS single_owner ON members(clan) WHERE rank='owner';
CREATE TABLE IF NOT EXISTS invites (
    clan INTEGER REFERENCES clans ON DELETE CASCADE, target TEXT, sender TEXT NOT NULL,
    PRIMARY KEY(clan,target)
);
CREATE TABLE IF NOT EXISTS social_revisions (
    scope TEXT PRIMARY KEY, generation INTEGER NOT NULL
);
"""


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def role(value):
    require(isinstance(value, str) and value.isascii() and value.isdecimal()
            and len(value) <= 20 and not value.startswith("0"), "expected positive role ID")
    return value


def membership(db, actor):
    return db.execute("SELECT clan, rank FROM members WHERE player=?", (actor,)).fetchone()


def snapshot(db, actor):
    result = dict(friends=[], incoming=[], outgoing=[], blocked=[], invitations=[], clan=None)
    for a, b, sender, state in db.execute(
            "SELECT * FROM links WHERE a=? OR b=? ORDER BY a,b", (actor, actor)):
        key = "friends" if state == "friends" else ("outgoing" if sender == actor else "incoming")
        result[key].append(b if actor == a else a)
    result["blocked"] = [r[0] for r in db.execute(
        "SELECT target FROM blocks WHERE actor=? ORDER BY target", (actor,))]
    result["invitations"] = [dict(id=i, name=n, sender=s) for i, n, s in db.execute(
        "SELECT id,name,sender FROM invites JOIN clans ON clan=id WHERE target=? ORDER BY id",
        (actor,))]
    current = membership(db, actor)
    scopes = (actor, f"clan/{current[0]}" if current else None)
    result["revisions"] = dict(db.execute(
        "SELECT scope,generation FROM social_revisions WHERE scope IN (?,?)", scopes))
    if current:
        clan, rank = current
        name, = db.execute("SELECT name FROM clans WHERE id=?", (clan,)).fetchone()
        roster = dict(db.execute("SELECT player,rank FROM members WHERE clan=? ORDER BY player",
                                 (clan,)))
        result["clan"] = dict(id=clan, name=name, rank=rank, members=roster)
    return result


def allowed_pair(db, actor, target):
    return not db.execute("SELECT 1 FROM blocks WHERE (actor=? AND target=?) "
                          "OR (actor=? AND target=?)", (actor, target, target, actor)).fetchone()


def friendship(db, actor, action, target):
    pair = sorted((actor, target))
    if action == "block":
        db.execute("INSERT OR IGNORE INTO blocks VALUES (?,?)", (actor, target))
        db.execute("DELETE FROM links WHERE a=? AND b=?", pair)
        db.execute("DELETE FROM invites WHERE (sender=? AND target=?) OR (sender=? AND target=?)",
                   (actor, target, target, actor))
    elif action == "unblock":
        db.execute("DELETE FROM blocks WHERE actor=? AND target=?", (actor, target))
    elif action == "request":
        require(allowed_pair(db, actor, target), "blocked")
        require(db.execute("INSERT OR IGNORE INTO links VALUES (?,?,?,'pending')",
                           (*pair, actor)).rowcount, "already friends or pending")
    elif action == "accept":
        require(db.execute("UPDATE links SET state='friends' WHERE a=? AND b=? "
                           "AND sender=? AND state='pending'", (*pair, target)).rowcount,
                "no incoming request")
    elif action == "remove":
        require(db.execute("DELETE FROM links WHERE a=? AND b=? AND state='friends'",
                           pair).rowcount, "not friends")
    else:
        sender = target if action == "decline" else actor
        require(db.execute("DELETE FROM links WHERE a=? AND b=? AND sender=? AND state='pending'",
                           (*pair, sender)).rowcount, "no matching request")


def clan_action(db, actor, action, arg):
    current = membership(db, actor)
    if action in ("join", "reject"):
        clan = int(role(arg))
        require(clan <= 2**63 - 1, "invalid clan")
        require(db.execute("DELETE FROM invites WHERE clan=? AND target=?",
                           (clan, actor)).rowcount, "no invitation")
        if action == "reject":
            return clan
        rank = "member"
    elif action == "create":
        name = arg.strip()
        require(0 < len(name) <= 48 and name.isprintable(), "invalid clan name")
        clan = db.execute("INSERT INTO clans(name) VALUES (?)", (name,)).lastrowid
        rank = "owner"
    else:
        require(current, "not in a clan")
        clan, rank = current
        if action == "disband":
            require(rank == "owner", "owner required")
            db.execute("DELETE FROM clans WHERE id=?", (clan,))
            db.execute("DELETE FROM social_revisions WHERE scope=?", (f"clan/{clan}",))
            return None
        if action == "leave":
            require(rank != "owner", "transfer ownership or disband first")
            db.execute("DELETE FROM invites WHERE sender=?", (actor,))
            db.execute("DELETE FROM members WHERE player=?", (actor,))
            return clan
        require(rank in ("owner", "deputy"), "officer required")
        if action == "invite":
            require(not membership(db, arg) and allowed_pair(db, actor, arg), "cannot invite")
            require(db.execute("INSERT OR IGNORE INTO invites VALUES (?,?,?)",
                               (clan, arg, actor)).rowcount, "already invited")
            return clan
        if action == "revoke":
            require(db.execute("DELETE FROM invites WHERE clan=? AND target=?",
                               (clan, arg)).rowcount, "no invitation")
            return clan
        other = membership(db, arg)
        require(other and other[0] == clan, "not in this clan")
        require(rank == "owner" or (action == "kick" and other[1] == "member"),
                "insufficient rank")
        db.execute("DELETE FROM invites WHERE sender=?", (arg,))
        if action == "kick":
            db.execute("DELETE FROM members WHERE player=?", (arg,))
            return clan
        if action == "transfer":
            db.execute("UPDATE members SET rank='member' WHERE player=?", (actor,))
            db.execute("DELETE FROM invites WHERE sender=?", (actor,))
            new_rank = "owner"
        else:
            new_rank = "deputy" if action == "promote" else "member"
            require(other[1] != new_rank, "rank unchanged")
        db.execute("UPDATE members SET rank=? WHERE player=?", (new_rank, arg))
        return clan
    require(not current, "already in a clan")
    db.execute("INSERT INTO members VALUES (?,?,?)", (actor, clan, rank))
    db.execute("DELETE FROM invites WHERE target=?", (actor,))
    return clan


FRIEND = "request accept decline cancel remove block unblock".split()
CLAN = "create invite revoke join reject promote demote kick transfer leave disband".split()
NO_ARG = ("show", "leave", "disband")


def perform(path, actor, action, arg=None, *, expected_view=None):
    """When a panel supplies (role, snapshot), validate it inside the same write transaction."""
    role(actor)
    require(action in FRIEND + CLAN + ["show"], "unknown action")
    if action in NO_ARG:
        require(arg is None, "unexpected argument")
    elif action in ("create", "join", "reject"):
        require(isinstance(arg, str), "expected clan name or ID")
    else:
        require(role(arg) != actor, "cannot target yourself")
    with closing(sqlite3.connect(path)) as db:
        db.execute("PRAGMA foreign_keys=ON")
        ready = db.execute("PRAGMA user_version").fetchone()[0] == 1
        if not ready:
            db.executescript(SCHEMA)
        with db:
            db.execute("BEGIN" if action == "show" else "BEGIN IMMEDIATE")
            if not ready and action != "show":
                db.execute("PRAGMA user_version=1")
            if expected_view is not None:
                require(expected_view == (actor, snapshot(db, actor)),
                        "Social state changed. Review the updated list and try again.")
            if action == "show":
                return snapshot(db, actor)
            # A request or membership can disappear and be recreated with the
            # same IDs. Keep those changes observable across process restarts
            # without invalidating unrelated roles or clans.
            scopes = [actor]
            if action not in ("create", "join", "reject", "leave", "disband"):
                scopes.append(arg)
            if action in FRIEND:
                friendship(db, actor, action, arg)
            else:
                clan = clan_action(db, actor, action, arg)
                if clan is not None:
                    scopes.append(f"clan/{clan}")
            if db.total_changes:
                db.executemany("INSERT INTO social_revisions VALUES (?,1) "
                               "ON CONFLICT(scope) DO UPDATE SET generation=generation+1",
                               [(scope,) for scope in scopes])
            return snapshot(db, actor)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", required=True, type=Path, help="dedicated social SQLite file")
    parser.add_argument("actor", help="acting role ID")
    parser.add_argument("action", choices=FRIEND + CLAN + ["show"])
    parser.add_argument("arg", nargs="?", help="role ID, clan name (create) or clan ID (join/reject)")
    args = parser.parse_args()
    try:
        print(json.dumps(perform(args.db, args.actor, args.action, args.arg), indent=2))
    except (ValueError, sqlite3.Error) as exc:
        parser.error(str(exc))
