"""Explicit question and decision metadata on task-free notices.

Ordinary notices remain private and never trigger delivery. Every answer is a
new notice in the opposite direction and has its own independent receipt.
"""
from desk_catalog import native as _local_text
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import shlex
import sqlite3
import time

import channel
import ledger
import lifecycle
import operations
import portable
import relay
import thread_pair

STALE=_local_text('direct.labels')
DENIED=_local_text('direct.labels_2')
LIMIT=100


def exists(db):
    return db is not None and db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_direct'").fetchone()


def prepare(db):
    db.execute("""CREATE TABLE IF NOT EXISTS desk_direct(
        id INTEGER PRIMARY KEY REFERENCES desk_notices(id) ON DELETE CASCADE,
        ref TEXT NOT NULL, kind TEXT NOT NULL, parent INTEGER UNIQUE REFERENCES desk_direct(id) ON DELETE CASCADE,
        extra TEXT NOT NULL, wake TEXT, CHECK(kind IN ('ask','answer','decision','choice')))""")
    db.execute("CREATE INDEX IF NOT EXISTS desk_direct_feed ON desk_direct(kind,wake,id)")


def restore(current,saved):
    if exists(current):
        prepare(saved)
        for row in current.execute("SELECT id,ref,kind,parent,extra,wake FROM desk_direct ORDER BY id"):
            if not saved.execute("SELECT 1 FROM desk_notices WHERE id=?",(row[0],)).fetchone():
                continue
            # A restored board has neither the pair nor its active queue slots.
            values=tuple(row)
            if values[-1]=="queued":
                values=(*values[:-1],"unknown")
            saved.execute("INSERT INTO desk_direct VALUES(?,?,?,?,?,?)",values)


def spec(summary,options):
    if not isinstance(options,list) or not 2<=len(options)<=4:
        raise ValueError(_local_text('direct.spec'))
    summary=portable._field(summary,500,multiline=True)
    choices=[]
    for option in options:
        if not isinstance(option,list) or len(option)!=2:
            raise ValueError(_local_text('direct.spec_3'))
        choices.append(dict(label=portable._field(option[0],64),detail=portable._field(option[1],300,multiline=True)))
    if len({o["label"].casefold() for o in choices})!=len(choices):
        raise ValueError(_local_text('direct.spec_2'))
    return dict(summary=summary,options=choices)


def _meta(db,number):
    return db.execute("SELECT * FROM desk_direct WHERE id=?",(number,)).fetchone() if exists(db) else None


def _fingerprint(*parts):
    return hashlib.sha256(json.dumps(parts,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def annotate(db,item):
    meta=_meta(db,item["id"])
    if not meta:
        return
    if meta["ref"]!=item["ref"]:
        raise ValueError(STALE)
    kind=item["kind"]=meta["kind"]
    item["delivery"]=meta["wake"]
    if kind in ("ask","answer","choice") and meta["wake"] in ("sent","processed"):
        turn=json.loads(meta["extra"]).get("wakeTurn")
        if isinstance(turn,str) and turn:
            item["wakeTurn"]=turn
    if meta["parent"]:
        item["parent"]=meta["parent"]
        return
    answer=db.execute("""SELECT n.*,d.ref AS bound,d.kind,d.extra,d.wake FROM desk_direct d
        JOIN desk_notices n ON n.id=d.id WHERE d.parent=?""",(item["id"],)).fetchone()
    if kind=="decision":
        extra=json.loads(meta["extra"])
        item.update(summary=extra["summary"],options=extra["options"])
        item["choiceRef"]=_fingerprint(lifecycle._board(db),ledger.meta(db,"project-revision"),
            item["ref"],extra,ledger._linked_worker(db,item["sender"])["revision"])
    item["response"]="pending"
    if answer:
        import thread_mail
        if (answer["sender"]!=item["recipient"] or answer["recipient"]!=item["sender"] or
                answer["reply_ref"]!=item["ref"] or answer["reply_to"]!=item["id"] or
                answer["bound"]!=thread_mail._ref(answer) or
                answer["kind"]!=("choice" if kind=="decision" else "answer")):
            raise ValueError(STALE)
        item.update(answerId=answer["id"],answer=answer["text"],answered=answer["utc"],
                    answerReceived=answer["received"],answerDelivery=answer["wake"])
        if kind=="ask":
            item["answerRef"]=answer["bound"]
            if answer["wake"] in ("sent","processed"):
                turn=json.loads(answer["extra"]).get("wakeTurn")
                if isinstance(turn,str) and turn:
                    item["answerWakeTurn"]=turn
        if kind=="decision":
            item["choice"]=json.loads(answer["extra"])["choice"]
            item["response"]="selected" if item["choice"] else "declined"
        else:
            item["response"]="answered"


def intent(db,actor,target,action,item,choice):
    owner=ledger.meta(db,"coordinator")
    if action in ("ask","decision-request"):
        if actor==owner or (target==owner)!=(action=="decision-request"):
            raise ValueError(DENIED)
        if any(r["source"]=="direct" and r["worker"]==operations.identity(actor)
               for r in operations.active(db,owner)):
            raise ValueError(_local_text('direct.intent'))
        return "ask" if action=="ask" else "decision"
    if action=="reply" and item and item.get("kind"):
        if item["kind"]=="ask" and actor!=owner and target!=owner and choice is None:
            return "answer"
        if item["kind"]=="decision" and actor==owner and choice is not None:
            return "choice"
        raise ValueError(DENIED)


def check_duplicate(db,number,kind,extra):
    meta=_meta(db,number)
    saved=json.loads(meta["extra"]) if meta else {}
    if kind in ("ask","answer","choice"):
        saved.pop("wakeTurn",None)
        saved.pop("pairEpoch",None)
        saved.pop("queueBinding",None)
        saved.pop("readTurn",None)
    if (meta["kind"] if meta else None)!=kind or meta and saved!=extra:
        raise ValueError(STALE)


def record(db,number,kind,parent,extra):
    import thread_mail
    prepare(db)
    row=db.execute("SELECT * FROM desk_notices WHERE id=?",(number,)).fetchone()
    if parent and db.execute("SELECT 1 FROM desk_direct WHERE parent=?",(parent,)).fetchone():
        raise ValueError(_local_text('direct.record'))
    db.execute("INSERT INTO desk_direct(id,ref,kind,parent,extra) VALUES(?,?,?,?,?)",
               (number,thread_mail._ref(row),kind,parent,json.dumps(extra,ensure_ascii=False)))


def roots(db,people,kind,actor=None,after=0,*,pending=False,limit=LIMIT,sender=None,offset=0):
    import thread_mail
    if type(after) is not int or not 0<=after<2**63:
        raise ValueError(STALE)
    if not exists(db):
        return []
    args=[kind,after]
    query="""SELECT n.* FROM desk_direct d JOIN desk_notices n ON n.id=d.id
        LEFT JOIN desk_direct a ON a.parent=d.id WHERE d.kind=? AND d.id>?"""
    if actor:
        query+=" AND (n.sender=? OR n.recipient=?)"
        args.extend((actor,actor))
    if sender is not None:
        query+=" AND n.sender=?"
        args.append(sender)
    if pending:
        query+=" AND a.id IS NULL"
    query+=" ORDER BY d.id" if actor else " ORDER BY (a.id IS NULL) DESC,d.id DESC"
    results=[]
    for row in db.execute(query,args):
        if row["sender"] not in people or row["recipient"] not in people:
            continue
        if (kind=="decision")!=(row["recipient"]==ledger.meta(db,"coordinator")):
            continue
        if offset:
            offset-=1
            continue
        item=thread_mail._view(row,people)
        annotate(db,item)
        results.append(item)
        if len(results)>=limit:
            break
    return results


def decision_window(db,owner,people):
    """Count only live sources. Keep the response bounded by roster size, not backlog."""
    counts={}
    digest=hashlib.sha256()
    if exists(db):
        for row in db.execute("""SELECT d.id,d.ref,n.sender,w.revision
            FROM desk_direct d JOIN desk_notices n ON n.id=d.id
            JOIN workers w ON w.id=n.sender
            WHERE d.kind='decision' AND n.recipient=?
            AND NOT EXISTS (SELECT 1 FROM desk_direct a WHERE a.parent=d.id)
            ORDER BY d.id DESC""",(owner,)):
            tid=row["sender"]
            if tid not in people or tid==owner:
                continue
            counts[tid]=counts.get(tid,0)+1
            digest.update(json.dumps(list(row)).encode())
    ref=_fingerprint(owner,lifecycle._board(db),ledger.meta(db,"project-revision"),digest.hexdigest())
    return dict(total=sum(counts.values()),byThread=counts,ref=ref,size=LIMIT)


def decision_page(db,server,req,editor):
    """A changing set invalidates every offset. Never mix two snapshots or acknowledge a card."""
    import thread_mail
    server.lifecycle._admin(db,server,editor)
    if (set(req)!={"op","ref","offset","thread"} or type(req["offset"]) is not int
            or req["offset"]<0 or req["offset"]%LIMIT or
            req["thread"] is not None and not isinstance(req["thread"],str)):
        raise ValueError(STALE)
    verified=server.directory.read(force=True)
    db.execute("BEGIN")
    server.lifecycle._admin(db,server,editor)
    people=thread_mail._members(db,verified)
    window=decision_window(db,server.owner,people)
    thread=req["thread"]
    count=window["total"] if thread is None else window["byThread"].get(thread,0)
    if req["ref"]!=window["ref"] or req["offset"]>=count:
        raise ValueError(STALE)
    cards=roots(db,people,"decision",pending=True,sender=thread,offset=req["offset"])
    if len(cards)!=min(LIMIT,count-req["offset"]):
        raise ValueError(STALE)
    return dict(ref=window["ref"],thread=thread,offset=req["offset"],total=count,cards=cards)


def summary(db,owner,workers):
    import thread_mail
    ledger.require_lead(db)
    visible={w["id"]:w["label"] for w in workers if not any(
        w.get(k) for k in ("resolved","unavailable","nativeArchived","archived"))}
    people=thread_mail._members(db,{**visible,owner:"Coordinator"})
    questions=roots(db,people,"ask",limit=LIMIT+1)
    cards=roots(db,people,"decision",limit=LIMIT+1)
    return dict(threadQuestions=questions[:LIMIT],threadQuestionsMore=len(questions)>LIMIT,
                decisionRequests=cards[:LIMIT],decisionRequestsMore=len(cards)>LIMIT,
                decisionWindow=decision_window(db,owner,people))


def history(db,people,actor,*,peer=None,before=None,ref=None):
    """Page by immutable question ID. A reply is always returned with its question."""
    import thread_mail
    owner=ledger.meta(db,"coordinator")
    if (actor not in people or actor==owner or peer is not None and
            (not isinstance(peer,str) or peer not in people or peer in (owner,actor))):
        raise ValueError(DENIED)
    if before is not None or ref is not None:
        anchor=thread_mail._item(db,actor,relay.identifier(before),people)
        if (anchor.get("kind")!="ask" or anchor["ref"]!=ref
                or peer is not None and peer not in (anchor["sender"],anchor["recipient"])):
            raise ValueError(STALE)
    rows=[]
    if exists(db):
        args=[actor,actor]
        query="""SELECT n.* FROM desk_direct d JOIN desk_notices n ON n.id=d.id
                 WHERE d.kind='ask' AND (n.sender=? OR n.recipient=?)"""
        if peer is not None:
            query+=" AND (n.sender=? OR n.recipient=?)"
            args.extend((peer,peer))
        if before is not None:
            query+=" AND d.id<?"
            args.append(before)
        for row in db.execute(query+" ORDER BY d.id DESC",args):
            if any(row[k] not in people or row[k]==owner for k in ("sender","recipient")):
                continue
            entry=thread_mail._view(row,people)
            annotate(db,entry)
            rows.append(entry)
            if len(rows)>LIMIT:
                break
    return dict(thread=actor,questions=rows[:LIMIT],more=len(rows)>LIMIT)


def read_history(db,server,req,editor):
    import thread_mail
    server.lifecycle._admin(db,server,editor)
    fields={"op","thread","revision"}
    if (set(req) not in (fields,fields|{"before","ref"}) or type(req["revision"]) is not int
            or not isinstance(req["thread"],str) or "before" in req and type(req["before"]) is not int):
        raise ValueError(STALE)
    verified=server.directory.read(force=True)
    db.execute("BEGIN")
    server.lifecycle._admin(db,server,editor)
    tid=req["thread"]
    people=thread_mail._members(db,verified)
    if ledger.worker(db,tid,verified)["revision"]!=req["revision"]:
        raise ValueError(STALE)
    return history(db,people,tid,before=req.get("before"),ref=req.get("ref"))


def choose(db,actor,people,number,choice,ref):
    import thread_mail
    ledger.require_lead(db)
    item=thread_mail._item(db,actor,number,people)
    if (item.get("kind")!="decision" or item["recipient"]!=actor or item["choiceRef"]!=ref or
            type(choice) is not int or not 0<=choice<=len(item["options"])):
        raise ValueError(STALE)
    if item["response"]!="pending" and item["choice"]!=choice:
        raise ValueError(STALE)
    if choice:
        text=_local_text('direct.choose_2')+str(choice)+" · "+item["options"][choice-1]["label"]
    else:
        text=_local_text('direct.choose')
    thread_mail._write(db,actor,people,"reply",number=number,ref=item["ref"],text=text,
                       key="decision-"+_fingerprint(item["ref"],choice),extra=dict(choice=choice))
    return thread_mail._item(db,actor,number,people)


def process(db,server,req,editor):
    import thread_mail
    server.lifecycle._admin(db,server,editor)
    if set(req)!={"op","id","choice","ref"}:
        raise ValueError(STALE)
    verified=server.directory.read(force=True)
    db.execute("BEGIN IMMEDIATE")
    server.lifecycle._admin(db,server,editor)
    people=thread_mail._members(db,verified)
    return choose(db,server.owner,people,req["id"],req["choice"],req["ref"])


def pending_decisions(db,owner,after):
    import thread_mail
    if exists(db):
        for row in db.execute("""SELECT d.ref,n.* FROM desk_direct d
                JOIN desk_notices n ON n.id=d.id
                WHERE d.kind='decision' AND d.id>? AND n.recipient=?
                AND NOT EXISTS(SELECT 1 FROM desk_direct a WHERE a.parent=d.id)
                ORDER BY d.id""",(after,owner)):
            if row["ref"]==thread_mail._ref(row):
                yield ("decision",relay.identifier(row["id"]),row["sender"],None)


def _command():
    return "python3 -B "+shlex.quote(str(Path(__file__).with_name("desk.py")))


def inspect(number,ref):
    """Read a single wake-bound pending request, without a roster or write capability."""
    import lead_handoff
    import thread_mail
    relay.identifier(number)
    path=ledger.DB
    if (path.parent.is_symlink() or path.is_symlink() or not path.is_file() or path.stat().st_nlink!=1):
        raise ValueError(STALE)
    with closing(sqlite3.connect(path.absolute().as_uri()+"?mode=ro",uri=True,timeout=2)) as db:
        db.row_factory=sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        ledger.check_root(db)
        ledger.require_lead(db)
        ledger.require_dispatch(db)
        owner=ledger.actor()
        people=thread_mail._members(db,{t:"" for t in ledger.member_ids(db)|{owner}})
        item=thread_mail._item(db,owner,number,people)
        if (item.get("kind")!="decision" or item["recipient"]!=owner or item["response"]!="pending"
                or item["choiceRef"]!=ref or lead_handoff.pending(db)):
            raise ValueError(STALE)
        ledger.check_handover(db,item["sender"])
        return dict(item,nativeVerified=False,note=_local_text('direct.inspect'))


def decision_prompt(db,number,*,desktop=False):
    import thread_mail
    owner=ledger.actor()
    item=thread_mail._item(db,owner,number,{owner:"",**{t:"" for t in ledger.member_ids(db)}})
    if item.get("kind")!="decision" or item["recipient"]!=owner or item["response"]!="pending":
        raise ValueError(STALE)
    check=(_local_text('direct.decision_prompt_8')+_command()+" decision show "+str(number)+
            " --ref "+item["choiceRef"]+_local_text('direct.decision_prompt'))
    fallback=(_local_text('direct.decision_prompt_4')+str(number)+_local_text('direct.decision_prompt_2'))
    if not desktop:
        # _ReviewTurn cannot present an interactive question to the user.
        return check+_local_text('direct.decision_prompt_5')+fallback
    return (check+_local_text('direct.decision_prompt_7')+fallback+
            _local_text('direct.decision_prompt_6')+str(number)+
            _local_text('direct.decision_prompt_3'))


def _prompt(kind,number,ref):
    question=kind=="ask"
    return (_local_text('direct.prompt_8')+(_local_text('direct.prompt_9') if question else _local_text('direct.prompt_10'))+_local_text('direct.prompt_7')+
            _command()+" notify show "+str(number)+" --ref "+ref+
            _local_text('direct.prompt_2')+
            (_local_text('direct.prompt_6')+str(number)+
             _local_text('direct.prompt_5')+ref+_local_text('direct.prompt_4') if question else
             _local_text('direct.prompt_3'))+
            _local_text('direct.prompt')+
            (_local_text('direct.display_question') if question else
             _local_text('direct.display_answer') if kind=="answer" else ""))


def exchange(item):
    """Only these participants and this exact exchange can enter the wake."""
    def entry(row):
        return {key:row[key] for key in ("id","utc","sender","senderName","recipient","recipientName","text")}
    if item["kind"]=="ask":
        return dict(question=entry(item))
    if item["kind"]=="answer":
        source=item["original"]
        if (source.get("kind")!="ask" or source["id"]!=item["parent"]
                or source.get("answerRef")!=item["ref"]):
            raise ValueError(STALE)
        return dict(question=entry(source),answer=entry(item))


def _eligible(db,after,targets):
    marks=",".join("?" for _ in targets)
    return db.execute("""SELECT d.id,d.ref,d.kind,n.sender,n.recipient,w.revision
        FROM desk_direct d JOIN desk_notices n ON n.id=d.id JOIN workers w ON w.id=n.recipient
        WHERE d.id>? AND d.wake IS NULL AND d.kind IN ('ask','answer','choice')
        AND w.resolved=0 AND n.recipient IN ("""+marks+""")
        AND NOT EXISTS (SELECT 1 FROM desk_direct a WHERE a.parent=d.id)
        ORDER BY d.id""",(after,*targets))


def tick(db,server,wake,serial,targets,*,pair=None):
    """Only an explicit pair may use the reference-only desktop path."""
    import lead_handoff
    import thread_mail
    if not exists(db) or not targets or lead_handoff.pending(db):
        return False
    owner=server.owner
    candidates=thread_pair.eligible(db,pair) if pair else _eligible(db,wake.direct_after,targets)
    waiting = set()
    for number,ref,kind,sender,tid,rev in list(candidates or ()):
        # A backoff or unavailable writer must not let the next message
        # overtake this one. Other conversations can still make progress.
        if (sender, tid) in waiting:
            continue
        waiting.add((sender, tid))
        with wake.lock:
            if (targets[tid]!=rev or time.monotonic()<wake.retry.get(-number,0)
                    or time.monotonic()-wake.last.get(tid,-100)<20):
                continue
        if server.chats.hub.active(tid):
            continue

        def check_permit():
            if not pair:
                with wake.lock:
                    wake._check(serial)

        @operations.DeliveryAttempt
        def validate(verified,expected="unknown"):
            check_permit()
            ledger.check_root(db)
            ledger.require_lead(db)
            ledger.require_dispatch(db)
            if not verified or owner!=ledger.actor() or owner not in verified or lead_handoff.pending(db):
                raise ValueError(STALE)
            if hasattr(server,"lifecycle"):
                server.lifecycle.check_board(db)
            for who in (tid,sender):
                relay.active(db,who,verified)
                ledger.check_handover(db,who)
            if ledger.worker(db,tid,verified)["revision"]!=rev:
                raise ValueError(STALE)
            item=thread_mail._item(db,tid,number,thread_mail._members(db,verified))
            if (item.get("kind")!=kind or item.get("delivery")!=expected or item["recipient"]!=tid
                    or item["sender"]!=sender or item["ref"]!=ref or item.get("sourceUnavailable")
                    or kind=="ask" and item.get("response")!="pending"
                    or kind!="ask" and item.get("original",{}).get("answerId")!=number):
                raise ValueError(STALE)
            if pair:
                thread_pair.validate(db,pair,verified,item)
            validate.mail_binding=(number,ref)
            validate.exchange=exchange(item)
        validate.check_permit = check_permit
        validate.pair=pair
        if pair:
            with wake.lock:
                validate.desktop=wake.pair_wait.get((pair["epoch"],number))=="desktop"
        def report(note,delay=45,reason=None):
            if not pair:
                wake._report(serial,-number,note,delay)
            else:
                with wake.lock:
                    wake.retry[-number]=time.monotonic()+delay
                    key=pair["epoch"],number
                    wake.pair_wait.pop(key,None)
                    if reason:
                        wake.pair_wait[key]=reason
                        if len(wake.pair_wait)>64:
                            wake.pair_wait.pop(next(iter(wake.pair_wait)))
        reserved=False
        try:
            with db:
                status=server.chats.request(db,owner,tid,rev,limit=1)
            if status.get("status")!="completed" or not status.get("ticket") or not status.get("paginated"):
                reason="busy" if status.get("runtime")=="active" or status.get("queued") else "check"
                report(_local_text('direct.tick_2'),6,reason)
                continue
            verified=server.directory.read(force=True)
            if not verified:
                # No reservation and no submission. A future tick must select
                # the notice again and recheck the grant and both participants.
                report(_local_text('direct.tick_5'),6,"check")
                return True
            with db:
                db.execute("BEGIN IMMEDIATE")
                validate(verified,None)
                if getattr(server.chats,"managed",False) is True:
                    operations.ensure(db,owner,tid)
                if db.execute("UPDATE desk_direct SET wake='unknown' WHERE id=? AND ref=? AND wake IS NULL",
                              (number,ref)).rowcount!=1:
                    raise ValueError(STALE)
                if pair:
                    with wake.lock:
                        wake.pair_wait[pair["epoch"],number]="checking"
            reserved=True
            with db:
                result=server.chats.request(db,owner,tid,rev,text=_prompt(kind,number,ref),token=status["ticket"],
                    realtime=True,before_send=validate,automatic=True,source="direct",allow_auto=False)
                validate.submitted = True
                if pair and result==dict(queued=True,paired=True):
                    validate(verified,"queued")
                    report(_local_text('direct.tick'))
                    return True
                live=result.get("live") or {}
                turn=live.get("turn")
                if (result.get("queued") is not False or not isinstance(turn,str) or not turn
                        or live.get("threadId",tid)!=tid):
                    raise ValueError(STALE)
                extra=json.loads(_meta(db,number)["extra"])
                extra["wakeTurn"]=turn
                if pair:
                    extra["pairEpoch"]=pair["epoch"]
                if db.execute("""UPDATE desk_direct SET wake='sent',extra=?
                    WHERE id=? AND ref=? AND wake='unknown'""",(json.dumps(extra),number,ref)).rowcount != 1:
                    raise ValueError(STALE)
            report(_local_text('direct.tick'))
        except (ValueError, OSError, sqlite3.Error, EOFError, RuntimeError, KeyError, TypeError, AttributeError) as exc:
            # The reservation was committed separately. Only the original
            # preflight may release it, never a later observer or a restart.
            if reserved and not validate.submitted:
                with db:
                    db.execute("BEGIN IMMEDIATE")
                    operations.check(db, owner)
                    if hasattr(server, "lifecycle"):
                        server.lifecycle.check_board(db)
                    released = db.execute("""UPDATE desk_direct SET wake=NULL
                        WHERE id=? AND ref=? AND wake='unknown'""", (number, ref)).rowcount
                reserved = not released
            if reserved:
                report(_local_text('direct.tick_4'))
            elif isinstance(exc, channel.Occupied):
                blocked=getattr(validate,"blocked",False)
                report(_local_text('direct.tick_3'),45 if blocked else 6,"access" if blocked else "desktop")
            else:
                report(_local_text('direct.tick_5'),6 if isinstance(exc,operations.SlotBusy) else 45,"check")
        finally:
            if reserved:
                with wake.lock:
                    if pair:
                        wake.last[tid]=time.monotonic()
                    elif wake.serial==serial:
                        wake.last[tid]=time.monotonic()
                        wake.used+=1
        return True
    return False


def main(argv):
    import thread_mail
    parser=argparse.ArgumentParser(prog="desk.py decision",allow_abbrev=False)
    sub=parser.add_subparsers(dest="command",required=True)
    request=sub.add_parser("request",help=_local_text('direct.main'),allow_abbrev=False)
    request.add_argument("summary")
    request.add_argument("question")
    request.add_argument("--option",nargs=2,metavar=(_local_text('direct.main_8'),_local_text('direct.main_9')),action="append",required=True)
    request.add_argument("--key",required=True)
    listing=sub.add_parser("list",help=_local_text('direct.main_2'))
    listing.add_argument("--all",action="store_true",help=_local_text('direct.main_3'))
    listing.add_argument("--after",type=int,default=0)
    for name,note in (("show",_local_text('direct.main_4')),("inspect",_local_text('direct.main_5')),
                      ("choose",_local_text('direct.main_6')),
                      ("decline",_local_text('direct.main_7'))):
        op=sub.add_parser(name,help=note,allow_abbrev=False)
        op.add_argument("id",type=int)
        op.add_argument("--ref",required=name!="show",help=_local_text('direct.main_10'))
        if name=="choose":
            op.add_argument("choice",type=int,choices=range(1,5))
    args=parser.parse_args(argv)
    if args.command=="decline":
        args.command="choose"
        args.choice=0
    args.command="decision-"+args.command
    try:
        if args.command=="decision-inspect":
            result=inspect(args.id,args.ref)
        else:
            with closing(ledger.connect()) as db,db:
                result=thread_mail.run(db,args)
        print(json.dumps(result,ensure_ascii=False))
    except (ValueError,OSError,sqlite3.Error,OverflowError) as exc:
        parser.error(str(exc))
