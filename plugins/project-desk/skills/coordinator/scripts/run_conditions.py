"""Read-only evidence for an explicit local target. Never resume or redirect a turn."""
from datetime import datetime, timezone
import re

import capabilities
import conversation
from desk_catalog import native as _local_text
import gitdesk
import ledger
import operations
import settings


def _require(value):
    if not value:
        raise ValueError(_local_text("conditions.changed"))


def _receipt(db, tid, rules, context):
    row = settings.delivery(db, tid) or {}
    pending = bool(row.get("deferred") or row.get("pending") or row.get("queued") or row.get("reset"))
    if (row.get("format") != 2 or row.get("reset") or row.get("queued") is not False
            or not row.get("turn") or type(row.get("version")) is not int):
        return dict(pending=pending, version=None, rulesMatch=None, repoMatch=None, utc=None)
    stamp = row.get("utc")
    return dict(pending=pending, version=row["version"],
                rulesMatch=row.get("rules") == settings._digest([rules["version"], rules["text"]]),
                repoMatch=row.get("git") == (settings._hash(context) if context else ""),
                utc=stamp if isinstance(stamp, str) and re.fullmatch(
                    r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}", stamp) else None)


def _task(db, owner, tid, row, data):
    # A previous worker's binding must not follow an assignment to another worker.
    number = row["id"]
    binding = gitdesk.binding(db, number) if tid else None
    if binding:
        _require(binding[1] == operations.identity(tid))
    repos, stale = [], False
    for repo in data["repos"]:
        if repo["task"] != number:
            continue
        if binding and repo.get("binding") == list(binding):
            repos.append(gitdesk.slug(repo["slug"]))
        else:
            stale = True
    work = []
    for item in data["items"]:
        if item["task"] != number or item["state"] in ("closed", "merged"):
            continue
        repo = gitdesk.repo(data, item["slug"], item.get("scope", 0))
        if (binding and item.get("owner") == operations.identity(owner)
                and (item.get("link"), item.get("worker")) == binding
                and item.get("scope", 0) in (0, number) and repo
                and repo.get("id") == item.get("repoId") and type(repo.get("id")) is int
                and (not item.get("scope") or repo.get("binding") == list(binding))):
            work.append(gitdesk.slug(item["slug"]))
        else:
            stale = True
    return dict(id=number, revision=row["revision"], repos=repos, working=work, stale=stale)


def _snapshot(db, server, req, editor):
    members = server.directory.read(force=True)
    _require(members and server.owner in members)
    db.execute("BEGIN")
    try:
        server.lifecycle._admin(db, server, editor)
        tid, task = req.get("thread"), req.get("task")
        rules = settings._current(db)
        data = gitdesk.read(db)
        rows, receipt, reference = [], None, None
        if tid:
            worker = conversation.Conversations._check(db, server.owner, tid, req["revision"], members)
            _require(not worker["resolved"])
            rows = db.execute(ledger.TASKS + " WHERE t.archived=0 AND t.state!='done' AND l.worker=? ORDER BY t.id",
                              (tid,)).fetchall()
            context = gitdesk.context(db, tid)
            receipt = _receipt(db, tid, rules, context)
            reference = bool(context)
        elif task:
            row = ledger.get_task(db, task)
            _require(not row["thread"] and row["revision"] == req["revision"] and row["state"] != "done")
            rows = [row]
        view = dict(thread=tid, task=task, revision=req.get("revision"), runner="local",
                    enabled=ledger.dispatch_allowed(db) and ledger.project_state(db) == "active",
                    rules=rules["version"], settingsRevision=settings._revision(db), gitRevision=data["revision"],
                    project=[gitdesk.slug(r["slug"]) for r in data["repos"] if r["task"] == 0],
                    tasks=[_task(db, server.owner, tid, row, data) for row in rows],
                    receipt=receipt, reference=reference)
        # Keep the private comparison on this side of the API.
        proof = (ledger.meta(db, "project-revision"), getattr(members, "account_project", None),
                 ledger.meta(db, gitdesk.KEY), settings.delivery(db, tid) if tid else None, rules, view)
        return view, proof
    finally:
        db.rollback()


def inspect(db, server, req, editor):
    target = set(req) - {"op", "inspect"}
    _require(type(req.get("inspect", False)) is bool and (not target or (
        type(req.get("revision")) is int and (
            target == {"thread", "revision"} and type(req["thread"]) is str and req["thread"]
            or target == {"task", "revision"} and type(req["task"]) is int and req["task"] > 0))))
    view, proof = _snapshot(db, server, req, editor)
    if req.get("inspect"):
        # Reuse only the existing local capability summaries. Never send task
        # content to the probe or claim that a prior session loaded these tools.
        runtime = capabilities._runtime()
        view, after = _snapshot(db, server, req, editor)
        _require(after == proof)
        view["checks"] = []
        for key in ("cli", "account", "policy", "skills", "hooks", "tools"):
            level, status, detail, _ = runtime.get(key, capabilities._UNKNOWN)
            view["checks"].append(dict(id=key, level=level, status=status, detail=detail))
    view["utc"] = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    return view
