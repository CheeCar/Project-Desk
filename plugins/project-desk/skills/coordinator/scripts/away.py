"""Small read-only event windows for the Overview. No delivery or read receipts."""
from desk_catalog import native as _local_text
import hashlib
import json
import os

import ledger
import lifecycle
import operations


def _key(*parts):
    return hashlib.sha256(json.dumps(parts, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()[:32]


def _event(stream, number, utc, category, kind, identity, **links):
    return dict(id=number, utc=utc, category=category, kind=kind,
                ref=_key(stream,number,utc,identity), **{k:v for k,v in links.items() if v is not None})


def _number(value):
    if value.isascii() and value.isdecimal() and 0 < len(value) < 17:
        return int(value)


def _alerts(db, data, editor):
    """Resolve only typed references. Display text is never an address."""
    if not operations.present(db):
        return []
    events = []
    alerts = {a["id"]:a for a in data["operations"]["alerts"]}
    mail = {m["id"]:m for m in data["messages"] if m["recipient"] == data["coordinator"]}
    for number,ref,worker in db.execute("SELECT id,ref,worker FROM desk_alerts ORDER BY id DESC LIMIT 200"):
        a = alerts.get(number)
        if not a or not isinstance(ref,str):
            continue
        kind, _, tail = ref.partition("/")
        category = a["category"]
        address = _number(tail.partition("/")[0])
        task = message = None
        identity = [ref,worker,category,a["detail"],a["job"]]
        if kind in ("task","review"):
            task = address
        if kind == "mail":
            entry = mail.get(address)
            if entry and entry["sender"] and operations.identity(entry["sender"]) == worker:
                task, message = entry["task"], entry["id"]
                identity.append([entry["sender"],entry["utc"],entry["text"]])
        if not editor and (kind in ("proposal","pull") or category == "requests"):
            continue
        events.append(_event("alert",number,a["utc"],category,kind,identity,
                             thread=a["thread"],job=a["job"],task=task,message=message))
    return events


def _progress(db):
    # Bound by *rows*, not a numeric ID interval. The ordinary bell already
    # covers creation and review. Include later work and completion as well.
    rows = db.execute("""SELECT rowid,task,utc,detail FROM events WHERE task IS NOT NULL
                         ORDER BY rowid DESC LIMIT 201""").fetchall()
    events = []
    for n,task,utc,detail in rows[:200]:
        state = detail.partition(" ")[0]
        if state in ("done","working"):
            events.append(_event("task",n,utc,"tasks",state,[task,detail],task=task))
    return dict(events=events, through=rows[0][0] if rows else 0,
                floor=rows[199][0] if len(rows)>200 else 0)


def _category(item):
    kind = item["kind"]
    if kind=="approval":
        return "requests"
    if kind=="quota":
        return "quota"
    if item["group"]=="recovery":
        return "errors"
    if item["source"] in ("mail","settings","handoff"):
        return "messages"
    return "tasks"


def scope(db, coordinator, editor):
    """A specific board, coordinator tenure and access level."""
    ledger.check_root(db)
    owner = ledger.meta(db,"coordinator")
    if not owner or coordinator != owner:
        raise ValueError(_local_text('away.summary'))
    stat = ledger.DB.stat()
    tenure = ledger.meta(db, "coordinator-tenure")
    return _key("overview-away-v1",ledger.meta(db,"root"),lifecycle._board(db),
                 getattr(stat,"st_birthtime",None),owner,ledger.meta(db,"previous-lead"),editor,
                 *([tenure] if tenure else []))


def summary(db, data):
    owner = data.get("coordinator")
    editor = data["settings"].get("canEdit") is True and os.getenv("CODEX_THREAD_ID")==owner
    identity = scope(db, owner, editor)
    alerts = _alerts(db,data,editor)
    feeds = dict(alerts=dict(events=alerts,full=len(data["operations"]["alerts"])==200),
                 tasks=_progress(db))
    if editor:
        notices = data.get("threadNotices",[])+data.get("threadNoticeOverflow",[])
        inbox = sorted((n for n in notices if n["recipient"]==owner),key=lambda n:n["id"],reverse=True)
        feeds["notices"] = dict(events=[
            _event("notice",n["id"],n["utc"],"messages","notice",n["ref"],thread=n["sender"])
            for n in inbox[:100]],full=bool(data.get("threadNoticeMore",{}).get("incoming")))
        reviews = data.get("reviews",[])
        feeds["reviews"] = dict(events=[
            _event("submission",r["id"],r["utc"],"tasks","submission",[r["sender"],r["text"]],
                   thread=r["sender"]) for r in reviews[:100]],full=len(reviews)>100)
    pending = []
    workers = {w["id"]:w for w in data["workers"]}
    for item in data["attention"]["items"]:
        if not editor and item["kind"]=="approval":
            continue
        live = workers.get(item.get("thread"),{}).get("live") or {}
        approval = [live.get("turn"),live.get("approvalSerial")] if item["kind"]=="approval" else None
        pending.append(dict(category=_category(item),ref=_key("open",item["key"],item.get("thread"),
            item.get("task"),item.get("code"),item.get("utc") if not approval else approval,
            item.get("count"),item.get("causes"))))
    return dict(scope=identity, feeds=feeds, pending=pending[:200], partial=len(pending)>200 or
                bool(data.get("missingWorkers") or data["attention"].get("unverified")))
