"""Durable fences around the two non-transactional RPCs of a manual launch.

No input, transcript, name or file is stored here. Only the writer that owns an
in-flight request advances it. Restart and recovery never replay an RPC.
"""
from desk_catalog import native as _local_text
import json
from pathlib import Path
import re
import secrets
import sqlite3

import batch
import ledger
import operations
import settings
import threads

UNKNOWN = _local_text('manual_launch.labels')
INVALID = _local_text('manual_launch.labels_2')
CHECK = _local_text('manual_launch.labels_3')
OPEN = "('creating','created','sending')"
ERRORS = (ValueError, OSError, EOFError, KeyError, IndexError, AttributeError, TypeError,
          RuntimeError, sqlite3.Error)


def _exists(db):
    return db is not None and settings._exists(db, "desk_manual_launches")


def _prepare(db):
    db.execute("""CREATE TABLE IF NOT EXISTS desk_manual_launches(
        id INTEGER PRIMARY KEY AUTOINCREMENT, nonce TEXT NOT NULL UNIQUE,
        intent TEXT NOT NULL, task INTEGER, revision INTEGER, stage TEXT NOT NULL,
        worker TEXT, tail TEXT, payload TEXT, utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
    db.execute("""CREATE INDEX IF NOT EXISTS desk_manual_stage
                  ON desk_manual_launches(stage,task,worker)""")


def pending(db, *, tid=None, task=None):
    if not _exists(db):
        return False
    return bool(db.execute("""SELECT 1 FROM desk_manual_launches
        WHERE (task=? OR worker=?) AND stage IN """ + OPEN,
        (task, operations.identity(tid) if tid else None)).fetchone())


def issues(db, workers, *, verified_tasks=False):
    if not _exists(db):
        return []
    visible = {operations.identity(w["id"]): w["id"] for w in workers}
    return [dict(id=r["id"], key=r["nonce"], stage=r["stage"], tail=r["tail"] or "",
                 thread=visible.get(r["worker"]),
                 # Restore keeps the launch fence but clears its task revision.
                 task=None if verified_tasks and r["revision"] is None else r["task"], utc=r["utc"])
            for r in db.execute("SELECT * FROM desk_manual_launches WHERE stage IN " + OPEN + " ORDER BY id DESC")]


def _check(db, server, req, task):
    operations.check(db, server.owner)
    ledger.require_dispatch(db)
    if hasattr(server, "lifecycle"):
        server.lifecycle.check_board(db)
    if task is None:
        ledger.require_lead(db)
    else:
        import workflow
        current = ledger.get_task(db, task["id"])
        if (current["thread"] or current["state"] != "queued" or current["revision"] != task["revision"]):
            raise ValueError(_local_text('manual_launch.check'))
        import successor
        if successor.task_locked(db, task["id"]):
            raise ValueError(_local_text('manual_launch.check_2'))
        batch.check_manual(db, task["id"])
        workflow.check(db, task["id"], "working")
    batch.check_model(db, req)


class Receipt:
    def __init__(self, db, server, request, task, title, text):
        self.db, self.server, self.request = db, server, request
        self.task, self.title = task, title or ("Project Desk · " + secrets.token_hex(3))
        self.number = task["id"] if task is not None else None
        self.revision = task["revision"] if task is not None else None
        # Legacy task clients rely on task revision + pending task exclusion.
        self.key = request.get("key", secrets.token_urlsafe(18) if task is not None else None)
        if not isinstance(self.key, str) or not re.fullmatch("[a-zA-Z0-9_-]{16,90}", self.key):
            raise ValueError(INVALID)
        self.intent = operations.identity(json.dumps([self.number, self.revision, title, text]))
        self.stage = None

    def existing(self):
        if not _exists(self.db):
            return
        row = self.db.execute("SELECT * FROM desk_manual_launches WHERE nonce=?", (self.key,)).fetchone()
        if not row and self.number is None:
            # If the HTTP response was lost after COMMIT, even another tab
            # with a fresh key must recover the original ID first.
            row = self.db.execute("""SELECT * FROM desk_manual_launches WHERE task IS NULL
                AND intent=? AND stage='sent' ORDER BY id DESC LIMIT 1""", (self.intent,)).fetchone()
        if row:
            if row["intent"] != self.intent or row["stage"] == "reviewed":
                raise ValueError(INVALID)
            if row["stage"] not in ("sent", "seen"):
                raise ValueError(UNKNOWN)
            verified = self.server.directory.read(force=True)
            if verified and self.server.owner in verified:
                for tid in ledger.member_ids(self.db):
                    if tid in verified and operations.identity(tid) == row["worker"]:
                        ledger.worker(self.db, tid, verified)
                        return dict(thread=tid, key=row["nonce"]) if self.number is None else dict(thread=tid)
            raise ValueError(INVALID)
        # Different tabs or a reload may generate another key for the same
        # operation. An unconfirmed task also blocks edited first messages.
        if self.db.execute("""SELECT 1 FROM desk_manual_launches WHERE
                (task=? OR intent=?) AND stage IN """ + OPEN, (self.number, self.intent)).fetchone():
            raise ValueError(UNKNOWN)

    def _checkpoint(self, stage):
        db = self.db
        self.stage = stage
        db.commit()
        db.execute("BEGIN IMMEDIATE")
        _check(db, self.server, self.request, self.task)
        if not db.execute("SELECT 1 FROM desk_manual_launches WHERE nonce=? AND stage=?",
                          (self.key, stage)).fetchone():
            raise ValueError(INVALID)
        if self.server.chats.managed:
            operations.ensure(db, self.server.owner)

    def reserve(self):
        _prepare(self.db)
        self.db.execute("""INSERT INTO desk_manual_launches(nonce,intent,task,revision,stage)
                           VALUES(?,?,?,?,'creating')""",
                        (self.key, self.intent, self.number, self.revision))
        self._checkpoint("creating")

    def created(self, run):
        tid = run.tid
        if (ledger.was_deleted(self.db, tid) or ledger.former_coordinator(self.db, tid)
                or tid.lower() == (ledger.pending_coordinator(self.db) or "").lower()):
            raise ValueError(INVALID)
        self.db.execute("""UPDATE desk_manual_launches SET stage='created',worker=?,tail=?
                           WHERE nonce=? AND stage='creating'""",
                        (operations.identity(tid), tid[-6:], self.key))
        self._checkpoint("created")

    def begin(self, run, text):
        db, tid = self.db, run.tid
        prepared, scope = settings.plan_turn(db, tid, text, fresh=True, separate=True)

        def before_input():
            if self.stage != "created" or db.execute(
                    "SELECT 1 FROM workers WHERE id=? COLLATE NOCASE", (tid,)).fetchone():
                raise ValueError(INVALID)
            # Commit membership *before* input, separately from assignment and
            # delivery status. A lost turn/start reply still leaves a way back.
            ledger.register(db, tid, self.title, {tid: self.title})
            db.execute("""UPDATE desk_manual_launches SET stage='sending',payload=?
                          WHERE nonce=? AND stage='created'""", (operations.identity(text), self.key))
            self._checkpoint("sending")
            worker = ledger.worker(db, tid, {tid})
            if worker["revision"] or settings.plan_turn(db, tid, text, fresh=True, separate=True)[0] != prepared:
                raise ValueError(INVALID)

        run.before_input = before_input
        try:
            run.begin(text,context=prepared)
            if run.state not in ("failed","interrupted","lost"):
                settings.confirm(db, tid, scope, run.turn)
        finally:
            del run.before_input

    def finish(self, run):
        if not run.turn or self.db.execute("""UPDATE desk_manual_launches SET stage='sent',
                payload=NULL,tail=NULL WHERE nonce=? AND stage='sending' AND worker=?""",
                (self.key, operations.identity(run.tid))).rowcount != 1:
            raise ValueError(UNKNOWN)
        # Detect a failed final commit here, while the receipt is still in scope.
        self.db.commit()


def start(db, server, req, task, title, text):
    receipt = Receipt(db, server, req, task, title, text)
    previous = receipt.existing()
    if previous:
        return previous
    _check(db, server, req, task)
    try:
        result = server.chats.launch(db, server.owner, task, text, manual=receipt)
        if task is None:
            result["key"] = receipt.key
        return result
    except ERRORS:
        if receipt.stage is None:
            raise
        db.rollback()
        raise ValueError(UNKNOWN) from None
    finally:
        if receipt.stage:
            server.directory.invalidate()


def seen(db, request):
    """UI received the exact thread ID. A new key can start a separate chat."""
    tid, key = request.get("thread"), request.get("key")
    if (set(request) != {"op", "thread", "key"} or not isinstance(tid, str)
            or not threads.THREAD_ID.fullmatch(tid) or not isinstance(key, str)
            or not _exists(db) or db.execute("""UPDATE desk_manual_launches SET stage='seen'
                WHERE nonce=? AND worker=? AND task IS NULL AND stage IN ('sent','seen')""",
                (key, operations.identity(tid))).rowcount != 1):
        raise ValueError(INVALID)
    return {"ok": True}


def _inspect(db, server, row):
    import live
    import thread_actions
    with threads.connection(experimental=True) as rpc:
        verified = threads._list(rpc, Path.cwd())
        if server.owner not in verified:
            raise ValueError(CHECK)
        if row["stage"] != "sending":
            # The committed gate directly before turn/start was never passed.
            return None, False
        tid = next((t for t in verified if operations.identity(t) == row["worker"]), None)
        if not tid or tid == server.owner or ledger.was_deleted(db, tid):
            raise ValueError(CHECK)
        if tid not in ledger.member_ids(db):
            # A restore can remove a newer membership. Explicit acknowledgement
            # must neither open that non-member's history nor readmit it.
            return None, False
        ledger.worker(db, tid, verified)

        def checked(method, params, seq):
            reply = rpc(method, params, seq)
            if reply.get("threadId", tid) != tid:
                raise ValueError(CHECK)
            if method == "thread/turns/list":
                page = reply["data"]
                if not isinstance(page, list) or len(page) > 1 or (not page and reply.get("nextCursor")):
                    raise ValueError(CHECK)
                for turn in page:
                    ident = turn.get("id")
                    if (turn.get("threadId", tid) != tid or not isinstance(ident, str) or not ident.strip()
                            or turn.get("turnId", ident) != ident or type(turn.get("completedAt")) is not int
                            or turn["completedAt"] <= 0):
                        raise ValueError(CHECK)
            return reply

        info, stamp = thread_actions.check_idle(checked, server.chats.hub, tid, False, server.owner,
                                               project=getattr(verified,"account_project",...))
        live.check_identity(info, tid, getattr(verified, "account_project", ...))
        # A later desktop turn is never proof of this submission. Read the
        # first user message and compare only its digest to the original.
        first = checked("thread/turns/list", dict(threadId=tid, sortDirection="asc",
                    itemsView="summary", limit=1), 304)
        if first["data"] == [] and not first.get("nextCursor") and not stamp[0]:
            return tid, False
        turn, = first["data"]
        if (not stamp[0] or turn["status"] not in live.FINAL
                or (stamp[0] == turn["id"] and stamp[1:3] != [turn["status"], turn["completedAt"]])):
            raise ValueError(CHECK)
        item = next((i for i in turn["items"] if i["type"] == "userMessage"), None)
        if (not item or item.get("threadId", tid) != tid or item.get("turnId", turn["id"]) != turn["id"]
                or len(item["content"]) != 1 or item["content"][0]["type"] != "text"):
            raise ValueError(CHECK)
        if operations.identity(item["content"][0]["text"]) != row["payload"]:
            raise ValueError(CHECK)
        return tid, True


def review(db, server, request):
    n = request.get("id")
    if (set(request) != {"op", "id"} or type(n) is not int or not 0 < n < 2**63
            or not _exists(db)):
        raise ValueError(INVALID)
    row = db.execute("SELECT * FROM desk_manual_launches WHERE id=? AND stage IN " + OPEN, (n,)).fetchone()
    if not row:
        raise ValueError(INVALID)
    try:
        tid, sent = _inspect(db, server, row)
    except ERRORS:
        raise ValueError(CHECK) from None
    db.execute("""UPDATE desk_manual_launches SET stage=?,payload=NULL,tail=NULL WHERE id=?""",
               ("seen" if sent else "reviewed", n))
    if tid and tid not in ledger.member_ids(db):
        tid = None  # Restore/review can never re-admit a removed member.
    if tid and sent and row["task"] and row["revision"] is not None:
        task = ledger.get_task(db, row["task"], True)
        if (task["revision"] == row["revision"] and task["state"] == "queued"
                and not task["thread"] and not task["archived"]):
            ledger.check_handover(db, tid, task["id"])
            label = ledger.worker(db, tid, {tid})["label"]
            ledger.bind(db, task["id"], tid, label, {tid: label})
            ledger.update(db, task["id"], "review", _local_text('manual_launch.review'))
    return dict(ok=True, thread=tid)


def reconcile(current, saved):
    """A rollback may not revive old attempts or erase a newer uncertain call."""
    if not _exists(current):
        return
    _prepare(saved)
    for row in current.execute("SELECT * FROM desk_manual_launches ORDER BY id"):
        # Task numbers in another epoch no longer prove assignment authority.
        saved.execute("""INSERT INTO desk_manual_launches
            (nonce,intent,task,revision,stage,worker,tail,payload,utc)
            VALUES(?,?,?,NULL,?,?,?,?,?) ON CONFLICT(nonce) DO UPDATE SET
            revision=NULL,stage=excluded.stage,worker=excluded.worker,
            tail=excluded.tail,payload=excluded.payload""",
            (row["nonce"], row["intent"], row["task"], row["stage"], row["worker"],
             row["tail"], row["payload"], row["utc"]))
