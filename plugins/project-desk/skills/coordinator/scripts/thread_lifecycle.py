"""Explicit worker lifetimes and assignment-scoped approval receipts.

The approval transaction records evidence only. It never closes a thread or
calls Codex. A visible Coordinator page can request a separate guarded check.
"""
import json
import secrets

from desk_catalog import native as _text
import ledger
import lifecycle
import operations
import sidebar
import thread_pair
import thread_suggestions

POLICY = "thread-resolution-policy"
PREFIX = "thread-lifetime/"
STALE = _text("thread_lifecycle.stale")
INVALID = (ValueError, TypeError, KeyError, IndexError, OverflowError, RecursionError)


def _digest(value):
    return operations.identity(json.dumps(value, sort_keys=True, separators=(",", ":")))


def _key(tid):
    return PREFIX + operations.identity(tid.lower())


def forget(db, tid):
    db.execute("DELETE FROM desk_meta WHERE name=?", (_key(tid),))


def revoke(db):
    # Changing the sidebar destination or Coordinator needs a new opt-in.
    db.execute("DELETE FROM desk_meta WHERE name=?", (POLICY,))


def restore(current, saved):
    # A backup cannot designate a worker as temporary. Preserve current
    # long-term labels only for fully retained project members.
    revoke(saved)
    saved.execute("DELETE FROM desk_meta WHERE name GLOB ?", (PREFIX + "*",))
    if current is not None:
        for tid in ledger.member_ids(saved):
            key = _key(tid)
            raw = ledger.meta(current, key)
            if _read(key, raw).get("mode") == "long-term":
                ledger.put(saved, key, raw)


def scope(db):
    return _digest([lifecycle._board(db), ledger.meta(db, "root"),
                    ledger.meta(db, "coordinator"), ledger.meta(db, "coordinator-tenure")])


def _store(db, key, value):
    ledger.put(db, key, json.dumps([value, _digest([key, value])]))


def _read(key, raw):
    try:
        value, stamp = json.loads(raw)
        if isinstance(value, dict) and stamp == _digest([key, value]):
            return value
    except INVALID:
        pass
    return {}


def _policy(db):
    raw = ledger.meta(db, POLICY)
    state = _read(POLICY, raw)
    board = scope(db)
    link = ledger.meta(db, sidebar.LINK)
    ref = _digest([board, ledger.meta(db, "project-revision"), raw, link])
    enabled = (state.get("enabled") is True and state.get("scope") == board
               and state.get("link") == _digest(link) and bool(state.get("project")))
    return dict(scope=board, enabled=enabled, ref=ref, project=state.get("project") if enabled else None)


def _links(db, tid):
    return [list(r) for r in db.execute("""SELECT l.task,l.rowid,t.revision,t.state
        FROM task_links l JOIN tasks t ON t.id=l.task
        WHERE l.worker=? AND l.ended IS NULL ORDER BY l.task""", (tid,))]


def _view(policy, worker, raw, links):
    tid = worker["id"]
    row = _read(_key(tid), raw)
    mode = row.get("mode", "unspecified")
    if mode not in ("long-term", "temporary", "unspecified"):
        mode = "unspecified"
    ref = _digest([policy["ref"], tid, worker["revision"], raw, links])
    valid = (mode == "temporary" and row.get("scope") == policy["scope"]
             and row.get("revision") == worker["revision"] and not worker["resolved"]
             and row.get("links") == [r[:2] for r in links])
    ended = valid and bool(row.get("closed")) and row.get("final") == links
    return dict(mode=mode, ref=ref, ended=ended,
                expired=mode == "temporary" and not (valid and (not row.get("closed") or ended)),
                tasks=[r[0] for r in links if r[3] != "done"])


def summary(db, workers, editor):
    policy = _policy(db)
    # Both roles share an opaque scope for same-browser draft protection.
    if not editor:
        return dict(scope=policy["scope"])
    marks = dict(db.execute("SELECT name,value FROM desk_meta WHERE name GLOB ?", (PREFIX + "*",)))
    links = {}
    for tid, task, link, rev, state in db.execute("""SELECT l.worker,l.task,l.rowid,t.revision,t.state
            FROM task_links l JOIN tasks t ON t.id=l.task WHERE l.ended IS NULL ORDER BY l.task"""):
        links.setdefault(tid, []).append([task, link, rev, state])
    rows = {w["id"]: _view(policy, w, marks.get(_key(w["id"])), links.get(w["id"], []))
            for w in workers if not w.get("archived") and not w.get("unavailable")}
    return dict(scope=policy["scope"], ref=policy["ref"], enabled=policy["enabled"], workers=rows)


def configure(db, server, req):
    action = req.get("action")
    fields = {"op", "action", "ref"}
    if action == "set":
        fields.update(("thread", "revision", "mode"))
    if action not in ("set", "enable", "stop") or set(req) != fields:
        raise ValueError(STALE)
    verified = server.directory.read(force=True) if action != "stop" else None
    db.execute("BEGIN IMMEDIATE")
    server.lifecycle._admin(db, server, True)
    policy = _policy(db)
    if action != "set" and req["ref"] != policy["ref"]:
        raise ValueError(STALE)
    if action != "stop":
        thread_suggestions._guard(db, server)
        if not verified or server.owner not in verified or not server.lifecycle.board:
            raise ValueError(STALE)
        project = thread_pair._project(verified)
    if action == "set":
        tid, mode = req["thread"], req["mode"]
        worker = ledger.worker(db, tid, verified)
        ledger.check_handover(db, tid)
        links = _links(db, tid)
        view = _view(policy, worker, ledger.meta(db, _key(tid)), links)
        if (mode not in ("long-term", "temporary", "unspecified") or worker["resolved"]
                or type(req["revision"]) is not int or worker["revision"] != req["revision"]
                or view["ref"] != req["ref"]):
            raise ValueError(STALE)
        mark = dict(mode=mode, epoch=secrets.token_hex(16))
        if mode == "temporary":
            mark.update(scope=policy["scope"], project=project, revision=worker["revision"],
                        links=[r[:2] for r in links], tasks=view["tasks"], approvals={},
                        prior={str(r[0]): r[2] for r in links if r[3] == "done"},
                        after=operations.maximum(db, "desk_messages" if view["tasks"] else "desk_reviews"))
        _store(db, _key(tid), mark)
        return dict(mode=mode)
    state = dict(enabled=action == "enable", epoch=secrets.token_hex(16))
    if state["enabled"]:
        ledger.require_dispatch(db)
        if policy["enabled"]:
            raise ValueError(STALE)
        state.update(scope=policy["scope"], project=project, link=_digest(ledger.meta(db, sidebar.LINK)))
    _store(db, POLICY, state)
    return dict(enabled=state["enabled"])


def _activity(db, tid):
    result = {}
    if db.execute("SELECT 1 FROM sqlite_master WHERE name='desk_reviews' AND type='table'").fetchone():
        result["review"] = db.execute("SELECT max(id) FROM desk_reviews WHERE sender=?", (tid,)).fetchone()[0]
    if operations.present(db):
        row = db.execute("SELECT id,turn FROM desk_activity WHERE worker=? ORDER BY id DESC LIMIT 1",
                         (operations.identity(tid),)).fetchone()
        if row:
            result["turn"] = list(row)
    return {k:v for k,v in result.items() if v is not None}


def _receipt(db, tid, task, number):
    """Identify an actual approval by both parties, the assignment and its source."""
    if task:
        row = db.execute("""SELECT s.id,s.utc,d.id,d.utc,t.revision FROM desk_messages s
            JOIN desk_messages d ON d.replyTo=s.id AND d.task=s.task
            JOIN tasks t ON t.id=s.task AND t.state='done'
            WHERE s.id=? AND s.task=? AND s.sender=? AND s.responsible=? AND s.recipient=?
              AND s.kind='submit' AND s.state='approved' AND d.kind='decision'
              AND d.sender=s.recipient AND d.recipient=s.sender AND d.responsible=s.sender
              AND NOT EXISTS (SELECT 1 FROM desk_messages m WHERE m.task=s.task
                  AND m.sender=s.sender AND m.kind='submit' AND m.id>s.id)""",
                         (number, task, tid, tid, ledger.meta(db, "coordinator"))).fetchall()
    else:
        row = db.execute("""SELECT id,utc,meterTurn,decided,NULL FROM desk_reviews
            WHERE id=? AND sender=? AND state='approved'
            AND id=(SELECT max(id) FROM desk_reviews WHERE sender=?)""", (number, tid, tid)).fetchall()
    if len(row) != 1 or not row[0][3]:
        raise ValueError(STALE)
    return list(row[0])


def approved(db, tid, number, task=0):
    """Called only inside the decision transaction. Never infer acceptance from task status."""
    key = _key(tid)
    mark = _read(key, ledger.meta(db, key))
    if mark.get("mode") != "temporary" or mark.get("closed"):
        return
    try:
        worker = ledger.worker(db, tid, {tid})
        links = _links(db, tid)
        if (mark["scope"] != scope(db) or worker["revision"] != mark["revision"]
                or worker["resolved"] or mark["links"] != [r[:2] for r in links]
                or task not in (mark["tasks"] or [0]) or number <= mark["after"]):
            return
        receipt = _receipt(db, tid, task, number)
        mark["approvals"][str(task)] = receipt
        if all(str(n) in mark["approvals"] for n in mark["tasks"] or [0]):
            for n, _, revision, state in links:
                expected = (mark["approvals"][str(n)][4] if n in mark["tasks"] else mark["prior"][str(n)])
                if state != "done" or revision != expected:
                    return
            mark.update(closed=True, last=task, final=links, activity=_activity(db, tid))
    except INVALID:
        # Missing or stale evidence must not change an otherwise valid review.
        return
    _store(db, key, mark)


def evidence(db, worker, ref):
    tid = worker["id"]
    policy = _policy(db)
    raw = ledger.meta(db, _key(tid))
    view = _view(policy, worker, raw, _links(db, tid))
    mark = _read(_key(tid), raw)
    if (not policy["enabled"] or not view["ended"] or ref != view["ref"]
            or mark["project"] != policy["project"] or mark["activity"] != _activity(db, tid)):
        raise ValueError(STALE)
    for task in mark["tasks"] or [0]:
        saved = mark["approvals"][str(task)]
        if saved[0] <= mark["after"] or saved != _receipt(db, tid, task, saved[0]):
            raise ValueError(STALE)
    # Coordinators can approve parallel tasks in either order. The last
    # decision need not be for the worker's most recent submission.
    _, _, turn, decided, _ = mark["approvals"][str(mark["last"])]
    submitted = max(receipt[1] for receipt in mark["approvals"].values())
    return dict(project=policy["project"], policy=policy["ref"], submitted=thread_suggestions._utc(submitted),
                decided=thread_suggestions._utc(decided), turn=None if mark["last"] else turn)
