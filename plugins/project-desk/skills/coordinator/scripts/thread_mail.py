"""Task-free notices. Only explicitly typed messages qualify for a subscription."""
from desk_catalog import native as _local_text
import argparse
from contextlib import closing
import hashlib
import json
import re
import sqlite3
from types import SimpleNamespace

import ledger
import lead_reports
import direct
import lifecycle
import membership
import portable
import relay
import threads


OPS = ("notice-send", "notice-ack", "notice-reply")
DENIED = _local_text('thread_mail.labels')
INVALID = _local_text('thread_mail.labels_2')
STALE = _local_text('thread_mail.labels_3')
CONFLICT = _local_text('thread_mail.labels_4')
FIELDS = "id,sender,recipient,text,utc,received"
STORED = FIELDS + ",nonce,reply_to,reply_ref"
PAGE = 100


def _exists(db):
    return db is not None and db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_notices'").fetchone()


def _linked(db):
    return "reply_to" in {r[1] for r in db.execute("PRAGMA table_info(desk_notices)")}


def _fields(db):
    # Pre-reply boards stay readable without a schema change on a read.
    return STORED if _linked(db) else FIELDS + ",nonce,NULL AS reply_to,NULL AS reply_ref"


def _prepare(db):
    # A notice has neither a task link nor an execution or acceptance state.
    db.execute("""CREATE TABLE IF NOT EXISTS desk_notices(
        id INTEGER PRIMARY KEY AUTOINCREMENT, sender TEXT NOT NULL, recipient TEXT NOT NULL,
        text TEXT NOT NULL, utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, received TEXT,
        nonce TEXT NOT NULL, reply_to INTEGER, reply_ref TEXT,
        UNIQUE(sender,nonce), CHECK(sender<>recipient))""")
    if not _linked(db):
        db.execute("ALTER TABLE desk_notices ADD COLUMN reply_to INTEGER")
        db.execute("ALTER TABLE desk_notices ADD COLUMN reply_ref TEXT")
    db.execute("CREATE INDEX IF NOT EXISTS desk_notice_inbox ON desk_notices(recipient,id)")
    db.execute("CREATE INDEX IF NOT EXISTS desk_notice_sent ON desk_notices(sender,id)")
    db.execute("""CREATE INDEX IF NOT EXISTS desk_notice_priority
                  ON desk_notices(recipient,(received IS NULL) DESC,id DESC)""")


def forget(db, tid):
    """A removed worker or retired Coordinator cannot pass mail to a later identity."""
    if _exists(db):
        if lead_reports.exists(db):
            db.execute("DELETE FROM desk_reports WHERE id IN (SELECT id FROM desk_notices WHERE sender=? OR recipient=?)",(tid,tid))
        if direct.exists(db):
            db.execute("DELETE FROM desk_direct WHERE id IN (SELECT id FROM desk_notices WHERE sender=? OR recipient=?)",(tid,tid))
        db.execute("DELETE FROM desk_notices WHERE sender=? OR recipient=?", (tid,tid))


def restore(current, saved):
    """Never resurrect a stale notice, lose an acknowledgement or reuse a visible ID."""
    if not _exists(saved) and not _exists(current):
        return
    _prepare(saved)
    if lead_reports.exists(saved):
        saved.execute("DELETE FROM desk_reports")
    if direct.exists(saved):
        saved.execute("DELETE FROM desk_direct")
    saved.execute("DELETE FROM desk_notices")
    if not _exists(current):
        return
    peers = ledger.member_ids(saved) & ledger.member_ids(current)
    peers.add(ledger.meta(current, "coordinator"))
    rows = current.execute("SELECT "+_fields(current)+" FROM desk_notices")
    saved.executemany("INSERT INTO desk_notices("+STORED+") VALUES (?,?,?,?,?,?,?,?,?)",
                       (tuple(r) for r in rows if r[1] in peers and r[2] in peers))
    direct.restore(current,saved)
    lead_reports.restore(current,saved)
    high = current.execute("SELECT seq FROM sqlite_sequence WHERE name='desk_notices'").fetchone()
    if high and not saved.execute("UPDATE sqlite_sequence SET seq=max(seq,?) WHERE name='desk_notices'",
                                  (high[0],)).rowcount:
        saved.execute("INSERT INTO sqlite_sequence(name,seq) VALUES('desk_notices',?)", (high[0],))


def _members(db, verified):
    owner = ledger.meta(db,"coordinator")
    if not verified or owner not in verified:
        raise ValueError(DENIED)
    people = {owner: "Coordinator"}
    for w in ledger.members(db):
        tid = w["id"]
        if tid in verified and not w["resolved"]:
            people[tid] = verified[tid] or w["label"]
    return people


def _ref(row):
    # A receipt, rename or pin must not change a reference. Neither a task
    # message with the same number nor a different incarnation may match.
    identity = [row[k] for k in ("id","sender","recipient","text","utc","nonce","reply_to","reply_ref")]
    return hashlib.sha256(json.dumps(["desk-notice", *identity], ensure_ascii=False).encode()).hexdigest()


def _view(row, people):
    public = {key:row[key] for key in FIELDS.split(",")}
    return dict(public, ref=_ref(row), senderName=people[row["sender"]], recipientName=people[row["recipient"]],
                state="received" if row["received"] else "pending")


def _views(db, actor, people, rows):
    # One bounded lookup for the page. Do not join recursively, scan earlier
    # pages, copy quoted content into storage or expand the viewer's scope.
    ids = {r["reply_to"] for r in rows if type(r["reply_to"]) is int and 0 < r["reply_to"] < r["id"]}
    parents = {}
    if ids:
        slots = ",".join("?" for _ in ids)
        parents = {p["id"]:p for p in db.execute(
            "SELECT "+STORED+" FROM desk_notices WHERE id IN ("+slots+") AND (sender=? OR recipient=?)",
            (*ids,actor,actor))}
    result = []
    special=direct.exists(db)
    for row in rows:
        item = _view(row,people)
        if special:
            direct.annotate(db,item)
        if row["reply_to"] is not None or row["reply_ref"] is not None:
            parent = parents.get(row["reply_to"])
            if (parent and parent["id"] < row["id"] and parent["sender"] == row["recipient"]
                    and parent["recipient"] == row["sender"] and row["reply_ref"] == _ref(parent)):
                item.update(replyTo=parent["id"], original=_view(parent,people))
                if special:
                    direct.annotate(db,item["original"])
            else:
                item["sourceUnavailable"] = True
        result.append(item)
    lead_reports.annotate(db,result)
    return result


def _item(db, actor, number, people):
    number = relay.identifier(number)
    row = _exists(db) and db.execute("SELECT "+_fields(db)+" FROM desk_notices WHERE id=? AND (sender=? OR recipient=?)",
                                    (number,actor,actor)).fetchone()
    if not row or row["sender"] not in people or row["recipient"] not in people:
        raise ValueError(STALE)
    return _views(db,actor,people,[row])[0]


def _page(db, actor, people, which, after=0, include_read=False, *, latest=False, limit=PAGE):
    if type(after) is not int or not 0<=after<2**63:
        raise ValueError(_local_text('thread_mail.page'))
    if not _exists(db):
        return []
    clauses = {"inbox":"recipient=?", "sent":"sender=?"}
    where = clauses[which]
    if which=="inbox" and not include_read:
        where+=" AND received IS NULL"
    order = "id"
    if latest:
        order = "(received IS NULL) DESC,id DESC" if which=="inbox" else "id DESC"
    rows = db.execute("SELECT "+_fields(db)+" FROM desk_notices WHERE "+where+" AND id>? ORDER BY "+order,
                      (actor,after))
    result=[]
    for row in rows:
        if row["sender"] in people and row["recipient"] in people:
            result.append(row)
            if len(result)==limit:
                break
    return result


def _list(db, actor, people, which, after=0, include_read=False):
    return _views(db,actor,people,_page(db, actor, people, which, after, include_read))


def summary(db, owner, workers, *, overflow=None, more=None):
    """Only the current Coordinator's own mail appears in the editor view."""
    ledger.require_lead(db)
    if owner!=ledger.actor() or not _exists(db):
        return []
    visible={w["id"]:w["label"] for w in workers if not w.get("resolved") and not w.get("unavailable")
             and not w.get("archived") and not w.get("nativeArchived")}
    people=_members(db,{**visible,owner:"Coordinator"})
    # Bound each direction independently. Never starve sent receipts under
    # a flood of pending mail, or include another member's private exchange.
    incoming = _page(db,owner,people,"inbox",include_read=True,latest=True,limit=PAGE+1)
    sent = _page(db,owner,people,"sent",latest=True,limit=PAGE+1)
    # One extra *visible* row is enough to distinguish exactly 100 from
    # 100+. The next receipt can be acknowledged even when the inbox is full.
    if more is not None and (len(incoming)>PAGE or len(sent)>PAGE):
        more.update(incoming=len(incoming)>PAGE, sent=len(sent)>PAGE,
                    pending=len(incoming)>PAGE and not incoming[PAGE]["received"])
    incoming, sent = incoming[:PAGE], sent[:PAGE]
    rows = sorted(incoming+sent, key=lambda r:(r["recipient"]==owner and not r["received"],r["id"]),
                  reverse=True)
    if sent and sent[0] not in rows[:PAGE]:
        rows.insert(PAGE-1, rows.pop(rows.index(sent[0])))
    items = _views(db,owner,people,rows)
    if overflow is not None:
        overflow.extend(items[PAGE:])
    return items[:PAGE]


def _write(db, actor, people, action, *, target=None, revision=None, text=None, key=None, number=None, ref=None, extra=None):
    if not db.in_transaction or actor!=ledger.actor() or actor not in people:
        raise ValueError(DENIED)
    ledger.check_root(db)
    ledger.require_dispatch(db)
    import lead_handoff
    if lead_handoff.pending(db):
        raise ValueError(STALE)
    ledger.check_handover(db,actor)
    reply_to = reply_ref = item = None
    extra=extra or {}
    if action in ("reply","ack"):
        item = _item(db,actor,number,people)
        if item["recipient"]!=actor:
            raise ValueError(DENIED)
        if target is not None or ref is not None and ref != item["ref"]:
            raise ValueError(STALE)
        target = item["sender"]
        ledger.check_handover(db,target)
        if action=="reply":
            if item.get("sourceUnavailable"):
                raise ValueError(STALE)
            reply_to,reply_ref = number,item["ref"]
    if action=="ack":
        if not item["received"]:
            db.execute("""UPDATE desk_notices SET received=CURRENT_TIMESTAMP
                          WHERE id=? AND recipient=? AND received IS NULL""",(number,actor))
        return _item(db,actor,number,people)
    if action not in ("send","reply","ask","decision-request","report") or not isinstance(target,str) or target==actor or target not in people:
        raise ValueError(DENIED)
    if action=="report":
        if target!=ledger.meta(db,"coordinator") or extra:
            raise ValueError(DENIED)
        import operations
        if any(row["source"]=="direct" and row["worker"]==operations.identity(actor)
               for row in operations.active(db,target)):
            raise ValueError(DENIED)
    kind=direct.intent(db,actor,target,action,item,extra.get("choice"))
    if not isinstance(key,str) or not re.fullmatch(r"[a-zA-Z0-9_-]{8,90}",key):
        raise ValueError(_local_text('thread_mail.write'))
    try:
        validated=portable._field(text,2000,multiline=True)
        if kind not in ("ask","answer"):
            text=validated
    except ValueError:
        raise ValueError(INVALID) from None
    if action!="reply":
        ledger.check_handover(db,target)
    _prepare(db)
    nonce=hashlib.sha256(key.encode("ascii")).hexdigest()
    old=db.execute("SELECT id,recipient,text,reply_to,reply_ref FROM desk_notices WHERE sender=? AND nonce=?",
                   (actor,nonce)).fetchone()
    if old:
        if (old["recipient"],old["text"],old["reply_to"],old["reply_ref"])!=(target,text,reply_to,reply_ref):
            raise ValueError(CONFLICT)
        direct.check_duplicate(db,old["id"],kind,extra)
        if (action=="report")!=bool(lead_reports.metadata(db,old["id"])):
            raise ValueError(CONFLICT)
        return _item(db,actor,old["id"],people)
    if revision is not None and (type(revision) is not int or ledger._linked_worker(db,target)["revision"]!=revision):
        raise ValueError(STALE)
    result=db.execute("INSERT INTO desk_notices(sender,recipient,text,nonce,reply_to,reply_ref) VALUES (?,?,?,?,?,?)",
                      (actor,target,text,nonce,reply_to,reply_ref))
    if kind:
        direct.record(db,result.lastrowid,kind,reply_to,extra)
    elif action=="report":
        lead_reports.record(db,result.lastrowid)
    return _item(db,actor,result.lastrowid,people)


def process(db,server,req,editor):
    if editor is not True:
        raise ValueError(DENIED)
    server.lifecycle._admin(db,server,editor)
    op=req.get("op")
    fields={"notice-send":{"op","target","revision","text","key"},
            "notice-reply":{"op","id","ref","revision","text","key"},
            "notice-ack":{"op","id"} | ({"ref"} if "ref" in req else set())}
    if (op not in OPS or set(req)!=fields[op] or "revision" in req and type(req["revision"]) is not int
            or "ref" in req and (not isinstance(req["ref"],str) or not re.fullmatch("[0-9a-f]{64}",req["ref"]))):
        raise ValueError(DENIED)
    verified=server.directory.read(force=True)
    db.execute("BEGIN IMMEDIATE")
    server.lifecycle._admin(db,server,editor)
    people=_members(db,verified)
    if op=="notice-send":
        return _write(db,server.owner,people,"send",target=req["target"],revision=req["revision"],
                      text=req["text"],key=req["key"])
    if op=="notice-reply":
        return _write(db,server.owner,people,"reply",number=req["id"],ref=req["ref"],revision=req["revision"],
                      text=req["text"],key=req["key"])
    return _write(db,server.owner,people,"ack",number=req["id"],ref=req.get("ref"))


def run(db,args):
    ledger.check_root(db)
    actor,owner=ledger.actor(),ledger.meta(db,"coordinator")
    board=lifecycle._board(db)
    project_revision=ledger.meta(db,"project-revision")
    initial=ledger._linked_worker(db,actor)["revision"] if actor!=owner else None
    writing=args.command in ("send","reply","ack","ask","report","decision-request","decision-choose")
    if writing:
        ledger.require_dispatch(db)
    if args.command in ("send","ask"):
        target=owner if args.target=="lead" else args.target
        revision=None if target==owner else ledger._linked_worker(db,target)["revision"]
    if args.command in ("reply","ack"):
        # Bind the CLI selection before a potentially slow directory lookup.
        number=relay.identifier(args.id)
        row=_exists(db) and db.execute("SELECT "+_fields(db)+" FROM desk_notices WHERE id=? AND recipient=?",
                                      (number,actor)).fetchone()
        if not row:
            raise ValueError(STALE)
        ref=_ref(row)
        if getattr(args,"ref",None) not in (None,ref):
            raise ValueError(STALE)
        revision=None if row["sender"]==owner else ledger._linked_worker(db,row["sender"])["revision"]
    import pair_queue
    # A readable directory cannot replace the foreground call and queue receipt.
    verified=None
    if not getattr(args,"paired",False):
        try:
            verified=threads.project_threads()
        except (threads.DirectoryConflict,threads.ReplyMismatch):
            raise
        except ValueError:
            if actor==owner:
                raise
    if verified is None:
        verified=membership.request(db,actor,SimpleNamespace(command="notify",action=args.command,
                                    number=getattr(args,"id",None),ref=getattr(args,"ref",None)))
    db.execute("BEGIN IMMEDIATE" if writing or isinstance(verified,pair_queue.BoundMail) else "BEGIN")
    ledger.check_root(db)
    if (actor!=ledger.actor() or owner!=ledger.meta(db,"coordinator") or lifecycle._board(db)!=board
            or ledger.meta(db,"project-revision")!=project_revision):
        raise ValueError(STALE)
    relay.active(db,actor,verified)
    if actor!=owner and initial!=ledger._linked_worker(db,actor)["revision"]:
        raise ValueError(STALE)
    people=_members(db,verified)
    direct.thread_pair.check_turn(db,actor,args,people,verified)
    if args.command=="report":
        return _write(db,actor,people,"report",target=owner,text=args.text,key=args.key)
    if args.command=="decision-request":
        return _write(db,actor,people,args.command,target=owner,text=args.question,key=args.key,
                      extra=direct.spec(args.summary,args.option))
    if args.command=="decision-choose":
        return direct.choose(db,actor,people,args.id,args.choice,args.ref)
    if args.command=="decision-list":
        return direct.roots(db,people,"decision",actor,args.after,pending=not args.all)
    if args.command=="decision-show":
        item=_item(db,actor,args.id,people)
        if item.get("kind")!="decision" or args.ref and args.ref!=item["choiceRef"]:
            raise ValueError(STALE)
        return item
    if args.command=="members":
        result=[]
        for tid,label in people.items():
            if tid==actor:
                continue
            try:
                ledger.check_handover(db,tid)
            except ValueError:
                continue
            result.append(dict(id=tid,label=label,coordinator=tid==owner))
        return result
    if args.command in ("inbox","sent"):
        return _list(db,actor,people,args.command,args.after,getattr(args,"all",False))
    if args.command=="conversation":
        return direct.history(db,people,actor,peer=args.peer,before=args.before,ref=args.ref)
    if args.command=="show":
        item=_item(db,actor,args.id,people)
        if getattr(args,"ref",None) not in (None,item["ref"]):
            raise ValueError(STALE)
        return item
    if args.command in ("send","ask"):
        return _write(db,actor,people,args.command,target=target,revision=revision,text=args.text,key=args.key)
    if args.command=="reply":
        return _write(db,actor,people,"reply",number=number,ref=ref,revision=revision,text=args.text,key=args.key)
    if args.command=="ack":
        if revision is not None and ledger._linked_worker(db,row["sender"])["revision"]!=revision:
            raise ValueError(STALE)
        return _write(db,actor,people,"ack",number=number,ref=ref)
    raise ValueError(DENIED)


def main(argv):
    parser=argparse.ArgumentParser(prog="desk.py notify",allow_abbrev=False)
    sub=parser.add_subparsers(dest="command",required=True)
    sub.add_parser("members",help=_local_text('thread_mail.main'))
    conversation=sub.add_parser("conversation",help=_local_text('thread_mail.conversation'),allow_abbrev=False)
    conversation.add_argument("peer")
    conversation.add_argument("--before",type=int,help=_local_text('thread_mail.before'))
    conversation.add_argument("--ref",help=_local_text('thread_mail.main_11'))
    send=sub.add_parser("send",help=_local_text('thread_mail.main_2'),allow_abbrev=False)
    send.add_argument("target",help=_local_text('thread_mail.main_3'))
    send.add_argument("text",help=_local_text('thread_mail.main_4'))
    send.add_argument("--key",required=True,help=_local_text('thread_mail.main_5'))
    report=sub.add_parser("report",help=_local_text("report.send"),allow_abbrev=False)
    report.add_argument("text")
    report.add_argument("--key",required=True)
    inspect=sub.add_parser("inspect-report",help=_local_text("report.inspect"),allow_abbrev=False)
    inspect.add_argument("id",type=int)
    inspect.add_argument("--ref",required=True)
    ask=sub.add_parser("ask",help=_local_text('thread_mail.main_6'),allow_abbrev=False)
    ask.add_argument("target",help=_local_text('thread_mail.main_7'))
    ask.add_argument("text",help=_local_text('thread_mail.main_8'))
    ask.add_argument("--key",required=True)
    reply=sub.add_parser("reply",help=_local_text('thread_mail.main_9'),allow_abbrev=False)
    reply.add_argument("id",type=int,help=_local_text('thread_mail.main_10'))
    reply.add_argument("text",help=_local_text('thread_mail.main_4'))
    reply.add_argument("--key",required=True,help=_local_text('thread_mail.main_5'))
    reply.add_argument("--ref",help=_local_text('thread_mail.main_11'))
    reply.add_argument("--paired",action="store_true",help=argparse.SUPPRESS)
    for name,help_text in (("inbox",_local_text('thread_mail.main_12')),("sent",_local_text('thread_mail.main_13'))):
        cmd=sub.add_parser(name,help=help_text,allow_abbrev=False)
        cmd.add_argument("--after",type=int,default=0,help=_local_text('thread_mail.main_16'))
        if name=="inbox":
            cmd.add_argument("--all",action="store_true",help=_local_text('thread_mail.main_17'))
    for name,help_text in (("show",_local_text('thread_mail.main_14')),("ack",_local_text('thread_mail.main_15'))):
        subcommand=sub.add_parser(name,help=help_text)
        subcommand.add_argument("id",type=int)
        if name=="show":
            subcommand.add_argument("--ref")
            subcommand.add_argument("--paired",action="store_true",help=argparse.SUPPRESS)
    args=parser.parse_args(argv)
    try:
        if args.command=="inspect-report":
            print(json.dumps(lead_reports.inspect(args.id,args.ref),ensure_ascii=False))
            return
        with closing(ledger.connect()) as db,db:
            result=run(db,args)
        print(json.dumps(result,ensure_ascii=False))
    except (ValueError,OSError,sqlite3.Error,OverflowError) as exc:
        parser.error(str(exc))
