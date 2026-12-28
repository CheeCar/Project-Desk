"""Task-free, text-only thread reviews. A submission never takes action on its contents."""
from desk_catalog import native as _local_text
import argparse
from contextlib import closing
import hashlib
import json
import re
import sqlite3
from types import SimpleNamespace
import unicodedata

import ledger
import membership
import portable
import relay
import review_batches
import threads


_FIELDS = "id,sender,state,text,reply,utc,decided"
_STALE = _local_text('reviews.labels')


def _exists(db):
    return db is not None and db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_reviews'").fetchone()


def _prepare(db):
    db.execute("""CREATE TABLE IF NOT EXISTS desk_reviews(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        sender TEXT NOT NULL REFERENCES workers(id) ON DELETE CASCADE,
        nonce TEXT NOT NULL, text TEXT NOT NULL, utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        state TEXT NOT NULL DEFAULT 'pending' CHECK(state IN ('pending','approved','returned')),
        reply TEXT NOT NULL DEFAULT '', decided TEXT, UNIQUE(sender,nonce))""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS desk_open_review
                  ON desk_reviews(sender) WHERE state='pending'""")
    columns={r[1] for r in db.execute("PRAGMA table_info(desk_reviews)")}
    if "meterActivity" not in columns:
        db.execute("ALTER TABLE desk_reviews ADD COLUMN meterActivity INTEGER")
    if "meterTurn" not in columns:
        db.execute("ALTER TABLE desk_reviews ADD COLUMN meterTurn TEXT")


def forget(db, tid, deleted):
    if not _exists(db):
        return
    if deleted:
        db.execute("DELETE FROM desk_reviews WHERE sender=? COLLATE NOCASE", (tid,))
    else:
        db.execute("UPDATE desk_reviews SET state='returned', decided=CURRENT_TIMESTAMP,\n                      reply='{}'\n                      WHERE state='pending' AND sender=? COLLATE NOCASE".format(_local_text('reviews.forget').replace("'", "''")), (tid,))


def restore(current, db):
    """Invalidate old requests and never recycle a number visible to a pre-restore client."""
    review_batches.clear(db)
    if _exists(db):
        db.execute("UPDATE desk_reviews SET state='returned', decided=CURRENT_TIMESTAMP,\n                      reply='{}' WHERE state='pending'".format(_local_text('reviews.restore').replace("'", "''")))
    if _exists(current):
        high = current.execute("SELECT seq FROM sqlite_sequence WHERE name='desk_reviews'").fetchone()
        if high:
            _prepare(db)
            if not db.execute("UPDATE sqlite_sequence SET seq=max(seq,?) WHERE name='desk_reviews'",
                              (high[0],)).rowcount:
                db.execute("INSERT INTO sqlite_sequence(name,seq) VALUES('desk_reviews',?)", (high[0],))


def _text(value, limit):
    # Apply the same plain-text boundary as the project handover form.
    try:
        value = portable._field(value, limit, multiline=True)
    except ValueError:
        raise ValueError(_local_text('reviews.text_2').format(limit)) from None
    if re.search(r"\.\.[/\\]", unicodedata.normalize("NFKC", value)):
        raise ValueError(_local_text('reviews.text'))
    return value


def _visible(db, owner, *, pending_only=False, sender=None, verified=None, approved_history=False):
    ledger.check_root(db)
    if not owner or ledger.meta(db, "coordinator") != owner or not _exists(db):
        return []
    fields = "id,sender,utc" if pending_only else _FIELDS
    args = () if not sender else (sender,)
    sql = "SELECT " + fields + " FROM desk_reviews"
    if pending_only:
        sql += " WHERE state='pending' ORDER BY id"
    else:
        sql += (" WHERE sender=?" if sender else "") + " ORDER BY id DESC"
    members = ledger.members(db)
    active = {w["id"] for w in members if not w["resolved"]}
    history = {w["id"] for w in members} if approved_history and not pending_only else set()
    if verified is not None:
        active.intersection_update(verified)
        history.intersection_update(verified)
    result = []
    for row in db.execute(sql, args):
        tid = row["sender"]
        if tid not in active and not (tid in history and row["state"]=="approved" and row["decided"]):
            continue
        if pending_only or row["state"] == "pending":
            try:
                ledger.check_handover(db, tid)
            except ValueError:
                continue
        result.append(dict(row))
    return result


def pending(db, owner):
    """Scheduler projection. The caller also verifies the live Codex directory before delivery."""
    if ledger.project_state(db) != "active" or not ledger.dispatch_allowed(db):
        return []
    return _visible(db, owner, pending_only=True)


def summary(db, owner, *, approved_history=False):
    ledger.require_lead(db)
    return _visible(db, owner, approved_history=approved_history)


def _find(db, number, who=None):
    number = relay.identifier(number)
    row = _exists(db) and db.execute(
        "SELECT " + _FIELDS + " FROM desk_reviews WHERE id=?", (number,)).fetchone()
    if not row or (who and who != row["sender"]):
        raise ValueError(_STALE)
    return dict(row)


def inspect(number, task=None):
    """Read one pending note in a restricted lead turn. Never issue a native membership proof."""
    relay.identifier(number)
    path = ledger.DB
    if path.parent.is_symlink() or path.is_symlink() or not path.is_file() or path.stat().st_nlink != 1:
        raise ValueError(_local_text('reviews.inspect'))
    with closing(sqlite3.connect(path.absolute().as_uri() + "?mode=ro", uri=True, timeout=2)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        ledger.check_root(db)
        ledger.require_lead(db)
        ledger.require_dispatch(db)
        if task is None:
            row = _exists(db) and db.execute(
                "SELECT sender,text,utc FROM desk_reviews WHERE id=? AND state='pending'", (number,)).fetchone()
        else:
            relay.identifier(task)
            row = relay.exists(db) and db.execute("""SELECT m.sender,m.text,m.utc FROM desk_messages m
                JOIN tasks t ON t.id=m.task JOIN task_links l ON l.task=t.id AND l.ended IS NULL
                WHERE m.id=? AND m.task=? AND m.recipient=? AND m.kind='submit' AND m.state='pending'
                AND t.archived=0 AND t.state='review' AND m.sender=l.worker AND m.sender=m.responsible""",
                (number, task, ledger.actor())).fetchone()
        if not row or not any(w["id"] == row["sender"] and not w["resolved"] for w in ledger.members(db)):
            raise ValueError(_STALE)
        ledger.check_handover(db, row["sender"], task)
        return dict(id=number, task=task, state="pending", text=_text(row["text"], 4000), utc=row["utc"],
                    nativeVerified=False, note=_local_text('reviews.inspect_2'))


def _write(db, verified):
    if not db.in_transaction:
        raise ValueError(_local_text('reviews.write'))
    ledger.check_root(db)
    ledger.require_dispatch(db)
    return relay.active(db, ledger.actor(), verified)


def submit(db, verified, text, key, *, batch=None):
    sender = _write(db, verified)
    if sender == ledger.meta(db, "coordinator"):
        raise ValueError(_local_text('reviews.submit'))
    ledger.check_handover(db, sender)
    if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{8,90}", key):
        raise ValueError(_local_text('reviews.submit_2'))
    text = _text(text, 4000)
    nonce = hashlib.sha256(key.encode("ascii")).hexdigest()
    _prepare(db)
    old = db.execute("SELECT id,text FROM desk_reviews WHERE sender=? AND nonce=?",
                     (sender, nonce)).fetchone()
    if old:
        if old["text"] != text:
            raise ValueError(_local_text('reviews.submit_4'))
        review_batches.bind(db, verified, batch, 'review', old['id'], sender, replay=True)
        return _find(db, old["id"])
    if db.execute("SELECT 1 FROM desk_reviews WHERE sender=? AND state='pending'", (sender,)).fetchone():
        raise ValueError(_local_text('reviews.submit_3'))
    # Capture only an unambiguous live receipt at submission. Neither an
    # earlier conversation nor the later decision is a usage receipt.
    import operations
    owner=ledger.meta(db,"coordinator")
    runs=[r for r in operations.active(db,owner) if r["worker"]==operations.identity(sender)]
    activity=turn=None
    if len(runs)==1 and runs[0]["state"]=="running" and runs[0]["source"] not in ("compact","successor"):
        activity,turn=runs[0]["id"],runs[0]["turn"]
    row = db.execute("INSERT INTO desk_reviews(sender,nonce,text,meterActivity,meterTurn) VALUES(?,?,?,?,?)",
                     (sender,nonce,text,activity,turn))
    review_batches.bind(db, verified, batch, 'review', row.lastrowid, sender)
    return _find(db, row.lastrowid)


def decide(db, verified, number, action, text):
    ledger.require_lead(db)
    _write(db, verified)
    review = _find(db, number)
    if review["state"] != "pending" or action not in ("approve", "return"):
        raise ValueError(_STALE)
    sender = review["sender"]
    if sender == ledger.actor():
        raise ValueError(_STALE)
    relay.active(db, sender, verified)
    ledger.check_handover(db, sender)
    result = db.execute("""UPDATE desk_reviews SET state=?, reply=?, decided=CURRENT_TIMESTAMP
                           WHERE id=? AND state='pending'""",
                        ("approved" if action == "approve" else "returned", _text(text, 1000), number))
    if result.rowcount != 1:
        raise ValueError(_STALE)
    if action == "approve":
        import thread_lifecycle
        thread_lifecycle.approved(db, sender, number)
    return _find(db, number)


def process(db, server, request):
    """Called after the panel has authenticated the editor. Its caller owns commit/rollback."""
    ledger.require_lead(db)
    if (set(request) != {"op", "id", "action", "text"} or request["op"] != "review-decision"
            or server.owner != ledger.actor()):
        raise ValueError(_STALE)
    verified = server.directory.read(force=True)
    db.execute("BEGIN IMMEDIATE")
    if hasattr(server, "lifecycle"):
        server.lifecycle.check_board(db)
    return decide(db, verified, request["id"], request["action"], request["text"])


def run(db, args):
    ledger.check_root(db)
    if args.command == 'batch':
        return review_batches.create(db, args)
    actor, owner = ledger.actor(), ledger.meta(db, "coordinator")
    writing = args.command in ("submit", "approve", "return")
    if writing:
        ledger.require_dispatch(db)
    if args.command in ("approve", "return"):
        ledger.require_lead(db)
    try:
        verified = threads.project_threads()
    except ValueError:
        if actor == owner:
            raise
        verified = membership.request(db, actor, SimpleNamespace(command="review"))
    with db:
        db.execute("BEGIN IMMEDIATE" if writing else "BEGIN")
        ledger.check_root(db)
        if actor != ledger.actor() or owner != ledger.meta(db, "coordinator"):
            raise ValueError(_STALE)
        relay.active(db, actor, verified)
        if args.command == "submit":
            return submit(db, verified, args.text, args.key, batch=getattr(args, 'batch', None))
        if args.command in ("approve", "return"):
            return decide(db, verified, args.id, args.command, args.text)
        sender = None if actor == owner else actor
        if args.command == "list":
            return _visible(db, owner, sender=sender, verified=verified)
        record = _find(db, args.id, sender)
        relay.active(db, record["sender"], verified)
        ledger.check_handover(db, record["sender"])
        return record


def main(argv):
    parser = argparse.ArgumentParser(prog="desk.py review")
    sub = parser.add_subparsers(dest="command", required=True)
    cmd = sub.add_parser("submit", help=_local_text('reviews.main'), allow_abbrev=False)
    cmd.add_argument("text")
    cmd.add_argument("--key", required=True, help=_local_text('reviews.main_2'))
    cmd.add_argument("--batch", metavar="REF")
    group = sub.add_parser("batch", allow_abbrev=False, help="Group explicit assignments for review reminders.")
    group.add_argument("--key", required=True)
    group.add_argument("--worker", action="append", default=[], metavar="THREAD")
    group.add_argument("--task", action="append", default=[], type=int)
    for name in ("digest", "inspect-batch"):
        sub.add_parser(name, allow_abbrev=False).add_argument("ref")
    sub.add_parser("list", help=_local_text('reviews.main_3'))
    sub.add_parser("show", help=_local_text('reviews.main_8')).add_argument("id", type=int)
    inspect_cmd = sub.add_parser("inspect", help=_local_text('reviews.main_4'), allow_abbrev=False)
    inspect_cmd.add_argument("id", type=int, help=_local_text('reviews.main_5'))
    inspect_cmd.add_argument("--task", type=int, help=_local_text('reviews.main_6'))
    for action in ("approve", "return"):
        cmd = sub.add_parser(action, help=_local_text('reviews.main_9') if action == "approve" else _local_text('reviews.main_10'))
        cmd.add_argument("id", type=int)
        cmd.add_argument("text", help=_local_text('reviews.main_7'))
    args = parser.parse_args(argv)
    try:
        if args.command in ("digest", "inspect-batch"):
            result = review_batches.inspect(args.ref, automatic=args.command == "inspect-batch")
        elif args.command == "inspect":
            result = inspect(args.id, args.task)
        else:
            with closing(ledger.connect()) as db:
                result = run(db, args)
        print(json.dumps(result, ensure_ascii=False))
    except (ValueError, sqlite3.Error, OSError, OverflowError) as exc:
        parser.error(str(exc))
