"""Short, task-scoped messages between current project members. Caller owns transaction."""
from desk_catalog import native as _local_text
import hashlib
import json
import os
from pathlib import Path
import re

import ledger
import workflow


def exists(db):
    return bool(db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_messages'").fetchone())


def ensure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS desk_messages(
        id INTEGER PRIMARY KEY AUTOINCREMENT, task INTEGER NOT NULL REFERENCES tasks(id),
        sender TEXT, recipient TEXT, responsible TEXT, kind TEXT NOT NULL,
        text TEXT NOT NULL, file TEXT, digest TEXT, replyTo INTEGER,
        state TEXT NOT NULL, utc TEXT DEFAULT CURRENT_TIMESTAMP, nonce TEXT,
        proof TEXT, reminder TEXT, UNIQUE(sender,nonce))""")
    db.execute("CREATE INDEX IF NOT EXISTS desk_inbox ON desk_messages(recipient,id)")
    db.execute("CREATE INDEX IF NOT EXISTS desk_topic ON desk_messages(task,kind,state)")


def active(db, who, verified):
    lead = ledger.meta(db, "coordinator")
    if not verified or lead not in verified or not who or who not in verified:
        raise ValueError(_local_text('relay.active'))
    if who != lead:
        row = ledger.worker(db, who, verified)
        if row["resolved"] or ledger.was_deleted(db, who):
            raise ValueError(_local_text('relay.active_2'))
    return who


def identifier(value):
    if type(value) is not int or not 0 < value < 2**63:
        raise ValueError(_local_text('relay.identifier'))
    return value


def get(db, number):
    row = db.execute("SELECT * FROM desk_messages WHERE id=?", (identifier(number),)).fetchone()
    if not row:
        raise ValueError(_local_text('relay.get'))
    return dict(row)


def linked_file(name):
    if name is None:
        return None
    if not isinstance(name,str) or not name or len(name)>512:
        raise ValueError(_local_text('relay.linked_file'))
    p = Path(name)
    if (p.is_absolute() or str(p)!=name or any(part.startswith(".") for part in p.parts)
            or p.resolve()!=Path.cwd()/p or not p.is_file() or p.stat().st_nlink!=1
            or p.stat().st_size>8*1024*1024):
        raise ValueError(_local_text('relay.linked_file_2'))
    return hashlib.sha256(p.read_bytes()).hexdigest()


def check_file(m):
    if m["file"] and linked_file(m["file"]) != m["digest"]:
        raise ValueError(_local_text('relay.check_file'))


def _summary(m):
    return {key:m[key] for key in ("id","task","sender","recipient","kind","text","replyTo","state","file","utc","reminder")}


def render(db, messages, workers, owner):
    names = {w["id"]:w["label"] for w in workers}
    names[owner] = "Coordinator"
    for m in messages:
        for key in ("sender","recipient"):
            m[key+"Name"] = names.get(m[key], _local_text('relay.render'))
            if m[key] not in names:
                m[key] = ""
        m["original"] = (m.get("original") or "")[:160] or None
    return messages


def history(db, who=None, after=0, inbox=False, outstanding=False, task=None, kind=None):
    if not exists(db):
        return []
    conditions, args = ["m.id>?"], [after]
    if who:
        if inbox:
            conditions.append("m.recipient=?")
            args.append(who)
        else:
            conditions.append("(m.sender=? OR m.recipient=?)")
            args.extend([who,who])
    if outstanding:
        conditions.append("m.state IN ('pending','read')")
    if task:
        conditions.append("m.task=?")
        args.append(identifier(task))
    if kind:
        conditions.append("m.kind=?")
        args.append(kind)
    sql = """SELECT m.*,parent.text AS original FROM desk_messages m
        LEFT JOIN desk_messages parent ON parent.id=m.replyTo AND parent.task=m.task WHERE """+" AND ".join(conditions)
    if inbox:
        sql += " ORDER BY m.id LIMIT 100"
    elif who:
        sql += " ORDER BY m.id DESC LIMIT 100"
    else:
        sql += " AND (m.id>(SELECT max(id)-200 FROM desk_messages) OR m.state IN ('pending','read','accepted','submitted')) ORDER BY m.id DESC"
    return [dict(_summary(row),original=row["original"]) for row in db.execute(sql,args)]


def set_state(db, msg, state):
    db.execute("UPDATE desk_messages SET state=? WHERE id=?", (state,msg["id"]))


def release(db, task, worker):
    # Ending a link invalidates the old offer, even if the same thread binds later.
    if not exists(db):
        return
    db.execute("""UPDATE desk_messages SET state='cancelled'
        WHERE task=? AND responsible=? AND state IN ('pending','read','accepted','submitted')""",
        (task,worker))


def forget(db, tid, deleted):
    import reviews
    reviews.forget(db, tid, deleted)
    if not exists(db):
        return
    # An accepted transfer belongs to the new owner. Preserve its review gate
    # even when the former owner leaves the project or deletes their chat.
    if deleted:
        db.execute("UPDATE desk_messages SET sender=NULL,text='{}',file=NULL,\n                   digest=NULL,proof=NULL,nonce=NULL WHERE sender=? AND responsible<>?\n                   AND kind='handoff' AND state IN ('accepted','submitted')".format(_local_text('relay.forget').replace("'", "''")), (tid,tid))
    db.execute("""UPDATE desk_messages SET state='cancelled'
       WHERE ((sender=? AND NOT (kind='handoff' AND state IN ('accepted','submitted')))
         OR recipient=? OR responsible=?) AND state IN ('pending','read','accepted','submitted')""",
       (tid,tid,tid))
    if deleted:
        db.execute("DELETE FROM desk_messages WHERE sender=? OR recipient=? OR responsible=?", (tid,tid,tid))


def process(db, actor, verified, req):
    if not db.in_transaction:
        raise ValueError(_local_text('relay.process'))
    ledger.check_root(db)
    lead = ledger.meta(db,"coordinator")
    if (os.getenv("CODEX_THREAD_ID") and actor!=ledger.actor()) or (not os.getenv("CODEX_THREAD_ID") and actor!=lead):
        raise ValueError(_local_text('relay.process_2'))
    active(db,actor,verified)
    if set(req)-{"op","action","task","revision","nonce","target","message","kind","text","file","paths","depends","batch"}:
        raise ValueError(_local_text('relay.process_3'))
    if "batch" in req and (actor==lead or req.get("action")!="send" or req.get("kind")!="submit"
                           or req.get("target")!=lead or not isinstance(req["batch"],str)):
        raise ValueError(_local_text('relay.process_3'))
    number = identifier(req.get("task"))
    action, nonce = req.get("action"),req.get("nonce")
    if not isinstance(nonce,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{8,90}",nonce):
        raise ValueError(_local_text('relay.process_4'))
    if type(req.get("revision")) is not int:
        raise ValueError(_local_text('relay.process_5'))
    ensure(db)
    proof = hashlib.sha256(json.dumps({k:v for k,v in req.items() if k not in ("op","revision")},sort_keys=True).encode()).hexdigest()
    past = db.execute("SELECT * FROM desk_messages WHERE sender=? AND nonce=?", (actor,nonce)).fetchone()
    if past:
        if past["proof"]!=proof:
            raise ValueError(_local_text('relay.process_10'))
        return _summary(past)
    t = ledger.get_task(db,number)
    ledger.check_handover(db,actor,number)
    if t["revision"]!=req["revision"] or t["state"]=="done":
        raise ValueError(_local_text('relay.process_6'))
    if action=="configure" and actor==lead:
        return workflow.configure(db,number,req.get("depends"),req.get("paths"))
    text = req.get("text")
    if not isinstance(text,str) or not 0<len(text.strip())<=1000 or "\0" in text:
        raise ValueError(_local_text('relay.process_7'))
    text = text.strip()
    doc = req.get("file")
    digest = linked_file(doc)
    assigned = t["thread"]
    if not assigned:
        raise ValueError(_local_text('relay.process_8'))
    target, kind, parent = req.get("target"), req.get("kind"), None
    if action!="send":
        parent = get(db,req.get("message"))
        if (parent["task"]!=number or parent["responsible"]!=assigned
                or parent["state"] not in ("pending","read","received")):
            raise ValueError(_local_text('relay.process_11'))
        target = parent["sender"]
        if action=="cancel":
            if actor not in (lead,target) or parent["kind"]!="handoff":
                raise ValueError(_local_text('relay.process_19'))
            set_state(db,parent,"cancelled")
            return _summary(get(db,parent["id"]))
        if parent["recipient"]!=actor:
            raise ValueError(_local_text('relay.process_12'))
    if not isinstance(target,str) or target==actor:
        raise ValueError(_local_text('relay.process_9'))
    ledger.check_handover(db,target)
    ledger.check_handover(db,assigned)
    active(db,target,verified)
    active(db,assigned,verified)

    def pending(k, states):
        return db.execute("SELECT * FROM desk_messages WHERE task=? AND kind=? AND state IN ("+
                          ",".join("?"*len(states))+") ORDER BY id DESC LIMIT 1", (number,k,*states)).fetchone()

    offer = pending("handoff",["pending","accepted","submitted"])
    review = pending("submit",["pending","read"])
    if action=="send":
        if actor not in (assigned,lead) or (actor==lead and target!=assigned and kind!="handoff"):
            raise ValueError(_local_text('relay.process_13'))
        if kind not in ("ask","progress","assign","decision","block","submit","handoff"):
            raise ValueError(_local_text('relay.process_14'))
        if kind in ("assign","decision") and actor!=lead:
            raise ValueError(_local_text('relay.process_15'))
        if kind in ("block","submit") and target!=lead:
            raise ValueError(_local_text('relay.process_16'))
        if kind in ("assign","handoff","submit","block") and review:
            raise ValueError(_local_text('relay.process_17'))
        if kind in ("assign","handoff","submit") and pending("block",["pending","read"]):
            raise ValueError(_local_text('relay.process_18'))
        if kind=="assign":
            ledger.update(db,number,"working",text)
        if kind=="handoff":
            if target in (assigned,lead) or offer or t["state"]=="review":
                raise ValueError(_local_text('relay.process_20'))
            workflow.check(db,number,"working")
        if kind=="block":
            ledger.update(db,number,"waiting",text)
        if kind=="submit":
            if offer and offer["state"]!="accepted":
                raise ValueError(_local_text('relay.process_21'))
            workflow.check(db,number,"working")
            if offer:
                set_state(db,offer,"submitted")
            ledger.update(db,number,"review",text)
    elif action=="reply" and parent["kind"] not in ("submit","handoff"):
        kind = "decision" if actor==lead and parent["kind"]=="block" else "reply"
        set_state(db,parent,"answered")
        if kind=="decision" and t["state"]=="waiting" and not pending("block",["pending","read"]):
            ledger.update(db,number,"working",text)
    elif action in ("accept","decline") and parent["kind"]=="handoff":
        if parent["state"]!="pending" or actor==assigned:
            raise ValueError(_local_text('relay.process_22'))
        accepting = action=="accept"
        if accepting:
            check_file(parent)
            workflow.check(db,number,"working")
            ledger.unbind(db,number)
            ledger.bind(db,number,actor,verified[actor],verified)
            assigned = actor
            db.execute("UPDATE desk_messages SET responsible=? WHERE id=?", (assigned,parent["id"]))
            ledger.update(db,number,"working",text)
        set_state(db,parent,"accepted" if accepting else "declined")
        kind = "reply"
    elif action in ("approve","return") and parent["kind"]=="submit" and actor==lead:
        if target!=assigned or t["state"]!="review":
            raise ValueError(_local_text('relay.process_24'))
        approve = action=="approve"
        if approve:
            check_file(parent)
        set_state(db,parent,"approved" if approve else "returned")
        if offer:
            set_state(db,offer,"approved" if approve else "accepted")
        ledger.update(db,number,"done" if approve else "working",text)
        kind = "decision"
    else:
        raise ValueError(_local_text('relay.process_23'))
    mid = db.execute("""INSERT INTO desk_messages(task,sender,recipient,responsible,kind,text,file,digest,
                       replyTo,state,nonce,proof) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                (number,actor,target,assigned,kind,text,doc,digest,parent["id"] if parent else None,
                 "pending",nonce,proof)).lastrowid
    if action == "approve":
        import thread_lifecycle
        thread_lifecycle.approved(db, assigned, parent["id"], number)
    if "batch" in req:
        import review_batches
        review_batches.bind(db,verified,req["batch"],"submit",mid,actor,number)
    return _summary(get(db,mid))

