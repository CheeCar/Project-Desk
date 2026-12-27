"""Opt-in placement of a worker in a server section and a desktop section.

The board remains authoritative. Commit a pending marker with each local change;
never hold a SQLite transaction while contacting the app server. A retry reads
service placement before deciding whether a move is still needed. The desktop
has a separate directory. Only a host readback can confirm that placement.
"""
from desk_catalog import native as _local_text
from contextlib import contextmanager, nullcontext
import fcntl
import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3
import stat
import time

import ledger
import threads

LINK = "sidebar-link"
DESKTOP_LINK = "sidebar-state/desktop-link"
DESKTOP = ("desktop", "checking")
OUTSTANDING = ("pending", "conflict", *DESKTOP)
OPS = (*ledger.WORKER_OPS, "sidebar-retry")


class Conflict(ValueError):
    """Evidence has changed; the user's current placement takes precedence."""


@contextmanager
def _exclusive():
    # Serialize CLI and panel requests, including the gap between commit and receipt.
    fd = os.open(ledger.FOLDER / "sidebar.lock", os.O_RDWR | os.O_CREAT |
                 os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise ValueError(_local_text('sidebar.exclusive'))
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError(_local_text('sidebar.exclusive_2')) from None
        yield
    finally:
        os.close(fd)


def _section(rpc, name):
    if name.strip().casefold() in ("pinned", _local_text('sidebar.section_4')) or not name.strip():
        raise Conflict(_local_text('sidebar.section'))
    ids = []
    cursor = None
    for i in range(2, 102):
        page = rpc("threadSection/list", dict(limit=100, cursor=cursor), i)
        ids.extend(s["id"] for s in page["data"] if s["name"] == name)
        cursor = page.get("nextCursor")
        if not cursor:
            break
    else:
        raise ValueError(_local_text('sidebar.section_2'))
    if len(ids) != 1 or not threads.THREAD_ID.fullmatch(ids[0]):
        raise Conflict(_local_text('sidebar.section_3'))
    return ids[0]


def _placement(rpc, tid, link, number):
    owner = link["owner"]
    page = rpc("thread/list", dict(cwd=str(Path.cwd()), limit=2,
        includedThreadIds=[owner, tid], currentAccountOnly=True, archived=False,
        modelProviders=[], sourceKinds=["cli", "vscode", "appServer"],
        useStateDbOnly=True), number)
    rows = {row["id"]: row for row in page["data"]}
    if (page.get("nextCursor") or set(rows) != {owner, tid} or len(page["data"]) != 2
            or owner == tid or not threads.THREAD_ID.fullmatch(tid)):
        raise Conflict(_local_text('sidebar.placement'))
    for row in rows.values():
        if (row["cwd"] != str(Path.cwd()) or row.get("archived") or row.get("ephemeral")
                or not threads.independent(row) or not row.get("source") or "projectId" not in row
                or (row["projectId"] is not None and
                    (not isinstance(row["projectId"], str) or not row["projectId"].strip()))
                or row.get("projectId") != rows[owner].get("projectId")):
            raise Conflict(_local_text('sidebar.placement_3'))
    worker = rows[tid]
    selected = worker["section"]
    if (worker.get("pinned", False) is not False or worker.get("isPinned", False) is not False
            or (selected is not None and (selected["id"] != link["id"]
                or selected.get("name", link["name"]) != link["name"]))):
        raise Conflict(_local_text('sidebar.placement_2'))
    status = worker["status"]
    if status["type"] not in ("idle", "notLoaded") or status.get("activeFlags"):
        raise ValueError(_local_text('sidebar.apply_4'))
    return selected is not None, worker["projectId"]


def _idle(rpc, tid):
    queue = rpc("thread/queue/list", dict(threadId=tid, limit=1), 105)
    if queue.get("threadId", tid) != tid or queue["data"] != [] or queue.get("nextCursor"):
        raise ValueError(_local_text('sidebar.apply_4'))


def _admin(db):
    ledger.check_root(db)
    ledger.require_lead(db)
    ledger.require_active(db)


def _available(db, tid):
    _admin(db)
    ledger.check_handover(db, tid)
    ledger.check_unsettled(db, tid)
    if ledger.pending_coordinator(db):
        raise Conflict(_local_text('sidebar.current'))


def configure(db, name):
    """Bind once by unique name, pin the server ID and never create a section."""
    _admin(db)
    with _exclusive():
        if name is not None:
            with threads.connection(experimental=True) as rpc:
                sid = _section(rpc, name)
        db.execute("BEGIN IMMEDIATE")
        _admin(db)
        guard_moves(db)
        if name is None:
            db.execute("DELETE FROM desk_meta WHERE name=?", (LINK,))
        else:
            value = json.dumps(dict(id=sid, name=name, owner=ledger.actor()))
            if ledger.meta(db, LINK) == value:
                return dict(sidebarLinked=True, name=name)
            ledger.put(db, LINK, value)
        import thread_lifecycle
        thread_lifecycle.revoke(db)
        db.execute("DELETE FROM desk_meta WHERE name LIKE 'sidebar-state/%'")
    return dict(sidebarLinked=name is not None, name=name)


def _key(tid):
    # Do not retain raw worker IDs in metadata after thread deletion.
    return "sidebar-state/" + hashlib.sha256(tid.encode("ascii")).hexdigest()


def _status(db, worker):
    stored = ledger.meta(db, _key(worker["id"]))
    if stored:
        rev, _, record = stored.partition("/")
        state, _, proof = record.partition("/")
        if rev == str(worker["revision"]):
            # Old "synced" receipts prove the service read only.
            if state == "synced":
                return "desktop"
            if state == "verified":
                return "verified" if proof and proof == _stamp(db, worker) else "desktop"
            if state in OUTSTANDING:
                return state
    return "off"


def _stamp(db, worker):
    binding = ledger.meta(db, DESKTOP_LINK)
    if not binding:
        return None
    source = [ledger.meta(db, LINK), binding, ledger.meta(db, "coordinator-tenure"),
              worker["id"], worker["revision"], bool(worker["resolved"])]
    return hashlib.sha256(json.dumps(source).encode()).hexdigest()


def guard_moves(db, tid=None):
    # A short reservation spans the desktop tool call, never a DB transaction.
    rows = db.execute("SELECT value FROM desk_meta WHERE name LIKE 'sidebar-state/%' "
                      "AND value LIKE '%/checking/%' AND (? IS NULL OR name=?)",
                      (tid, _key(tid) if tid else None))
    for (value,) in rows:
        fields = value.split("/")
        if len(fields) != 4 or not fields[2].isdigit() or int(fields[2]) > time.time():
            raise ValueError(_local_text('sidebar.exclusive_2'))


def decorate(db, data):
    linked = data["sidebarLinked"] = bool(ledger.meta(db, LINK))
    for worker in data["workers"]:
        worker["sidebar"] = _status(db, worker) if linked else "off"


def restore(current, saved):
    """Only a current, uninterrupted membership can carry a check across a restore."""
    if current is None or not ledger.meta(current, LINK):
        return
    guard_moves(current)
    binding = ledger.meta(current, DESKTOP_LINK)
    if binding:
        ledger.put(saved, DESKTOP_LINK, binding)
    previous = {w["id"]: w for w in ledger.members(current)}
    for worker in ledger.members(saved):
        tid = worker["id"]
        prior = previous.get(tid)
        state = _status(current, prior) if prior else "off"
        if prior and prior["resolved"] == worker["resolved"] and state != "off":
            # Keep the need for a check, never a grant to move or an old confirmation.
            record = "checking/0/" + secrets.token_hex(16) if state == "checking" else "pending"
            ledger.put(saved, _key(tid), f"{worker['revision']}/{record}")


def _sync(db, tid, revision, resolved, raw, rpc=None, before_move=None):
    def current():
        _available(db, tid)
        worker = ledger.worker(db, tid, {tid})
        if (ledger.meta(db, LINK) != raw or worker["revision"] != revision
                or bool(worker["resolved"]) != resolved or ledger.was_deleted(db, tid)):
            raise Conflict(_local_text('sidebar.current'))

    link = json.loads(raw)
    if link["owner"] != ledger.actor():
        raise Conflict(_local_text('sidebar.sync'))
    with (threads.connection(experimental=True) if rpc is None else nullcontext(rpc)) as rpc:
        if _section(rpc, link["name"]) != link["id"]:
            raise Conflict(_local_text('sidebar.sync_2'))
        _idle(rpc, tid)
        placed, project = _placement(rpc, tid, link, 102)
        current()
        if placed != resolved:
            if before_move:
                before_move()
                current()
            rpc("thread/section/move", dict(threadId=tid,
                sectionId=link["id"] if resolved else None), 103)
            if _placement(rpc, tid, link, 104) != (resolved, project):
                return "pending"
    return "desktop"


def change(db, tid, op, revision=None, *, editor, server=None):
    """CLI and panel entry point. Keep a single short-lived client per sync."""
    link = ledger.meta(db, LINK)

    def apply(verified, rpc=None):
        if verified is None:
            raise ValueError(_local_text('sidebar.apply'))
        db.execute("BEGIN IMMEDIATE")
        ledger.check_root(db)
        ledger.require_active(db)
        if server is None:
            ledger.require_lead(db)
        elif ledger.meta(db, "coordinator") != server.owner:
            raise ValueError(_local_text('sidebar.apply_3'))
        elif op not in ("pin", "unpin") and server.chats.hub.active(tid):
            raise ValueError(_local_text('sidebar.apply_4'))
        if ledger.meta(db, LINK) != link:
            raise ValueError(_local_text('sidebar.apply_2'))
        ledger.check_handover(db, tid)
        rev = ledger.worker(db, tid, verified)["revision"] if server is None else revision
        return edit(db, tid, verified, op, rev, editor=editor, rpc=rpc)

    if op in ("pin", "unpin") or not link:
        return apply(threads.project_threads() if server is None else server.directory.read(force=True))

    # Restrict discovery to an already linked worker. Re-read both members and
    # placement after the local commit, even on retries. No directory cache or
    # previous receipt is sufficient authority to move a thread.
    if not editor:
        raise ValueError(_local_text('sidebar.change'))
    _admin(db)
    worker = ledger.worker(db, tid, {tid})
    if server is not None and (type(revision) is not int or worker["revision"] != revision):
        raise ValueError(_local_text('sidebar.change_2'))
    with threads.connection(experimental=True) as rpc:
        result = apply(threads._list(rpc, Path.cwd(), only=tid), rpc)
        db.commit()  # Release the receipt transaction before closing the client.
        return result


def edit(db, tid, verified, op, revision, *, editor, rpc=None, before_move=None):
    """Caller owns BEGIN IMMEDIATE. External writes require an editor and owner."""
    if type(revision) is not int or op not in OPS:
        raise ValueError(_local_text('sidebar.edit'))
    raw = ledger.meta(db, LINK)
    retry = op == "sidebar-retry"
    if not raw:
        if retry:
            raise ValueError(_local_text('sidebar.edit_3'))
        ledger.edit_worker(db, tid, verified, op, revision)
        return dict(ok=True, sidebar="off")
    if op in ("pin", "unpin"):
        # Board pins do not affect Codex placement. Preserve an outstanding retry.
        with _exclusive():
            guard_moves(db, tid)
            state = _status(db, ledger.worker(db, tid, verified))
            ledger.edit_worker(db, tid, verified, op, revision)
            if state != "off":
                record = ledger.meta(db, _key(tid)).partition("/")[2]
                if state == "verified":
                    record = "verified/" + _stamp(db, ledger.worker(db, tid, verified))
                ledger.put(db, _key(tid), f"{revision+1}/{record}")
            return dict(ok=True, sidebar=state)
    if not editor:
        raise ValueError(_local_text('sidebar.edit_2'))
    _admin(db)
    ledger.check_handover(db, tid)
    worker = ledger.worker(db, tid, verified)
    if (worker["revision"] != revision or ledger.was_deleted(db, tid)
            or (not retry and bool(worker["resolved"]) == (op == "resolve-thread"))
            or (retry and _status(db, worker) not in ("pending", "conflict", "desktop"))):
        raise ValueError(_local_text('sidebar.edit'))
    with _exclusive():
        guard_moves(db, tid)
        if not retry:
            ledger.edit_worker(db, tid, verified, op, revision)
            revision += 1
        resolved = bool(worker["resolved"]) if retry else op == "resolve-thread"
        ledger.put(db, _key(tid), f"{revision}/pending")
        db.commit()
        try:
            state = _sync(db, tid, revision, resolved, raw, rpc, before_move)
        except Conflict:
            state = "conflict"
        except (ValueError, KeyError, TypeError, AttributeError, OSError, EOFError, RuntimeError, sqlite3.Error):
            # No automatic replay, even when the response was lost after a move.
            state = "pending"
        db.execute("BEGIN IMMEDIATE")
        if (ledger.meta(db, LINK) != raw or ledger.meta(db, "coordinator") != ledger.actor()
                or not db.execute("SELECT 1 FROM workers WHERE id=? AND revision=?",
                                  (tid, revision)).fetchone()):
            return dict(ok=True, sidebar="conflict")
        suffix = "/" + secrets.token_hex(16) if state == "desktop" else ""
        ledger.put(db, _key(tid), f"{revision}/{state}{suffix}")
        return dict(ok=True, sidebar=state)
