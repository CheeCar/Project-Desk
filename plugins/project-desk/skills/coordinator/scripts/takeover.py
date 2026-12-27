"""Adopt local chats without sending a turn or importing transcripts into the board."""
from desk_catalog import native as _local_text
import hashlib
from pathlib import Path
import secrets
import sqlite3
import time

import branch_chat
import lead_handoff
import ledger
import settings
import threads


STALE = _local_text('takeover.labels')
LOST = _local_text('takeover.labels_2')
ERRORS = (ValueError, OSError, RuntimeError, KeyError, TypeError, AttributeError, EOFError, sqlite3.Error)


def _key(value):
    return hashlib.sha256(value.encode()).hexdigest() if value else None


def _exists(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_takeovers'").fetchone()


def _ensure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS desk_takeovers(
        serial INTEGER PRIMARY KEY, mode TEXT NOT NULL, source TEXT, target TEXT,
        checkpoint TEXT UNIQUE, task INTEGER UNIQUE REFERENCES tasks(id), archive_state TEXT NOT NULL,
        utc TEXT DEFAULT CURRENT_TIMESTAMP)""")


def decorate(db, tasks):
    """No RPC on snapshot. Never use a stored receipt as authority for navigation."""
    if _exists(db):
        rows = dict(db.execute("SELECT task,mode FROM desk_takeovers WHERE task IS NOT NULL"))
        for task in tasks:
            if task["id"] in rows:
                task["takeover"] = rows[task["id"]]


def _admin(db, server, editor):
    if not editor:
        raise ValueError(_local_text('takeover.admin'))
    server.lifecycle._admin(db, server, editor)
    ledger.require_active(db)
    if lead_handoff.pending(db):
        raise ValueError(_local_text('takeover.admin_2'))


def _independent(db, server, tid):
    if (not isinstance(tid, str) or not threads.THREAD_ID.fullmatch(tid) or tid == server.owner
            or ledger.former_coordinator(db, tid) or ledger.was_deleted(db, tid)
            or ledger.pending_coordinator(db) == tid or server.chats.hub.active(tid)
            or tid in ledger.member_ids(db)):
        raise ValueError(STALE)
    ledger.check_handover(db, tid)


def _candidates(db, server):
    with threads.connection(experimental=True) as send:
        entries = threads._list(send, Path.cwd(), account_project=branch_chat.project(send, server))
    linked = ledger.member_ids(db)
    return {tid: entries[tid] for tid in _lookup(db, server, entries).values() if tid not in linked}


def _free(db, checkpoint):
    if checkpoint and _exists(db) and db.execute(
            "SELECT 1 FROM desk_takeovers WHERE checkpoint=?", (checkpoint,)).fetchone():
        raise ValueError(_local_text('takeover.free'))


def _result(task, mode, target, state):
    return dict(id=task, mode=mode, thread=target, archiveState=state)


def _lookup(db, server, members):
    return {_key(tid): tid for tid in members if tid != server.owner and not ledger.was_deleted(db, tid)
            and not ledger.former_coordinator(db, tid) and tid != ledger.pending_coordinator(db)}


def _history(db, server):
    if not _exists(db):
        return dict(items=[])
    rows = db.execute("""SELECT r.*, t.title, l.worker FROM desk_takeovers r
        LEFT JOIN tasks t ON t.id=r.task LEFT JOIN task_links l ON l.task=t.id AND l.ended IS NULL
        ORDER BY r.serial DESC""").fetchall()
    visible, archived = {}, {}
    if any(row["source"] for row in rows):
        try:
            with threads.connection(experimental=True) as send:
                project = branch_chat.project(send, server)
                visible = _lookup(db, server, threads._list(send, Path.cwd(), account_project=project))
                if any(row["archive_state"] in ("archived", "unconfirmed") for row in rows):
                    archived = _lookup(db, server, threads._list(send, Path.cwd(), archived=True, account_project=project))
        except ValueError:
            pass  # Still show board tasks, without guessing a source or enabling restoration.
    items = []
    for row in rows:
        source = visible.get(row["source"])
        tid = visible.get(row["target"])
        state = row["archive_state"]
        if source and state == "archived":
            state = "restored"
        can_restore = (state in ("archived", "unconfirmed") and not source and row["source"] in archived)
        if can_restore:
            state = "archived"
        items.append(dict(id=row["task"], title=row["title"] or _local_text('takeover.history'), mode=row["mode"],
                          source=source, thread=tid if tid and tid == row["worker"] else None,
                          archiveState=state, canRestore=can_restore, utc=row["utc"],
                          uncertain=row["task"] is None or state == "unconfirmed"))
    return dict(items=items)


def _restore(db, server, req):
    number = req.get("id")
    if (set(req) != {"op", "id"} or type(number) is not int or not 0 < number < 2**63
            or not _exists(db)):
        raise ValueError(_local_text('takeover.restore'))
    db.execute("BEGIN IMMEDIATE")
    _admin(db, server, True)
    record = db.execute("""SELECT source FROM desk_takeovers WHERE task=? AND mode='fork'
        AND archive_state IN ('archived','unconfirmed')""", (number,)).fetchone()
    if not record:
        raise ValueError(_local_text('takeover.restore_2'))
    with threads.connection(experimental=True) as send:
        archived = threads._list(send, Path.cwd(), archived=True, account_project=branch_chat.project(send, server))
        tid = _lookup(db, server, archived).get(record["source"])
        if not tid:
            raise ValueError(_local_text('takeover.restore_3'))
        _independent(db, server, tid)
        source = branch_chat.inspect(send, server, tid, archived=True)
        try:
            branch_chat.restore(send, server, tid, source)
        finally:
            server.directory.invalidate()
    db.execute("UPDATE desk_takeovers SET archive_state='restored' WHERE task=?", (number,))
    return {"ok": True}


class Manager:
    """Preview tickets are one-use. The admission lock serializes writes on this service."""
    def __init__(self):
        self.pending = {}

    def process(self, db, server, req, editor):
        _admin(db, server, editor)
        op = req["op"]
        if op == "takeover-candidates":
            return _candidates(db, server)
        if op == "takeover-history":
            return _history(db, server)
        if op == "takeover-restore":
            return _restore(db, server, req)
        now = time.monotonic()
        self.pending = {key: plan for key, plan in self.pending.items() if plan["until"] > now}
        if op == "takeover-preview":
            return self.preview(db, server, req)
        if op != "takeover-apply" or set(req) != {"op", "ticket"} or not isinstance(req["ticket"], str):
            raise ValueError(_local_text('takeover.process'))
        plan = self.pending.pop(req["ticket"], None)
        if not plan:
            raise ValueError(_local_text('takeover.process_2'))
        return self.apply(db, server, plan)

    def preview(self, db, server, req):
        if (set(req) != {"op", "thread", "mode", "title", "acceptance", "archive"}
                or req["mode"] not in ("link", "fork", "summary") or type(req["archive"]) is not bool
                or req["archive"] and req["mode"] != "fork"):
            raise ValueError(_local_text('takeover.preview'))
        mode, tid = req["mode"], req["thread"]
        plan = dict(mode=mode, thread=tid, archive=req["archive"], title=settings._text(req["title"], 120).strip(),
                    acceptance=settings._text(req["acceptance"], 2000).strip(), source=None)
        checkpoint = None
        if mode == "summary":
            if tid is not None:
                raise ValueError(_local_text('takeover.preview_2'))
        else:
            _independent(db, server, tid)
            with threads.connection(experimental=True) as send:
                source = branch_chat.inspect(send, server, tid)
            if mode == "fork":
                if not source["hasHistory"] or not source["lastTurn"]:
                    raise ValueError(_local_text('takeover.preview_3'))
                checkpoint = _key(tid + "/" + source["lastTurn"])
                _free(db, checkpoint)
            plan["source"] = source
        ticket = secrets.token_urlsafe(24)
        if len(self.pending) >= 64:
            self.pending.pop(next(iter(self.pending)))
        self.pending[ticket] = dict(plan, checkpoint=checkpoint, until=time.monotonic()+180,
                                    revision=ledger.meta(db, "project-revision"))
        if plan["source"]:
            plan["source"] = {k: plan["source"][k] for k in ("label","model","provider","updated","hasHistory")}
        return dict(plan, ticket=ticket)

    def apply(self, db, server, plan):
        mode, tid, source = plan["mode"], plan["thread"], plan["source"]
        def guard():
            _admin(db, server, True)
            if ledger.meta(db, "project-revision") != plan["revision"]:
                raise ValueError(STALE)
            if tid:
                _independent(db, server, tid)

        db.execute("BEGIN IMMEDIATE")
        guard()
        _ensure(db)
        if mode == "summary":
            return self.save(db, plan, None, {})
        with threads.connection(experimental=True) as send:
            if mode == "link":
                if branch_chat.inspect(send, server, tid)["stamp"] != source["stamp"]:
                    raise ValueError(STALE)
                return self.save(db, plan, tid, {tid:source["label"]})
            _free(db, plan["checkpoint"])
            reservation = None
            def reserve():
                nonlocal reservation
                # Commit before the first native side effect. A crash can never silently replay it.
                reservation = db.execute("""INSERT INTO desk_takeovers(mode,source,checkpoint,archive_state)
                        VALUES ('fork',?,?,'none')""", (_key(tid), plan["checkpoint"])).lastrowid
                db.commit()
            try:
                target = branch_chat.fork(send, server, tid, source, plan["title"], before_fork=reserve)
                if not reservation or target == tid:
                    raise ValueError(LOST)
                db.execute("BEGIN IMMEDIATE")
                guard()
                project = branch_chat.project(send, server)
                _independent(db, server, target)
                if db.execute("SELECT 1 FROM workers WHERE id=?", (target,)).fetchone():
                    raise ValueError(LOST)
                verified = threads._list(send, Path.cwd(), only=target, account_project=project)
                result = self.save(db, plan, target, verified, reservation)
                db.commit()
            except ERRORS as exc:
                if reservation is None:
                    raise
                raise ValueError(LOST) from exc
            finally:
                server.directory.invalidate()
        if plan["archive"]:
            # If this second step fails the verified copy and task must remain usable.
            try:
                db.execute("BEGIN IMMEDIATE")
                guard()
                with threads.connection(experimental=True) as send:
                    target_info = branch_chat.inspect(send, server, target)
                    if target_info.get("forkedFrom") != tid or target_info["lastTurn"] != source["lastTurn"]:
                        raise ValueError(STALE)
                    if ledger.get_task(db, result["id"])["thread"] != target:
                        raise ValueError(STALE)
                    branch_chat.archive(send, server, tid, source)
                db.execute("UPDATE desk_takeovers SET archive_state='archived' WHERE serial=?", (reservation,))
                db.commit()
                result["archiveState"] = "archived"
            except ERRORS:
                db.rollback()
            finally:
                server.directory.invalidate()
        return result

    @staticmethod
    def save(db, plan, target, verified, reservation=None):
        task = ledger.add(db, plan["title"], plan["acceptance"])
        if target:
            ledger.bind(db, task, target, plan["title"], verified)
        state = "unconfirmed" if plan["archive"] else "none"
        if reservation:
            db.execute("""UPDATE desk_takeovers SET task=?,target=?,archive_state=? WHERE serial=?""",
                       (task, _key(target), state, reservation))
        else:
            db.execute("""INSERT INTO desk_takeovers(mode,source,target,task,archive_state)
                       VALUES (?,?,?,?,?)""", (plan["mode"], _key(plan["thread"]), _key(target), task, state))
        return _result(task, plan["mode"], target, state)
