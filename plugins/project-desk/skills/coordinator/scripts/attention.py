"""Current project decisions and blockers, derived without polling or making changes."""
from desk_catalog import native as _local_text

import os
from datetime import datetime, timezone

import gitdesk
import ledger


def _exists(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()


def _mail(messages, owner, workers, tasks, add):
    """A receipt is not a decision. Route an open decision only to its recipient."""
    represented = set()
    for message in messages:
        task = tasks.get(message["task"])
        if not task or task.get("thread") not in workers:
            continue
        sender, target = message["sender"], message["recipient"]
        kind, state = message["kind"], message["state"]
        if kind == "handoff":
            if (state != "pending" or sender not in (owner, task["thread"])
                    or target not in workers or target == task["thread"]):
                continue
            thread = target
        else:
            if (state not in ("pending", "read") or target != owner or sender != task["thread"]
                    or kind not in ("ask", "block", "submit")):
                continue
            if kind == "submit":
                if task["state"] != "review":
                    continue
                kind = "review"
                represented.add(task["id"])
            elif kind == "block":
                if task["state"] != "waiting":
                    continue
                represented.add(task["id"])
            thread = sender
        group = "review" if kind in ("handoff", "review") else "action"
        add(group, kind, "mail", message["id"], task=task, thread=thread,
            message=message["id"], utc=message["utc"])
    return represented


def _private(db, owner, data, tasks, add):
    """Only the paired Coordinator may see suggestions, transfer cases and PRs."""
    available = {w["id"] for w in data["workers"] if w["id"] != owner and not w["resolved"]
                 and not (w.get("unavailable") or w.get("nativeArchived") or w.get("transferring"))}
    for review in data.get("reviews", []):
        if review["state"] == "pending" and review["sender"] in available:
            add("review", "thread-review", "review", review["id"], thread=review["sender"],
                message=review["id"], utc=review["utc"])
    pending = data["settings"].get("pending")
    if pending:
        utc = None
        if _exists(db, "desk_proposals"):
            utc = db.execute("SELECT max(utc) FROM desk_proposals WHERE status='pending'").fetchone()[0]
        add("review", "proposal", "settings", count=pending, utc=utc)
    memory_pending = data["settings"].get("memoryPending")
    if memory_pending:
        utc = db.execute("SELECT max(utc) FROM desk_memory_proposals").fetchone()[0]
        add("review", "memory", "settings", count=memory_pending, utc=utc)
    if _exists(db, "desk_lead_review"):
        row = db.execute("SELECT utc FROM desk_lead_review WHERE singleton=1 AND source=?", (owner,)).fetchone()
        if row:
            add("review", "coordinator", "handoff", utc=row[0])
    for case in data.get("successors", []):
        task = tasks.get(case["id"])
        if task and case["state"] in ("pending", "unknown"):
            add("review", "successor", "handoff", case["serial"], task=task,
                thread=case["source"], utc=case["utc"])
    # The public PR list omits the assignment proof. Recheck it locally so a
    # branch from an old assignment cannot follow the task to its new owner.
    states = {"review": "pr", "waiting": "pr-failed", "landing": "merge"}
    github = gitdesk.read(db)
    for item in github["items"]:
        task = tasks.get(item["task"])
        kind = states.get(item["state"])
        if item["busy"] or not task or not task.get("thread"):
            continue
        try:
            gitdesk.ensure_bound(db, owner, item)
            kind = gitdesk.recovery_kind(github, item) or kind
        except ValueError:
            continue
        if kind:
            group = "recovery" if kind in ("pr-failed", "git-receipt", "repo-access") else "review"
            add(group, kind, "github", task["id"], task=task, thread=task["thread"], utc=item.get("issueUtc"))


def summary(db, server, data):
    """Use the validated Overview snapshot as the sole source of display names and links."""
    ledger.check_root(db)
    owner = server.owner
    if not owner or ledger.meta(db, "coordinator") != owner or data.get("coordinator") != owner:
        raise ValueError(_local_text('attention.summary'))
    editor = data.get("settings", {}).get("canEdit") and os.getenv("CODEX_THREAD_ID") == owner
    workers = {w["id"]: w for w in data["workers"] if w["id"] != owner and not w["resolved"]}
    tasks = {t["id"]: t for t in data["tasks"] if not t["archived"] and t["state"] != "done"}
    items = []

    def add(group, kind, source, ref=None, *, task=None, thread=None, job=None, message=None,
            utc=None, count=1):
        if thread not in workers:
            thread = None
        title = task["title"] if task else workers.get(thread, {}).get("label")
        key = kind if ref is None else f"{kind}/{source}/{ref}"
        items.append(dict(key=key, group=group, kind=kind, source=source, count=count,
                          title=title or None, thread=thread, task=task["id"] if task else None,
                          job=job, message=message, utc=utc or None))

    for tid, worker in workers.items():
        live = worker.get("live") or {}
        if live.get("active") and live.get("pending"):
            utc = None
            if live.get("updated") is not None:
                utc = datetime.fromtimestamp(live["updated"], timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
            add("action", "approval", "live", tid, thread=tid, count=live["pending"], utc=utc)

    represented = _mail(data.get("messages", []), owner, workers, tasks, add)
    if editor:
        _private(db, owner, data, tasks, add)
    # A successor's temporary review task is only a receipt for the open
    # handoff. It should not produce a second, generic waiting decision.
    if _exists(db, "desk_successors"):
        represented.update(row[0] for row in db.execute(
            "SELECT review FROM desk_successors WHERE state IN ('pending','unknown')"))
    missing = 0
    for number, task in tasks.items():
        thread = task.get("thread")
        if task.get("unavailable") and not task.get("nativeArchived"):
            missing += 1
        if number not in represented and task["state"] in ("waiting", "review"):
            state = task["state"]
            add("action" if state == "waiting" else "review", state, "task", number,
                task=task, thread=thread, utc=task["updated"])
        plan = data.get("workflow", {}).get(str(number), {})
        blocked = plan.get("blocked")
        if blocked:
            add("recovery", "dependency", "task", number, task=task, thread=thread,
                count=len(blocked), utc=task["updated"])
            # Do not parse paths or translated text to infer shared causes.
            items[-1]["causes"] = [c for c in plan.get("causes",[]) if c["task"] in tasks]

    ops = data.get("operations", {})
    for retry in ops.get("retries", []):
        if retry["status"] in ("manual", "waiting", "requested"):
            add("recovery", "quota", "quota", retry["id"], thread=retry["thread"], utc=retry["utc"])
    for job in ops.get("jobs", []):
        if job["state"] not in ("blocked", "uncertain"):
            continue
        latest = job["history"][0] if job.get("history") else {}
        fresh = job.get("mode") == "new"
        target = latest if fresh else job
        task = tasks.get(target.get("task"))
        if fresh or task:
            thread = target.get("thread")
            add("recovery", "schedule", "schedule", job["id"], task=task, job=job["id"],
                thread=thread if task and thread == task.get("thread") else None, utc=latest.get("utc"))
    if data.get("backgroundError"):
        add("recovery", "background", "scheduler")
    unverified = bool(data.get("unverified") or missing)
    if unverified:
        add("recovery", "directory", "directory", count=missing or 1)
    return dict(items=items, unverified=unverified)
