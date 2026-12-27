"""Foreground resolution checks. No timer, message parsing, or implicit retries."""
import json
from pathlib import Path
import secrets
import time

import gitdesk
import ledger
import live
import sidebar
import thread_lifecycle as lifetime
import thread_pair
import thread_suggestions
import threads

STALE = lifetime.STALE
TTL = 20


def _work(db, server, target, *, committed=False):
    thread_suggestions._guard(db, server)
    ledger.require_dispatch(db)
    tid, revision, ref = target
    worker = dict(ledger.worker(db, tid, {tid}))
    if (worker["revision"] != revision + int(committed) or worker["resolved"] != int(committed)
            or not server.lifecycle.board or server.lifecycle.retired):
        raise ValueError(STALE)
    # After the local commit only our own pending sidebar marker may differ.
    if committed:
        if sidebar._status(db, worker) != "pending":
            raise ValueError(STALE)
        worker.update(revision=revision, resolved=0)
    proof = lifetime.evidence(db, worker, ref)
    if (tid in server.lifecycle.uploads.values()
            or getattr(server, "wake", None) and tid in server.wake.status([worker])["threads"]):
        raise ValueError(STALE)
    if ledger.meta(db, thread_pair.KEY) is not None:
        pair = thread_pair.grant(db)
        if not pair or tid in pair["threads"]:
            raise ValueError(STALE)
    tables = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    work = thread_suggestions._work(db, server, worker, tables, gitdesk.read(db)["items"])
    if not work:
        raise ValueError(STALE)
    if "desk_schedules" in tables and db.execute("""SELECT 1 FROM desk_schedules s
            JOIN task_links l ON s.task=l.task WHERE l.worker=? AND l.ended IS NULL
            AND (s.enabled OR s.state NOT IN ('finished','cancelled'))""", (tid,)).fetchone():
        raise ValueError(STALE)
    if "desk_schedule_runs" in tables and db.execute("""SELECT 1 FROM desk_schedule_runs r
            JOIN task_links l ON r.task=l.task WHERE l.worker=? AND l.ended IS NULL
            AND r.status IN ('reserved','sent','uncertain')""", (tid,)).fetchone():
        raise ValueError(STALE)
    if "desk_messages" in tables and db.execute("""SELECT 1 FROM desk_messages
            WHERE (recipient=? OR sender=?) AND state='pending' LIMIT 1""", (tid, tid)).fetchone():
        raise ValueError(STALE)
    if "desk_reviews" in tables and db.execute("""SELECT 1 FROM desk_reviews
            WHERE sender=? AND state='pending'""", (tid,)).fetchone():
        raise ValueError(STALE)
    proof.update(link=ledger.meta(db, sidebar.LINK), live=work[1])
    return proof


def _clear(info):
    if (info["section"] is not None or info.get("pinned", False) is not False
            or info.get("isPinned", False) is not False
            or info["status"]["type"] not in ("idle", "notLoaded") or info["status"].get("activeFlags")):
        raise ValueError(STALE)


def _directory(rpc, owner, tid, project):
    # Restrict discovery to the exact pair. Check native pins and sections on
    # both the listing and the direct read, including the local-only path.
    def send(method, params, number):
        page = rpc(method, params, number)
        item, = page["data"]
        if "projectId" not in item:
            raise ValueError(STALE)
        if params["includedThreadIds"] == [tid]:
            _clear(item)
        return page

    roster = threads._list(send, Path.cwd(), only=tid, owner=owner)
    if tid not in roster or thread_pair._project(roster) != project:
        raise ValueError(STALE)
    return roster


def _native(rpc, owner, tid, proof):
    if proof["link"] is not None:
        link = json.loads(proof["link"])
        if link["owner"] != owner or sidebar._section(rpc, link["name"]) != link["id"]:
            raise ValueError(STALE)
    roster = _directory(rpc, owner, tid, proof["project"])
    reply = rpc("thread/read", dict(threadId=tid, includeTurns=False), 431)
    info, read = reply["thread"], reply["readState"]
    live.check_identity(info, tid, roster.account_project)
    _clear(info)
    if ("projectId" not in info or reply.get("threadId", tid) != tid or not isinstance(read["revision"], str)
            or not read["revision"].strip() or read["firstUnread"] is not None):
        raise ValueError(STALE)
    read_revision = read["revision"]
    page = rpc("thread/turns/list", dict(threadId=tid, sortDirection="desc",
                                         limit=1, itemsView="notLoaded"), 432)
    head, = page["data"]
    turn = head["id"]
    if (page.get("threadId", tid) != tid or head.get("threadId", tid) != tid
            or not isinstance(turn, str) or not turn.strip() or head["status"] != "completed"
            or any(t is not None and turn != t for t in (proof["turn"], proof["live"]))):
        raise ValueError(STALE)
    start, end = head["startedAt"], head["completedAt"]
    times = [start, end, info["updatedAt"]]
    if info.get("recencyAt") is not None:
        times.append(info["recencyAt"])
    # Without a turn receipt, a start in the same second as the submission is
    # ambiguous. Never infer a matching turn from an idle date or a title.
    if (not all(type(t) is int and 0 < t <= proof["decided"] for t in times)
            or start > end or not start <= proof["submitted"] <= proof["decided"] <= int(time.time())
            or (not proof["turn"] and start >= proof["submitted"])):
        raise ValueError(STALE)
    queue = rpc("thread/queue/list", dict(threadId=tid, limit=1), 433)
    if queue.get("threadId", tid) != tid or queue["data"] != [] or queue.get("nextCursor"):
        raise ValueError(STALE)
    # A queue read can overlap a fresh turn, unread mark or pin. Check the
    # receipt again without loading items or changing the native read state.
    latest = rpc("thread/read", dict(threadId=tid, includeTurns=False), 434)
    current = latest["thread"]
    live.check_identity(current, tid, roster.account_project)
    _clear(current)
    if ("projectId" not in current or latest.get("threadId", tid) != tid or latest["readState"]["firstUnread"] is not None
            or latest["readState"]["revision"] != read_revision
            or current["updatedAt"] != times[2] or current.get("recencyAt") != info.get("recencyAt")):
        raise ValueError(STALE)
    return roster, (turn, times, read_revision)


def _probe(db, server, target):
    db.execute("BEGIN")
    proof = _work(db, server, target)
    db.commit()
    return proof


def _apply(db, server, target, saved):
    tid, revision, _ = target
    expiry, prior, stamp, access = saved
    proof = _probe(db, server, target)
    if prior != proof:
        raise ValueError(STALE)

    def recheck(committed=False):
        if (getattr(server, "access", None) is not access or expiry <= time.monotonic()
                or _work(db, server, target, committed=committed) != proof):
            raise ValueError(STALE)

    with threads.connection(experimental=True) as rpc:
        roster, current = _native(rpc, server.owner, tid, proof)
        if current != stamp:
            raise ValueError(STALE)

        def before_move():
            if _native(rpc, server.owner, tid, proof)[1] != stamp:
                raise sidebar.Conflict(STALE)
            recheck(committed=True)

        # Only take the normal write gate after the slow, cancelable checks.
        with server.lifecycle.admission("resolve-thread"):
            db.execute("BEGIN IMMEDIATE")
            recheck()
            result = sidebar.edit(db, tid, roster, "resolve-thread", revision, editor=True,
                                  rpc=rpc, before_move=before_move)
            db.commit()
            return result


def process(db, server, req):
    apply = req["op"] == "thread-auto-apply"
    fields = {"op", "thread", "revision", "ref"} | ({"ticket"} if apply else set())
    if (set(req) != fields or not isinstance(req["thread"], str)
            or not threads.THREAD_ID.fullmatch(req["thread"]) or type(req["revision"]) is not int
            or not isinstance(req["ref"], str)):
        raise ValueError(STALE)
    target = (req["thread"], req["revision"], req["ref"])
    manager = server.lifecycle
    if apply:
        with manager.lock:
            ticket = req["ticket"]
            saved = manager.resolutions.pop(ticket, None) if isinstance(ticket, str) else None
        if not saved or saved[0] != target or saved[1] <= time.monotonic():
            raise ValueError(STALE)
        try:
            return _apply(db, server, target, saved[1:])
        except lifetime.INVALID + (AttributeError,):
            raise ValueError(STALE) from None

    try:
        access = getattr(server, "access", None)
        proof = _probe(db, server, target)
        with threads.connection(experimental=True) as rpc:
            _, stamp = _native(rpc, server.owner, target[0], proof)
        if proof != _probe(db, server, target):
            raise ValueError(STALE)
    except lifetime.INVALID + (AttributeError, OSError, EOFError, RuntimeError):
        return dict(ready=False)
    with manager.lock:
        now = time.monotonic()
        manager.resolutions = {k: v for k, v in manager.resolutions.items() if v[1] > now}
        if manager.retired or len(manager.resolutions) >= 64:
            return dict(ready=False)
        ticket = secrets.token_urlsafe(24)
        manager.resolutions[ticket] = (target, now + TTL, proof, stamp, access)
        return dict(ready=True, ticket=ticket, turn=stamp[0])
