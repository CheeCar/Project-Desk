"""Local board identity and read-only execution evidence for manual task handoffs."""
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import sqlite3

import away
from desk_catalog import native as message
import lead_handoff
import ledger
import manual_launch
import operations
import portable

PAGE = 40
INVALID = message("device.unverified")


def site(db, owner, project):
    # The opaque reference changes with a restored board, a Coordinator
    # transfer, a different native project, or a different local workspace.
    if project is not None and (not isinstance(project, str) or not project.strip()):
        raise ValueError(INVALID)
    root = Path.cwd().stat()
    return portable._digest(["local-v1", away.scope(db, owner, True), project, root.st_dev, root.st_ino])


def directory(server):
    # Project membership comes from the current account's exact working
    # directory and project filter, never from the transfer itself.
    try:
        roster = server.directory.read(force=True)
        if (roster and server.owner in roster and getattr(roster, "account_project", ...) is not ...
                and os.access(".", os.R_OK | os.X_OK)):
            return roster
    except (ValueError, OSError, RuntimeError, TypeError, AttributeError, sqlite3.Error):
        pass
    raise ValueError(INVALID)


def identity(db, server, roster):
    server.lifecycle._admin(db, server, True)
    if lead_handoff.pending(db):
        raise ValueError(message("device.locked"))
    return site(db, server.owner, roster.account_project)


def inspection(db, server, checks):
    # A successful tool probe is not proof that any particular turn ran.
    status = {r["id"]:r["level"] for r in checks}
    local = None
    project = "unknown"
    if status.get("directory") == "ok" and status.get("cli") == "ok":
        try:
            roster = directory(server)
            local = identity(db, server, roster)
            project = "folder" if roster.account_project is None else "project"
        except (ValueError, OSError, sqlite3.Error):
            pass
    reason = None
    if ledger.project_state(db) != "active":
        reason = "paused"
    elif not ledger.dispatch_allowed(db):
        reason = "off"
    elif lead_handoff.pending(db):
        reason = "handoff"
    elif status.get("account") == "warn":
        reason = "account"
    elif status.get("policy") == "warn":
        reason = "policy"
    elif status.get("directory") == "warn":
        reason = "folder"
    if reason:
        dispatch = "restricted"
    elif not local or status.get("account") != "ok" or status.get("policy") != "ok":
        dispatch = "unknown"
    else:
        dispatch = "available"
    return dict(site=local, project=project, dispatch=dispatch, reason=reason, remote="unknown")


def _task(db, number):
    if type(number) is not int or number <= 0:
        return None
    item = db.execute("SELECT id,title,revision,archived FROM tasks WHERE id=?", (number,)).fetchone()
    return dict(item) if item else None


def _receipt(db, row, local):
    # Keep the receipt even when its task has changed. Never jump by number alone.
    linked = row["target"] == local and portable.intact(db, row)
    return dict(reference=row["package"], position=row["position"], utc=row["utc"],
                origin=row["origin"], target=row["target"],
                task=_task(db, row["task"]) if linked else None)


def _evidence(db, server, row, members, local):
    # Each row describes one submission. Only an exact owner, worker, site,
    # and turn can support a terminal result. The current task state cannot.
    tid = members.get(row["worker"])
    turn = row["turn"]
    source = "queue" if row.get("queuedStamp") is not None or row.get("queueProof") else "live"
    if row["state"] in ("queued", "withdrawn"):
        source = "queue"
    result = dict(id=row["id"], utc=row["utc"], state="unknown", route=source,
                  task=None, verified=False, thread=None, reason="identity")
    if not tid or row.get("localSite") != local:
        return result
    result.update(verified=True, thread=tid, reason="receipt")
    task = row.get("meterTask")
    if task is not None:
        if (row.get("meterBasis") not in ("single","launch") or
                not db.execute("SELECT 1 FROM task_links WHERE rowid=? AND task=? AND worker=?",
                               (row.get("meterLink"),task,tid)).fetchone()):
            return dict(result, reason="binding")
        result["task"] = _task(db, task)
        if not result["task"]:
            return dict(result, reason="binding")
    if row.get("retry") in ("uncertain", "dispatch"):
        return result
    proof = row.get("queueProof")
    if source == "queue" and (not isinstance(proof, str) or
            not re.fullmatch(r"(?:worker-mail:)?[0-9a-f]{64}:[0-9a-f]{64}", proof)):
        return result
    state = row["state"]
    if state in ("queued", "withdrawn") and turn is None:
        return dict(result, state=state, reason=None)
    if (not isinstance(turn, str) or not turn.strip() or turn == row.get("queuedStamp")
            or state not in ("running","completed","failed","interrupted")):
        return result
    if db.execute("""SELECT 1 FROM desk_activity WHERE owner=? AND worker=? AND turn=?
                       AND id<>? LIMIT 1""", (row["owner"],row["worker"],turn,row["id"])).fetchone():
        return result
    if state == "running":
        run = server.chats.hub.lookup(tid)
        if not run or run.turn != turn or not run.active:
            return result
    return dict(result, state=state, reason=None)


def records(db, server, roster, local, req):
    """No credentials, prompts, file paths or transcript data in this view."""
    if set(req) - {"op","reference","task"}:
        raise ValueError(INVALID)
    package, number = req.get("reference"), req.get("task")
    if (package is not None and not portable.code(package) or
            number is not None and (type(number) is not int or not 0 < number < 2**53)):
        raise ValueError(INVALID)
    result = dict(site=local, imports=[], attempts=[], pending=[],
                  utc=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"))
    if portable.has_receipts(db):
        where, args = (" WHERE package=?", (package,)) if package else ("", ())
        rows = db.execute("SELECT * FROM desk_task_receipts" + where + " ORDER BY id DESC LIMIT 101", args)
        result["imports"] = [_receipt(db, row, local) for row in rows]
        result["moreImports"] = len(result["imports"]) > portable.MAX_TASKS
        del result["imports"][portable.MAX_TASKS:]
    numbers = {r["task"]["id"] for r in result["imports"] if r["task"]}
    if number is not None:
        if package and number not in numbers:
            raise ValueError(message("device.changed"))
        numbers = {number}
    if package and not numbers:
        return result
    if not package and number is None:
        numbers = set()
    workers = [m for m in ledger.members(db) if m["id"] in roster]
    members = {operations.identity(m["id"]):m["id"] for m in workers}
    for item in manual_launch.issues(db, workers, verified_tasks=True):
        if not numbers or item["task"] in numbers:
            result["pending"].append(dict(task=_task(db,item["task"]), utc=item["utc"], id=item["id"]))
    if operations.present(db):
        fields = {r[1] for r in db.execute("PRAGMA table_info(desk_activity)")}
        clause = ""
        args = [operations.identity(server.owner)]
        if numbers:
            if "meterTask" not in fields:
                return result
            clause = " AND meterTask IN (" + ",".join("?" for _ in numbers) + ")"
            args.extend(numbers)
        rows = db.execute("""SELECT * FROM desk_activity WHERE owner=?
            AND source IN ('chat','thread','recovery','batch','schedule','wake')""" +
                          clause + " ORDER BY id DESC LIMIT ?", [*args, PAGE + 1]).fetchall()
        result["moreAttempts"] = len(rows)>PAGE
        result["attempts"] = [_evidence(db, server, dict(r), members, local) for r in rows[:PAGE]]
    return result
