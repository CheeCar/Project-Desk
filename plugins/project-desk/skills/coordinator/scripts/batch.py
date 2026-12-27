"""Previewed, owner-scoped batches. A durable reservation precedes any native launch."""
from desk_catalog import native as _local_text
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import shlex
import sqlite3

import intake
import ledger
import live
import model_defaults
import workflow


# A preview is usable only in the panel process that generated it.
_KEY = secrets.token_bytes(32)
_MODEL_PAUSED = _local_text('batch.labels')


def _digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _owner(db, owner):
    ledger.check_root(db)
    if not owner or owner != ledger.meta(db, "coordinator"):
        raise ValueError(_local_text('batch.owner'))
    if os.getenv("CODEX_THREAD_ID"):
        ledger.require_lead(db)


def _exists(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_batches'").fetchone()


def _ensure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS desk_batches (
        id INTEGER PRIMARY KEY, owner TEXT NOT NULL, cap INTEGER NOT NULL, mode TEXT NOT NULL,
        fingerprint TEXT NOT NULL UNIQUE, context TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS desk_batch_items (
        task INTEGER PRIMARY KEY REFERENCES tasks(id), batch INTEGER NOT NULL REFERENCES desk_batches(id),
        key TEXT NOT NULL, revision INTEGER NOT NULL, spec TEXT NOT NULL, prompt TEXT NOT NULL,
        state TEXT NOT NULL DEFAULT 'queued', note TEXT NOT NULL DEFAULT '')""")
    db.execute("CREATE INDEX IF NOT EXISTS desk_batch_group ON desk_batch_items(batch,task)")


def _text(value, limit, label):
    if (not isinstance(value, str) or not value.strip() or len(value) > limit
            or any(0xd800 <= ord(c) <= 0xdfff or (ord(c) < 32 and c not in "\t\n\r") for c in value)):
        raise ValueError(_local_text('batch.text').format(label, limit))
    return value.strip()


def _prompt(item, files, goal):
    def quote(value):
        return json.dumps(value, ensure_ascii=False)

    scope = quote(item["paths"]) if item["paths"] else _local_text('batch.prompt')
    lines = [
        _local_text('batch.prompt_2').format(item['key']),
        _local_text('batch.prompt_4') + quote(item["title"]),
        _local_text('batch.prompt_5') + quote(item["acceptance"]),
        _local_text('batch.prompt_6') + quote(item["depends"]),
        _local_text('batch.prompt_3'),
        _local_text('batch.prompt_7') + scope,
    ]
    if goal:
        lines.append(_local_text('batch.prompt_11') + quote(goal))
    if files:
        desk = shlex.quote(str(Path(__file__).resolve().with_name("desk.py")))
        first = next(iter(files.values()))[0]
        lines.extend([
            _local_text('batch.prompt_13') + quote(files),
            _local_text('batch.prompt_12').format(desk, first)
        ])
    lines.extend([
        _local_text('batch.prompt_8'),
        _local_text('batch.prompt_9')
    ])
    text = "\n".join(lines)
    if len(text) > 4000:
        raise ValueError(_local_text('batch.prompt_10'))
    return text


def _overlaps(left, right):
    return any(x == y or x.startswith(y + "/") or y.startswith(x + "/")
               for x in map(workflow._key, left) for y in map(workflow._key, right))


def _context(db):
    data = intake.summary(db)
    files = {row["path"]:[row["id"], row["mode"]] for row in data.get("files", [])}
    if files:
        intake.verify(db, list(files))
    goal = " ".join(data.get("goal", "").split())
    if intake.sensitive_text(goal):
        goal = _local_text('batch.context')
    if len(goal) > 120:
        goal = goal[:120] + "…"
    return _digest([data, ledger.meta(db, "intake-generation")]), files, goal


def authorize_material(db, task_number):
    """The caller checks the reader's identity and reads in this same transaction."""
    ledger.check_root(db)
    if not db.in_transaction or type(task_number) is not int or not _exists(db):
        raise ValueError(_local_text('batch.authorize_material'))
    current = db.execute("""SELECT b.context FROM desk_batches b
        JOIN desk_batch_items i ON i.batch=b.id WHERE i.task=? AND i.state='started'
        AND b.owner=?""", (task_number, ledger.meta(db, "coordinator"))).fetchone()
    if not current or current["context"] != _context(db)[0]:
        raise ValueError(_local_text('batch.authorize_material_2'))
    return True


def _capacity_note(full, working, limit):
    # A batch also limits unfinished work in the project, including tasks
    # without a live turn. It cannot enlarge the shared execution limit.
    if full:
        return _local_text('batch.capacity_note')
    if working >= limit:
        return _local_text('batch.capacity_note_2')
    return ""


def preview(db, req):
    owner = ledger.meta(db, "coordinator")
    _owner(db, owner)
    items, limit = req.get("items"), req.get("limit")
    if type(limit) is not int or not 1 <= limit <= 3:
        raise ValueError(_local_text('batch.preview'))
    if not isinstance(items, list) or not 1 <= len(items) <= 12:
        raise ValueError(_local_text('batch.preview_2'))
    context, files, goal = _context(db)
    plans = workflow.summary(db)
    tasks = ledger.rows(db, ledger.TASKS + " ORDER BY t.id")
    working = [t["id"] for t in tasks if t["state"] == "working"]
    writers = [(n, p) for n in working for p in plans[str(n)]["paths"]] + workflow.reserved_paths(db)
    import operations
    full = operations.capacity(db, owner).full
    seen, warnings = {}, []
    for raw in items:
        if not isinstance(raw, dict) or set(raw) - {"key", "title", "acceptance", "paths", "depends"}:
            raise ValueError(_local_text('batch.preview_4'))
        key, deps, paths = raw.get("key"), raw.get("depends", []), raw.get("paths", [])
        if not isinstance(key, str) or not re.fullmatch(r"[\w-]{1,32}", key) or key in seen:
            raise ValueError(_local_text('batch.preview_5'))
        if (not isinstance(deps, list) or any(not isinstance(k, str) or k not in seen for k in deps)
                or len(set(deps)) != len(deps)):
            raise ValueError(_local_text('batch.preview_6'))
        if not isinstance(paths, list) or len(paths) > 16:
            raise ValueError(_local_text('batch.preview_7'))
        unique = {}
        for path in paths:
            if not isinstance(path, str) or len(path) > 512 or any(0xd800 <= ord(c) <= 0xdfff for c in path):
                raise ValueError(_local_text('batch.preview_10'))
            normal = workflow._path(path)
            unique.setdefault(workflow._key(normal), normal)
        paths = sorted(unique.values())
        if _overlaps(paths, files):
            raise ValueError(_local_text('batch.preview_8'))
        item = dict(key=key, title=_text(raw.get("title"), 120, _local_text('batch.preview_11')),
                    acceptance=_text(raw.get("acceptance"), 1000, _local_text('batch.preview_12')),
                    paths=paths, depends=deps)
        item["prompt"] = _prompt(item, files, goal)
        blocked = [_local_text('batch.preview_3').format(k) for k in deps]
        note = _capacity_note(full,len(working),limit)
        if note:
            blocked.append(note)
        for number in sorted({n for n, path in writers if _overlaps(paths, [path])}):
            blocked.append(_local_text('batch.preview_9').format(number))
        for previous in seen.values():
            if _overlaps(paths, previous["paths"]):
                warnings.append(_local_text('batch.preview_13').format(key, previous['key']))
        item["blocked"] = blocked
        seen[key] = item
    result = dict(items=list(seen.values()), warnings=warnings, workerDefault=model_defaults.read(db)["worker"])
    digest = _digest([ledger.meta(db, "root"), owner, context, tasks, plans, limit, result])
    result["fingerprint"] = hmac.digest(_KEY, digest.encode(), "sha256").hex()
    return result


def _spec(task, plan, prompt):
    return _digest([task["title"], task["acceptance"], plan["depends"], plan["paths"], prompt])


def create(db, req, owner):
    _owner(db, owner)
    mode = req.get("launch")
    if not db.in_transaction or mode not in ("save", "first", "all"):
        raise ValueError(_local_text('batch.create'))
    proposal = preview(db, req)
    fingerprint = proposal["fingerprint"]
    if fingerprint != req.get("fingerprint"):
        raise ValueError(_local_text('batch.create_2'))
    _ensure(db)
    if db.execute("SELECT 1 FROM desk_batches WHERE fingerprint=?", (fingerprint,)).fetchone():
        raise ValueError(_local_text('batch.create_3'))
    batch = db.execute("""INSERT INTO desk_batches(owner,cap,mode,fingerprint,context)
                       VALUES(?,?,?,?,?)""", (owner, req["limit"], mode, fingerprint, _context(db)[0])).lastrowid
    tasks = {}
    for item in proposal["items"]:
        number = ledger.add(db, item["title"], item["acceptance"])
        tasks[item["key"]] = number
        plan = workflow.configure(db, number, [tasks[k] for k in item["depends"]], item["paths"])
        task = ledger.get_task(db, number)
        db.execute("""INSERT INTO desk_batch_items(task,batch,key,revision,spec,prompt)
                   VALUES(?,?,?,?,?,?)""", (number, batch, item["key"], task["revision"],
                                           _spec(task, plan, item["prompt"]), item["prompt"]))
    return dict(id=batch, tasks=list(tasks.values()))


def _groups(db, owner, active_only=False):
    sql = "SELECT * FROM desk_batches WHERE owner=?"
    if active_only:
        sql += " AND mode IN ('first','all')"
    groups = db.execute(sql + " ORDER BY id", (owner,)).fetchall()
    if not groups:
        return []
    plans = workflow.summary(db)
    working = db.execute("SELECT count(*) FROM tasks WHERE state='working'").fetchone()[0]
    import operations
    full=operations.capacity(db,owner).full
    try:
        context = _context(db)[0]
    except (OSError, ValueError):
        context = None
    result = []
    for group in groups:
        rows = db.execute("SELECT * FROM desk_batch_items WHERE batch=? ORDER BY task", (group["id"],))
        items = []
        for row in rows:
            n, state, note = row["task"], row["state"], row["note"]
            task = ledger.get_task(db, n, include_archived=True)
            plan = plans[str(n)]
            if state in ("queued", "starting"):
                if (task["revision"] != row["revision"] or task["thread"]
                        or task["archived"] or task["state"] != "queued"
                        or _spec(task, plan, row["prompt"]) != row["spec"]):
                    state, note = "changed", _local_text('batch.groups')
                elif context != group["context"]:
                    state, note = "changed", _local_text('batch.groups_3')
                elif note == _MODEL_PAUSED and group["mode"] == "paused":
                    pass
                elif plan["blocked"]:
                    note = " · ".join(plan["blocked"])
                else:
                    note = _capacity_note(full,working,group["cap"])
            elif state == "started" and (
                    _spec(task, plan, row["prompt"]) != row["spec"]
                    or (not task["thread"] and task["state"] != "done")):
                state, note = "changed", _local_text('batch.groups_2')
            items.append(dict(task=n, key=row["key"], state=state, note=note, prompt=row["prompt"]))
        result.append(dict(id=group["id"], limit=group["cap"], mode=group["mode"], items=items))
    return result


def summary(db, owner):
    _owner(db, owner)
    return list(reversed(_groups(db, owner))) if _exists(db) else []


def check_manual(db, task):
    if _exists(db) and db.execute("""SELECT 1 FROM desk_batch_items
            WHERE task=? AND state IN ('starting','unknown')""", (task,)).fetchone():
        raise ValueError(_local_text('batch.check_manual'))


def _pause(db, group):
    db.execute("UPDATE desk_batches SET mode='paused' WHERE id=?", (group["id"],))


def pause_for_models(db, owner):
    """Pause future launches only. An in-progress reservation rechecks mode in tick."""
    _owner(db, owner)
    if _exists(db):
        db.execute("UPDATE desk_batches SET mode='paused' WHERE owner=? AND mode IN ('all','first')", (owner,))


def check_model(db, req):
    # The client echoes its preview, never a model override. Also catches a reset
    # to Codex defaults while a launch confirmation is still on screen.
    if req.get("workerDefault") != model_defaults.read(db)["worker"]:
        raise ValueError(_local_text('batch.check_model'))


def control(db, req, owner):
    _owner(db, owner)
    number, action = req.get("id"), req.get("action")
    if not db.in_transaction or type(number) is not int or action not in ("first", "all", "pause"):
        raise ValueError(_local_text('batch.control'))
    group = next((g for g in summary(db, owner) if g["id"] == number), None)
    if not group:
        raise ValueError(_local_text('batch.control_2'))
    if action == "pause":
        _pause(db, group)
        return dict(id=number, mode="paused")
    check_model(db,req)
    if any(i["state"] in ("unknown", "starting", "changed") for i in group["items"]):
        raise ValueError(_local_text('batch.control_3'))
    remaining = [i["task"] for i in group["items"] if i["state"] == "queued"]
    if not remaining:
        raise ValueError(_local_text('batch.control_4'))
    if action == "first" and group["items"][0]["state"] != "queued":
        raise ValueError(_local_text('batch.control_5'))
    db.execute("UPDATE desk_batch_items SET note='' WHERE batch=? AND state='queued' AND note=?",
               (number, _MODEL_PAUSED))
    db.execute("UPDATE desk_batches SET mode=? WHERE id=?", (action, number))
    return dict(id=number, mode=action, next=remaining[0])


_UNKNOWN = _local_text('batch.labels_2')


def suspend(db, owner):
    """Suspend persisted launch authority on service startup. Caller commits."""
    if not _exists(db):
        return
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    pause_for_models(db, owner)
    db.execute("""UPDATE desk_batch_items SET state='unknown',note=?
               WHERE state='starting' AND batch IN (SELECT id FROM desk_batches WHERE owner=?)""",
               (_UNKNOWN, owner))


def _stale(db, group):
    invalid = [i for i in group["items"] if i["state"] in ("changed", "unknown")]
    if invalid:
        _pause(db, group)
        for item in invalid:
            if item["state"] == "changed":
                db.execute("UPDATE desk_batch_items SET state='changed',note=? WHERE task=?",
                           (item["note"], item["task"]))
    return bool(invalid)


def _reserve(db, owner):
    # Serialize native launches, including the interval between the two transactions.
    if db.execute("""SELECT 1 FROM desk_batch_items i JOIN desk_batches b ON i.batch=b.id
                  WHERE b.owner=? AND i.state='starting'""", (owner,)).fetchone():
        return None
    for group in _groups(db, owner, active_only=True):
        if _stale(db, group):
            continue
        for item in group["items"]:
            if item["state"] != "queued":
                continue
            if not item["note"]:
                db.execute("UPDATE desk_batch_items SET state='starting' WHERE task=?", (item["task"],))
                return group, item["task"]
            if group["mode"] == "first":
                break  # The user selected exactly this task, not any available alternative.


def tick(db, server):
    """Start at most one eligible task. Never replay an ambiguous external call."""
    if db.in_transaction:
        raise ValueError(_local_text('batch.tick'))
    owner = server.owner
    if not _exists(db) or ledger.meta(db, "coordinator") != owner:
        return False
    with db:
        db.execute("BEGIN IMMEDIATE")
        _owner(db, owner)
        if not ledger.dispatch_allowed(db):
            return False
        reserved = _reserve(db, owner)
    if not reserved:
        return False
    group, n = reserved
    import operations
    try:
        with db:
            db.execute("BEGIN IMMEDIATE")
            _owner(db, owner)
            # Reload after committing 'starting'. A pause, edit, changed reference,
            # dependency or concurrent manual launch must veto the native call.
            current = next(g for g in _groups(db, owner) if g["id"] == group["id"])
            item = next(i for i in current["items"] if i["task"] == n)
            if (not ledger.dispatch_allowed(db) or _stale(db, current) or current["mode"] != group["mode"]
                    or item["state"] != "starting" or item["note"]):
                db.execute("UPDATE desk_batch_items SET state='queued' WHERE task=? AND state='starting'", (n,))
                return False
            task = ledger.get_task(db, n)
            try:
                workflow.check(db, n, "working")
                intake.verify(db, content=True)
            except (OSError, ValueError):
                _pause(db, current)
                db.execute("UPDATE desk_batch_items SET state='changed',\n                           note='{}' WHERE task=?".format(_local_text('batch.tick_3').replace("'", "''")), (n,))
                return False
            options={"source":"batch"} if getattr(server.chats,"managed",False) is True else {}
            try:
                result = server.chats.launch(db, owner, task, item["prompt"],**options)
            except operations.SlotBusy:
                # A capacity rejection is known to precede thread/start.
                # Keep this item eligible once the shared slot becomes free.
                db.execute("UPDATE desk_batch_items SET state='queued' WHERE task=? AND state='starting'", (n,))
                return False
            except live.DefaultUnavailable:
                # The writer has not attempted thread/start. Keep this task
                # resumable, distinct from a lost or ambiguous launch receipt.
                _pause(db, group)
                db.execute("UPDATE desk_batch_items SET state='queued',note=? WHERE task=? AND state='starting'",
                           (_MODEL_PAUSED,n))
                return False
            saved = ledger.get_task(db, n)
            if not saved["thread"] or saved["thread"] != result["thread"] or saved["state"] != "working":
                raise ValueError(_local_text('batch.tick_2'))
            db.execute("UPDATE desk_batch_items SET state='started' WHERE task=?", (n,))
            if group["mode"] == "first" or not any(i["state"] == "queued" for i in current["items"]):
                _pause(db, current)
        return True
    except (OSError, ValueError, KeyError, RuntimeError, TypeError, EOFError, sqlite3.Error):
        # The launch may already have reached Codex even if the DB transaction rolled back.
        with db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE desk_batch_items SET state='unknown',note=? WHERE task=? AND state='starting'",
                       (_UNKNOWN, n))
            _pause(db, group)
        return False
