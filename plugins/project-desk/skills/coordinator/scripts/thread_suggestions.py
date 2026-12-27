"""On-demand, read-only suggestions for the Coordinator. No resolution tickets."""
from desk_catalog import native as _local_text
from datetime import datetime, timezone
from pathlib import Path
import time

import gitdesk
import keep_list
import lead_handoff
import ledger
import live
import operations
import sidebar
import thread_goal
import threads

LIMIT = 16
WEEK = 7 * 86400
INVALID = _local_text('thread_suggestions.labels')


def _guard(db, server):
    ledger.check_root(db)
    ledger.require_lead(db)
    ledger.require_active(db)
    if server.owner != ledger.actor() or lead_handoff.pending(db):
        raise ValueError(_local_text('thread_suggestions.guard'))
    if hasattr(server, "lifecycle"):
        server.lifecycle.check_board(db)


def _utc(value):
    return int(datetime.strptime(value, "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc).timestamp())


def _work(db, server, worker, tables, pulls):
    """Return only dates and their provenance. Unknown or unfinished work excludes the worker."""
    tid = worker["id"]
    digest = operations.identity(tid)
    if worker["pinned"] or worker["resolved"] or sidebar._status(db, worker) in sidebar.OUTSTANDING:
        return None
    goal = thread_goal._read(db, tid)
    if any(goal[k] for k in thread_goal.LIMITS):
        return None
    prefix = keep_list._prefix(db, tid)
    if ledger.meta(db, prefix) is not None:
        values = keep_list._current(db, prefix, keep_list._head(db, prefix))["values"]
        if values["pending"] or values["next"]:
            return None
    ledger.check_handover(db, tid)
    ledger.check_unsettled(db, tid)
    run = server.chats.hub.lookup(tid)
    if run and (run.active or run.state != "completed" or not run.turn):
        return None
    with server.chats.lock:
        if tid in server.chats.sending or server.chats.notices.get(tid, (None, 0))[1] > time.monotonic():
            return None
    last = approved = merged = 0
    if "desk_activity" in tables:
        if db.execute("""SELECT 1 FROM desk_activity WHERE worker=? AND
                retry IN ('waiting','manual','requested','uncertain','dispatch')""", (digest,)).fetchone():
            return None
        row = db.execute("SELECT state,utc FROM desk_activity WHERE worker=? ORDER BY id DESC LIMIT 1",
                         (digest,)).fetchone()
        if row:
            if row["state"] not in ("completed", "withdrawn"):
                return None
            last = _utc(row["utc"])
    if "desk_proposals" in tables and db.execute(
            "SELECT 1 FROM desk_proposals WHERE member=? AND status='pending'", (digest,)).fetchone():
        return None
    if "desk_memory_proposals" in tables and db.execute(
            "SELECT 1 FROM desk_memory_proposals WHERE member=?", (digest,)).fetchone():
        return None
    if "desk_notices" in tables:
        if "desk_direct" in tables and db.execute("""SELECT 1 FROM desk_direct d
                JOIN desk_notices n ON n.id=d.id WHERE d.kind IN ('ask','decision')
                AND (n.sender=? OR n.recipient=?) AND NOT EXISTS
                (SELECT 1 FROM desk_direct a WHERE a.parent=d.id) LIMIT 1""",(tid,tid)).fetchone():
            return None
        row = db.execute("""SELECT count(*)-count(received),max(received),max(utc)
            FROM desk_notices WHERE sender=? OR recipient=?""", (tid, tid)).fetchone()
        if row[0]:
            return None
        if row[1]:
            last = max(last, _utc(row[1]), _utc(row[2]))
    if "desk_reviews" in tables:
        review = db.execute("SELECT state,decided FROM desk_reviews WHERE sender=? ORDER BY id DESC LIMIT 1",
                            (tid,)).fetchone()
        if review:
            if review["state"] != "approved":
                return None
            approved = _utc(review["decided"])
    links = {}
    for row in db.execute("""SELECT l.rowid AS link,l.task,l.started,t.state,t.updated
            FROM task_links l LEFT JOIN tasks t ON t.id=l.task WHERE l.worker=? AND l.ended IS NULL""", (tid,)):
        if row["state"] != "done":
            return None
        links[row["task"]] = row
        last = max(last, _utc(row["updated"]), _utc(row["started"]))
    if links and "desk_dependencies" in tables and db.execute("""
            WITH RECURSIVE deps(n) AS (
                SELECT task FROM task_links WHERE worker=? AND ended IS NULL
                UNION SELECT prerequisite FROM desk_dependencies JOIN deps ON task=deps.n)
            SELECT 1 FROM deps LEFT JOIN tasks t ON t.id=deps.n WHERE t.state IS NOT 'done'""", (tid,)).fetchone():
        return None
    if links and "desk_schedules" in tables and db.execute("""SELECT 1 FROM desk_schedules s
            JOIN task_links l ON l.task=s.task WHERE l.worker=? AND l.ended IS NULL AND s.enabled=1""",
            (tid,)).fetchone():
        return None
    if "desk_messages" in tables:
        for msg in db.execute("""SELECT task,sender,recipient,kind,state,utc FROM desk_messages
                WHERE sender=? OR recipient=? OR responsible=?""", (tid, tid, tid)):
            if msg["kind"] in ("ask", "block", "submit", "handoff") and msg["state"] in (
                    "pending", "read", "accepted", "submitted"):
                return None
            last = max(last, _utc(msg["utc"]))
            link = links.get(msg["task"])
            if (link and msg["kind"] == "submit" and msg["sender"] == tid and msg["state"] == "approved"
                    and msg["recipient"] == server.owner and msg["utc"] >= link["started"]):
                approved = max(approved, _utc(link["updated"]))
    for item in pulls:
        if item["worker"] != digest and item["task"] not in links:
            continue
        if item["busy"] or item["watch"] or item.get("pendingTip") or item["state"] not in ("closed", "merged"):
            return None
        link = links.get(item["task"])
        # The normal PR binding helper excludes completed tasks. Verify the exact
        # assignment here, so an old merge cannot follow a reassigned task.
        if (link and item["state"] == "merged" and item["worker"] == digest and item["link"] == link["link"]
                and item["owner"] == operations.identity(server.owner) and item["number"] > 0):
            merged = max(merged, _utc(link["updated"]))
    return (last, approved, merged), (run.turn if run else None)


def _board(db, server, wanted):
    _guard(db, server)
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    pulls = gitdesk.read(db)["items"]
    candidates = {}
    for worker in ledger.members(db):
        tid = worker["id"]
        if wanted.get(tid) != worker["revision"]:
            continue
        try:
            dates = _work(db, server, worker, tables, pulls)
            if dates is not None:
                candidates[tid] = dates
        except (ValueError, TypeError, KeyError, OverflowError):
            continue
    return candidates


def _native(send, verified, tid, evidence, now):
    dates, known_turn = evidence
    result = send("thread/read", dict(threadId=tid, includeTurns=False), 411)
    info = result["thread"]
    live.check_identity(info, tid, verified.account_project)
    if (result.get("threadId", tid) != tid or info["status"]["type"] not in ("idle", "notLoaded")
            or info["status"].get("activeFlags")
            or info["section"] is not None or info.get("pinned") or info.get("isPinned")):
        return None
    # The metadata-only view avoids loading text, tools and inline attachments.
    turns = send("thread/turns/list", dict(threadId=tid, sortDirection="desc", limit=1,
                                          itemsView="notLoaded"), 412)
    head, = turns["data"]
    if (turns.get("threadId", tid) != tid or head.get("threadId", tid) != tid or
            (known_turn and known_turn != head["id"]) or
            head["status"] != "completed" or not isinstance(head["id"], str) or not head["id"].strip()):
        return None
    last, approved, merged = dates
    times = [info["updatedAt"], head["completedAt"]]
    if info.get("recencyAt") is not None:
        times.append(info["recencyAt"])
    if not all(type(t) is int and 0 < t <= now for t in times) or max(dates) > now:
        return None
    latest = max(last, *times)
    if approved >= max(latest, merged):
        reason = "approved"
    elif merged >= max(latest, approved):
        reason = "merged"
    elif max(latest, approved, merged) <= now - WEEK:
        reason = "idle"
    else:
        return None
    queue = send("thread/queue/list", dict(threadId=tid, limit=1), 413)
    if queue.get("threadId", tid) != tid or queue["data"] != [] or queue.get("nextCursor"):
        return None
    receipt = result.get("readState")
    read = isinstance(receipt, dict) and receipt.get("revision") and receipt.get("firstUnread") is None
    return dict(thread=tid, reason=reason, turn=head["id"], at=max(latest, approved, merged),
                needsSeen=not read)


def check(db, server, request):
    refs = request.get("workers")
    if (set(request) != {"op", "workers"} or not isinstance(refs, list) or not 1 <= len(refs) <= LIMIT):
        raise ValueError(INVALID)
    wanted = {}
    for ref in refs:
        if (not isinstance(ref, dict) or set(ref) != {"thread", "revision"} or
                not isinstance(ref["thread"], str) or not threads.THREAD_ID.fullmatch(ref["thread"]) or
                type(ref["revision"]) is not int or ref["revision"] < 0 or ref["thread"] in wanted):
            raise ValueError(INVALID)
        wanted[ref["thread"]] = ref["revision"]
    db.execute("BEGIN")
    candidates = _board(db, server, wanted)
    db.commit()  # Do not hold the read transaction while checking native state.
    if not candidates:
        return dict(items=[], incomplete=False)
    items = []
    incomplete = False
    with threads.connection(experimental=True) as send:
        verified = threads._list(send, Path.cwd(), owner=server.owner)
        for tid, evidence in candidates.items():
            if tid not in verified:
                incomplete = True
                continue
            try:
                item = _native(send, verified, tid, evidence, int(time.time()))
                if item:
                    items.append(dict(item, revision=wanted[tid]))
            except (ValueError, KeyError, TypeError, AttributeError):
                incomplete = True
        if items:
            current = threads._list(send, Path.cwd(), owner=server.owner)
            if current.account_project != verified.account_project:
                raise ValueError(INVALID)
            items = [item for item in items if item["thread"] in current]
    db.execute("BEGIN")
    final = _board(db, server, wanted)
    return dict(items=[i for i in items if final.get(i["thread"]) == candidates[i["thread"]]],
                incomplete=incomplete)
