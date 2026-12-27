"""One optional, project-local work plan per registered worker.

context(db, tid) is the read-only adapter for a verified thread's separate
context channel. It returns None or {role, goal, next, revision}. It never
changes a message, creates tasks or authorizes execution.
"""
from desk_catalog import native as _local_text
import argparse
from contextlib import closing
import hashlib
import json
import sqlite3
from types import SimpleNamespace

import ledger
import membership
import portable
import threads


PREFIX = "thread-goal/"
LIMITS = {"role": 240, "goal": 1200, "next": 1200}
OPS = {"thread-goal-read":"show", "thread-goal-save":"set", "thread-goal-clear":"clear"}
STALE = _local_text('thread_goal.labels')
INVALID = _local_text('thread_goal.labels_2')
DENIED = _local_text('thread_goal.labels_3')
LOCKED = _local_text('thread_goal.labels_4')
EMPTY = _local_text('thread_goal.labels_5')
CORRUPT = _local_text('thread_goal.labels_6')


def _key(tid):
    if not isinstance(tid, str) or not threads.THREAD_ID.fullmatch(tid):
        raise ValueError(DENIED)
    return PREFIX + hashlib.sha256(tid.encode("ascii")).hexdigest()


def _text(name, value):
    if value == "":
        return ""
    try:
        return portable._field(value, LIMITS[name], multiline=name != "role")
    except ValueError:
        raise ValueError(INVALID) from None


def _read(db, tid):
    raw = ledger.meta(db, _key(tid))
    if raw is None:
        return dict(role="", goal="", next="", revision=0)
    try:
        record = json.loads(raw)
        if (not isinstance(record, dict) or record.keys() != set(LIMITS) | {"revision"}
                or type(record["revision"]) is not int or not 0 < record["revision"] < 2**53):
            raise ValueError
        return dict(revision=record["revision"], **{k: _text(k, record[k]) for k in LIMITS})
    except (TypeError, ValueError, RecursionError):
        raise ValueError(CORRUPT) from None


def has_goal(db, tid):
    """A badge only, for the editor's already verified roster."""
    try:
        row = _read(db, tid)
        return any(row[k] for k in LIMITS)
    except ValueError:
        return False


def context(db, tid, *, include_cleared=False):
    """No RPC or writes. Transport callers must already have verified the target."""
    try:
        ledger.check_root(db)
        owner = ledger.meta(db, "coordinator")
        if not owner or ledger.actor() not in (owner, tid) or not _writable(db, tid, ledger._linked_worker(db, tid)):
            return None
        row = _read(db, tid)
        if any(row[k] for k in LIMITS):
            return row
        # On restore delivery receipts are discarded, but the native history
        # may still contain a plan the user has since explicitly cleared.
        if include_cleared and row["revision"]:
            return {"cleared": row["revision"]}
        return None
    except (ValueError, sqlite3.Error):
        return None


def forget(db, tid):
    """For member removal in the caller's transaction. Preserve a stale-write fence."""
    key = _key(tid)
    if ledger.meta(db, key) is not None:
        if not db.in_transaction:
            db.execute("BEGIN IMMEDIATE")
        try:
            revision = _read(db, tid)["revision"]
        except ValueError:
            revision = 0
        ledger.put(db, key, json.dumps(dict(revision=revision+1, role="", goal="", next="")))


def reconcile(current, saved):
    """For staged restore after membership reconciliation. Old goals never win."""
    if not saved.in_transaction or current is saved:
        raise ValueError(DENIED)
    saved.execute("DELETE FROM desk_meta WHERE name GLOB ?", (PREFIX+"*",))
    if current is not None:
        for tid in ledger.member_ids(saved) & ledger.member_ids(current):
            if ledger.meta(current, _key(tid)) is not None:
                try:
                    row = _read(current, tid)
                except ValueError:
                    continue  # Never restore a damaged plan or block board recovery.
                ledger.put(saved, _key(tid), json.dumps(dict(row, revision=row["revision"]+1)))


def _member(db, actor, owner, tid, verified):
    ledger.check_root(db)
    if (not owner or not verified or owner not in verified or actor != ledger.actor()
            or owner != ledger.meta(db, "coordinator") or actor not in (owner, tid)):
        raise ValueError(DENIED)
    try:
        return ledger.worker(db, tid, verified)
    except ValueError:
        raise ValueError(DENIED) from None


def _writable(db, tid, worker):
    import lead_handoff
    if worker["resolved"] or lead_handoff.pending(db):
        return False
    try:
        ledger.require_dispatch(db)
        ledger.check_handover(db, tid)
    except ValueError:
        return False
    return True


def _apply(db, tid, worker, action, base, fields):
    """Caller owns BEGIN IMMEDIATE. A patch preserves all unspecified fields."""
    current = _read(db, tid)
    writable = _writable(db, tid, worker)
    if action == "show":
        return dict(current, thread=tid, editable=writable)
    if not db.in_transaction or not writable:
        raise ValueError(LOCKED)
    if type(base) is not int or base != current["revision"]:
        raise ValueError(STALE)
    if action == "clear" and not fields:
        row = dict.fromkeys(LIMITS, "")
    elif action in ("set", "progress") and fields and fields.keys() <= LIMITS.keys():
        if action == "progress" and "role" in fields:
            raise ValueError(DENIED)
        row = {k:_text(k, fields[k]) if k in fields else current[k] for k in LIMITS}
        if not any(row.values()):
            raise ValueError(EMPTY)
    else:
        raise ValueError(INVALID)
    if any(row[k] != current[k] for k in LIMITS):
        current = dict(row, revision=base+1)
        ledger.put(db, _key(tid), json.dumps(current, ensure_ascii=False))
    return dict(current, thread=tid, editable=True)


def process(db, server, req, editor):
    """HTTP access is Coordinator-only. Never use a client-supplied identity."""
    if editor is not True:
        raise ValueError(DENIED)
    server.lifecycle._admin(db, server, editor)
    action = OPS.get(req.get("op"))
    expected = {"op", "thread", "revision"}
    if action != "show":
        expected.add("base")
    if action == "set":
        expected.update(LIMITS)
    if not action or set(req) != expected or type(req["revision"]) is not int:
        raise ValueError(INVALID)
    tid = req["thread"]
    _key(tid)
    verified = server.directory.read(force=True)
    db.execute("BEGIN" if action == "show" else "BEGIN IMMEDIATE")
    server.lifecycle._admin(db, server, editor)
    worker = _member(db, server.owner, server.owner, tid, verified)
    if worker["revision"] != req["revision"]:
        raise ValueError(STALE)
    return _apply(db, tid, worker, action, req.get("base"), {k:req[k] for k in LIMITS if k in req})


def parse(argv):
    parser = argparse.ArgumentParser(prog="desk.py goal", allow_abbrev=False)
    choices = parser.add_subparsers(dest="action", required=True)
    for action, help_text in (("show",_local_text('thread_goal.parse')), ("set",_local_text('thread_goal.parse_2')),
                              ("progress",_local_text('thread_goal.parse_3')), ("clear",_local_text('thread_goal.parse_4'))):
        sub = choices.add_parser(action, help=help_text, allow_abbrev=False)
        sub.add_argument("--thread", help=_local_text('thread_goal.parse_5'))
        if action != "show":
            sub.add_argument("--base", required=True, type=int, help=_local_text('thread_goal.parse_6'))
        if action == "set":
            sub.add_argument("--role", help=_local_text('thread_goal.parse_7'))
        if action in ("set", "progress"):
            sub.add_argument("--goal", help=_local_text('thread_goal.parse_8'))
            sub.add_argument("--next", help=_local_text('thread_goal.parse_9'))
    return parser.parse_args(argv)


def run(db, args):
    import lifecycle
    ledger.check_root(db)
    actor, owner = ledger.actor(), ledger.meta(db,"coordinator")
    tid = args.thread if args.thread is not None else actor
    _key(tid)
    if tid == owner or actor not in (owner, tid):
        raise ValueError(DENIED)
    board = lifecycle._board(db)
    version = ledger._linked_worker(db, tid)["revision"]
    pending = None
    try:
        verified = threads.project_threads()
    except (threads.DirectoryConflict, threads.ReplyMismatch):
        raise
    except ValueError:
        if actor == owner:
            raise
        if args.action == "show":
            pending = membership.queued_read(db, owner, tid)
        verified = membership.request(db, actor, SimpleNamespace(command="goal", action=args.action))
    db.execute("BEGIN" if args.action == "show" else "BEGIN IMMEDIATE")
    worker = _member(db, actor, owner, tid, verified)
    if board != lifecycle._board(db) or version != worker["revision"]:
        raise ValueError(STALE)
    fields = {k:vars(args)[k] for k in LIMITS if vars(args).get(k) is not None}
    if isinstance(verified, membership.QueuedGoalRead):
        if (actor != tid or args.action != "show" or not _writable(db,tid,worker)
                or set(verified) != {owner, tid} or not pending or pending != membership.queued_read(db, owner, tid)):
            raise ValueError(DENIED)
        return dict(_read(db,tid), thread=tid, editable=False)
    return _apply(db, tid, worker, args.action, getattr(args,"base",None), fields)


def main(argv):
    args = parse(argv)
    try:
        with closing(ledger.connect()) as db, db:
            result = run(db, args)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, OSError, OverflowError, sqlite3.Error) as exc:
        raise SystemExit(str(exc)) from None
