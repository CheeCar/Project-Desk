"""A fresh read-only review, followed by a separately confirmed assignment.

An auxiliary audit task keeps the new conversation visible before acceptance.
The real task never moves until the accepting transaction. A durable 'unknown'
reservation precedes every external call, including creating the conversation.
"""
from desk_catalog import native as _local_text
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import time

import batch
import branchbox
import conversation
import gitdesk
import ledger
import live
import model_defaults
import operations
import relay
import settings
import thread_actions
import threads
import timetable
import workflow

_OPEN = "state IN ('unknown','pending')"
_STALE = _local_text('successor.labels')
_CHECK = _local_text('successor.labels_2')


def _exists(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_successors'").fetchone()


def _create(db):
    db.execute("""CREATE TABLE IF NOT EXISTS desk_successors(
        serial INTEGER PRIMARY KEY AUTOINCREMENT, task INTEGER NOT NULL REFERENCES tasks(id),
        source TEXT REFERENCES workers(id) ON DELETE SET NULL,
        target TEXT REFERENCES workers(id) ON DELETE SET NULL,
        review INTEGER REFERENCES tasks(id), state TEXT NOT NULL, owner TEXT NOT NULL,
        title TEXT NOT NULL, brief TEXT NOT NULL, proof TEXT, turn TEXT,
        utc TEXT DEFAULT CURRENT_TIMESTAMP)""")
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_successor ON desk_successors(task) WHERE "+_OPEN)


def is_locked(db,tid):
    return bool(tid and _exists(db) and db.execute(
        "SELECT 1 FROM desk_successors WHERE "+_OPEN+" AND (source=? OR target=?)",(tid,tid)).fetchone())


def task_locked(db,number):
    return bool(_exists(db) and db.execute(
        "SELECT 1 FROM desk_successors WHERE "+_OPEN+" AND (task=? OR review=?)",(number,number)).fetchone())


def summary(db,editor,visible=None):
    if not editor or not _exists(db):
        return []
    ledger.require_lead(db)
    rows=ledger.rows(db,"""SELECT serial,task AS id,coalesce(source,'') AS source,
        coalesce(target,'') AS target,review,state,title,brief,utc FROM desk_successors
        WHERE owner=? ORDER BY serial DESC""",
        (operations.identity(ledger.actor()),))
    # A private snapshot still cannot expose the identity of a removed,
    # archived or foreign peer. Retain a cancellable record even if both left.
    for row in rows:
        for side in ("source","target"):
            tid=row[side]
            if not tid or (visible is not None and tid not in visible) or ledger.was_deleted(db,tid):
                row[side]=row["title"]=row["brief"]=""
                if row["state"]=="pending":
                    row["state"]="unknown"
    return [r for r in rows if r["source"] or r["target"] or r["state"]=="unknown"]


def _require(value,message=_STALE):
    if not value:
        raise ValueError(message)


def _digest(value):
    return hashlib.sha256(json.dumps(value,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def review_ready(answer):
    """Both handoffs require the exact marker, with at most one LF or CRLF terminator."""
    if not isinstance(answer, str):
        return False
    text = answer.replace("\r\n", "\n").removesuffix("\n")
    return text.rpartition("\n")[2] == _local_text("successor.finish_8")


def _files(paths):
    """Hash declared working files and linked task artifacts only, never chat bodies."""
    files={}
    total=0
    def visit(p):
        nonlocal total
        key=p.as_posix()
        if key in files:
            return
        _require(len(files)<2500,_local_text('successor.visit'))
        try:
            st=p.lstat()
        except FileNotFoundError:
            files[key]="missing"
            return
        if stat.S_ISDIR(st.st_mode):
            files[key]="folder"
            for child in p.iterdir():
                _require(child.name.casefold() not in (".git",".codex",".project-desk"),_local_text('successor.visit_4'))
                visit(child)
            return
        _require(stat.S_ISREG(st.st_mode) and st.st_nlink==1,_local_text('successor.visit_2'))
        total+=st.st_size
        _require(total<=64*1024*1024,_local_text('successor.visit_3'))
        h=hashlib.sha256()
        with open(p,'rb',opener=lambda name,flags:os.open(name,flags|os.O_NOFOLLOW)) as stream:
            _require(os.path.samestat(st,os.fstat(stream.fileno())))
            remaining=st.st_size
            while remaining:
                chunk=stream.read(min(65536,remaining))
                _require(chunk)
                h.update(chunk)
                remaining-=len(chunk)
        latest=p.lstat()
        _require(os.path.samestat(st,latest) and latest.st_mtime_ns==st.st_mtime_ns
                 and latest.st_ctime_ns==st.st_ctime_ns and latest.st_size==st.st_size)
        files[key]=h.hexdigest()

    try:
        for path in paths:
            visit(Path(workflow._path(path)))
    except (OSError,UnicodeError,RecursionError):
        raise ValueError(_local_text('successor.files')) from None
    return files


def _idle(db,server,rpc,verified,tid):
    relay.active(db,tid,verified)
    _require(tid!=server.owner)
    with server.chats.lock:
        _require(tid not in server.chats.sending,_local_text('successor.idle_2'))
    info,stamp=thread_actions.check_idle(rpc,server.chats.hub,tid,False,server.owner)
    live.check_identity(info,tid)
    _require(not info.get("attachedToThreadId") and stamp[0],_local_text('successor.idle'))
    return stamp


def _check_new(run,verified,was_indexed=False):
    """Only a newly started, still unindexed thread can use the live identity.

    Codex may not index a new paginated conversation until its first turn.
    Never extend this exception to an existing thread or to acceptance.
    """
    indexed=run.tid in verified
    _require(indexed or not was_indexed)
    rpc=run.pipe.call
    info=rpc("thread/read",dict(threadId=run.tid,includeTurns=False))["thread"]
    live.check_identity(info,run.tid)
    _require(not any(info.get(key) for key in ("attachedToThreadId","parentThreadId","forkedFromId"))
             and info["status"]["type"]=="idle" and info.get("canAcceptDirectInput") is not False)
    if not indexed:
        _require(run.review_only and run.turn is None and run.active and info.get("ephemeral") is False
                 and isinstance(info.get("source"),str) and info["source"])
        # The project filter also omits a thread that has moved away. Look
        # up only this ID, including archived and non-interactive sessions.
        for archived in (False,True):
            _require(next(thread_actions.native_list(rpc,includedThreadIds=[run.tid],
                                                     archived=archived),None) is None)
    _require(rpc("thread/queue/list",dict(threadId=run.tid,limit=1))["data"]==[])
    return indexed


def _effects(db,server,task):
    """Only the selected task's future jobs and Git watchers can be paused here."""
    n,tid=task["id"],task["thread"]
    owner=server.owner
    jobs=[]
    if timetable._exists(db):
        jobs=ledger.rows(db,"""SELECT id,state,revision,enabled FROM desk_schedules
            WHERE task=? AND owner=? AND (enabled=1 OR state IN ('scheduled','running','pending'))
            ORDER BY id""",(n,owner))
        _require(not any(j["state"]=="running" for j in jobs) and not db.execute(
            "SELECT 1 FROM desk_schedule_runs WHERE task=? AND status IN ('reserved','sent')",(n,)).fetchone(),
            _local_text('successor.effects_2'))
    if batch._exists(db):
        _require(not db.execute("""SELECT 1 FROM desk_batch_items WHERE task=? AND
            state IN ('queued','starting','unknown')""",(n,)).fetchone(),_local_text('successor.effects_3'))
    if operations.present(db):
        _require(not db.execute("""SELECT 1 FROM desk_activity WHERE owner=? AND worker=?
            AND (state IN ('running','queued') OR retry IN ('manual','waiting','requested','dispatch'))""",
            (operations.identity(owner),operations.identity(tid))).fetchone(),
            _local_text('successor.effects_4'))
    data=gitdesk.read(db)
    _require(not any(i["worker"]==operations.identity(tid) and i["busy"] for i in data["items"]),
             _local_text('successor.effects'))
    item=gitdesk.item_for(data,n)
    branch=None
    if item and item["state"] not in ("merged","closed"):
        gitdesk.ensure_bound(db,owner,item)
        local=branchbox.inspect(item["key"],item["slug"],item["base"],item["head"])
        _require(not local["dirty"],_local_text('successor.effects_5'))
        branch=dict(sha=local["sha"],head=item["head"],path=local["path"],slug=item["slug"],
                    revision=item["revision"],watch=item["watch"])
    return jobs,branch


def _scope(db,server,rpc,verified,n,tid):
    source=_idle(db,server,rpc,verified,tid)
    task=dict(ledger.get_task(db,n))
    _require(task["thread"]==tid and task["state"] in ("working","queued","waiting"),
             _local_text('successor.scope'))
    workflow.check(db,n,"working")
    if relay.exists(db):
        _require(not db.execute("""SELECT 1 FROM desk_messages WHERE task=? AND (
            (kind='handoff' AND state IN ('pending','accepted','submitted')) OR
            (kind IN ('block','submit') AND state IN ('pending','read')))""",(n,)).fetchone(),
            _local_text('successor.scope_2'))
    plan=workflow.summary(db)[str(n)]
    artifacts=ledger.rows(db,"SELECT id,path,utc FROM attachments WHERE task=? ORDER BY id",(n,))
    paths=plan["paths"]+[f["path"] for f in artifacts]
    files=_files(paths)
    jobs,branch=_effects(db,server,task)
    proof=_digest([source,task,gitdesk.binding(db,n),ledger.worker(db,tid,verified)["revision"],plan,
                   artifacts,files,jobs,branch,settings.reading(db),ledger.meta(db,"project-revision")])
    return task,plan,artifacts,jobs,branch,proof


def _name(db,task,verified):
    pattern=r"^(.*?)(?:\s*#([0-9]{1,8}))?$"
    label=verified[task["thread"]] or task["label"] or task["title"]
    base,num=re.fullmatch(pattern," ".join(label.split())).groups()
    base=base.strip()[:105] or _local_text('successor.name')
    used={x.strip() for x in verified.values()}
    used.update(r[0] for r in db.execute("SELECT label FROM workers"))
    if _exists(db):
        used.update(r[0] for r in db.execute("SELECT title FROM desk_successors"))
    index=int(num or "1")+1
    while f"{base} #{index}" in used:
        index+=1
    return f"{base} #{index}"


def _brief(scope,notes):
    task,plan,artifacts,jobs,branch,_=scope
    message=[
        _local_text('successor.brief').format(task['id'], task['title']),
        _local_text('successor.brief_4')+task["acceptance"],
        _local_text('successor.brief_5')+(notes or _local_text('successor.brief_12')),
        _local_text('successor.brief_6')+(task["note"] or _local_text('successor.brief_13')),
        _local_text('successor.brief_7')+(", ".join(f["path"] for f in artifacts) or _local_text('successor.brief_14')),
        _local_text('successor.brief_8')+(", ".join("#"+str(i) for i in plan["depends"]) or _local_text('successor.brief_13')),
        _local_text('successor.brief_9')+(", ".join(plan["paths"]) or _local_text('successor.brief_15')),
        (_local_text('successor.brief_17').format(**branch) if branch else _local_text('successor.brief_10')),
        _local_text('successor.brief_16')+str(len(jobs))+_local_text('successor.brief_11'),
        _local_text('successor.brief_2')]
    text="\n".join(message)
    _require(len(text)<=7000,_local_text('successor.brief_3'))
    return settings._text(text,7000)


def _freeze(db,server,n,tid):
    # Invalidate outstanding send, wake and retry offers without resolving the
    # thread. Do not touch unrelated tasks or transfer automatic authorities.
    if timetable._exists(db):
        db.execute("UPDATE desk_schedules SET enabled=0,state='paused',next=NULL,\n            notes='{}', revision=revision+1\n            WHERE owner=? AND task=? AND (enabled=1 OR state IN ('scheduled','pending'))".format(_local_text('successor.freeze_2').replace("'", "''")),
            (server.owner,n))
    gitdesk.suspend(db,_local_text('successor.freeze'),n)
    db.execute("UPDATE workers SET revision=revision+1 WHERE id=?",(tid,))
    with server.chats.lock:
        server.chats.offers.pop(tid,None)


def _move(db,case):
    """Only here may the old task owner change. Both assignments commit together."""
    n,review,tid,target=case["task"],case["review"],case["source"],case["target"]
    settings.invalidate(db,target)
    branch=gitdesk.item_for(gitdesk.read(db),n)
    ledger.unbind(db,n)
    ledger.unbind(db,review)
    labels=dict(db.execute("SELECT id,label FROM workers WHERE id IN (?,?)",(tid,target)))
    ledger.bind(db,n,target,case["title"],labels)
    ledger.bind(db,review,tid,labels[tid],labels)
    ledger.update(db,n,"working",ledger.get_task(db,n)["note"])
    if branch and branch["state"] not in ("merged","closed"):
        data=gitdesk.read(db)
        item=gitdesk.item_for(data,n)
        item["link"],item["worker"]=gitdesk.binding(db,n)
        gitdesk.halt(item,_local_text('successor.move'))
        gitdesk.save(db,data)


class Manager:
    """Calls are serialized with other mutations and scheduling by panel.admission."""
    def __init__(self):
        self.tickets={}

    def process(self,db,server,req,editor):
        server.lifecycle._admin(db,server,editor)
        op=req["op"]
        cancel=op=="successor-finish" and req.get("action")=="cancel"
        ledger.require_active(db)
        if not cancel:
            ledger.require_dispatch(db)
        if op=="successor-preview":
            _require(set(req)<={"op","thread","id","notes"})
            n=relay.identifier(req.get("id"))
            tid,notes=req.get("thread"),req.get("notes","")
            _require(isinstance(tid,str) and threads.THREAD_ID.fullmatch(tid) and tid!=server.owner,
                     _local_text('successor.process'))
            _require(isinstance(notes,str) and len(notes)<=2000 and not any(
                0xd800<=ord(c)<=0xdfff or ord(c)<32 and c not in "\t\r\n" for c in notes),
                _local_text('successor.process_2'))
            try:
                with threads.connection(experimental=True) as rpc:
                    verified=threads._list(rpc,Path.cwd())
                    db.execute("BEGIN")
                    _require(not is_locked(db,tid) and not task_locked(db,n),_local_text('successor.process_4'))
                    scope=_scope(db,server,rpc,verified,n,tid)
                    title=_name(db,scope[0],verified)
                    brief=_brief(scope,notes.strip())
                    choice=model_defaults.read(db)["worker"]
            except ValueError as exc:
                return dict(ticket="",title="",brief="",workerDefault=None,blockers=[str(exc)])
            now=time.monotonic()
            self.tickets={k:v for k,v in list(self.tickets.items())[-10:] if v[0]>now}
            ticket=secrets.token_urlsafe(24)
            self.tickets[ticket]=(now+120,n,tid,title,brief,scope[-1],choice)
            return dict(ticket=ticket,title=title,brief=brief,workerDefault=choice,blockers=[])
        if op=="successor-start":
            _require(set(req)=={"op","ticket"} and type(req["ticket"])==str)
            ticket=self.tickets.pop(req["ticket"],None)
            _require(ticket and ticket[0]>time.monotonic(),_local_text('successor.process_3'))
            return self._start(db,server,*ticket)
        _require(op=="successor-finish" and req.get("action") in ("accept","cancel")
                 and set(req)=={"op","id","source","target","action","serial"})
        return self._finish(db,server,req,cancel)

    def _start(self,db,server,expiry,n,tid,title,brief,proof,choice):
        import contextdesk
        with threads.connection(experimental=True) as rpc:
            verified=threads._list(rpc,Path.cwd())
            # A delisted model must not leave an unknown review or suspend jobs.
            if choice is not None:
                live.verify_default(rpc, choice)
            db.execute("BEGIN IMMEDIATE")
            server.lifecycle._admin(db,server,True)
            ledger.require_dispatch(db)
            _require(not is_locked(db,tid) and not task_locked(db,n))
            operations.ensure(db,server.owner,tid)
            scope=_scope(db,server,rpc,verified,n,tid)
            _require(scope[-1]==proof and _name(db,scope[0],verified)==title and expiry>time.monotonic())
            _require(model_defaults.read(db)["worker"]==choice,_local_text('successor.start'))
            _create(db)
            _freeze(db,server,n,tid)
            locked=_scope(db,server,rpc,verified,n,tid)
            serial=db.execute("""INSERT INTO desk_successors(task,source,state,owner,title,brief,proof)
                VALUES(?,?,'unknown',?,?,?,?)""",
                (n,tid,operations.identity(server.owner),title,brief,locked[-1])).lastrowid
            ledger.event(db,n,_local_text('successor.start_2'))
            db.commit()
        run=live.Run(None)
        try:
            db.execute("BEGIN IMMEDIATE")
            server.lifecycle._admin(db,server,True)
            ledger.require_dispatch(db)
            run.review_only=True
            run.existing_ids={x.lower() for x in verified}
            run.existing_ids.update(row[0].lower() for row in db.execute("SELECT id FROM workers"))
            run.context_config=contextdesk.start_config(db)
            _require(model_defaults.read(db)["worker"]==choice)
            if choice is not None:
                run.use_defaults(choice)
            run.connect(title)
            del run.existing_ids
            target=run.tid
            _require(isinstance(target,str) and threads.THREAD_ID.fullmatch(target) and
                     target not in verified and not ledger.was_deleted(db,target) and not
                     db.execute("SELECT 1 FROM workers WHERE id=? COLLATE NOCASE",(target,)).fetchone())
            indexed=_check_new(run,threads._list(run.pipe.call,Path.cwd()))
            contextdesk.remember(db,target,run.context_config)
            review=ledger.add(db,_local_text('successor.start_3').format(n),_local_text('successor.start_4'))
            ledger.bind(db,review,target,title,{target:title})
            ledger.update(db,review,"waiting",_local_text('successor.start_5'))
            db.execute("UPDATE desk_successors SET target=?,review=? WHERE serial=?",(target,review,serial))
            # A lost turn/start reply still leaves the exact target and safe cancellation path.
            db.commit()
            db.execute("BEGIN IMMEDIATE")
            server.lifecycle._admin(db,server,True)
            ledger.require_dispatch(db)
            operations.ensure(db,server.owner,tid)
            _require(ledger.get_task(db,n)["thread"]==tid and task_locked(db,n))
            # Native calls can take long enough for an independent desktop
            # client or a file edit to invalidate the reviewed scope.
            with threads.connection(experimental=True) as rpc:
                members=threads._list(rpc,Path.cwd())
                _require(_scope(db,server,rpc,members,n,tid)[-1]==locked[-1])
                _check_new(run,members,indexed)
            _require(model_defaults.read(db)["worker"]==choice)
            server.chats.hub.register(run)
            settings.begin(db,run,brief,fresh=True)
            _require(bool(run.turn))
            operations.record(db,server.owner,target,run.turn,"successor")
            db.execute("""UPDATE desk_activity SET automatic=0 WHERE owner=? AND worker=? AND turn=?""",
                       (operations.identity(server.owner),operations.identity(target),run.turn))
            db.execute("UPDATE desk_successors SET turn=?,state='pending' WHERE serial=?",(run.turn,serial))
            db.commit()
        except Exception:
            db.rollback()
            run.close()
            raise ValueError(_CHECK) from None
        finally:
            server.directory.invalidate()
        return dict(thread=target,notice=_local_text('successor.start_6'))

    def _finish(self,db,server,req,cancel):
        n=relay.identifier(req["id"])
        serial=relay.identifier(req["serial"])
        db.execute("BEGIN IMMEDIATE")
        server.lifecycle._admin(db,server,True)
        ledger.require_active(db)
        _require(_exists(db))
        case=db.execute("SELECT * FROM desk_successors WHERE serial=? AND task=? AND owner=? AND "+_OPEN,
                        (serial,n,operations.identity(server.owner))).fetchone()
        _require(case)
        for key in ("source","target"):
            if (case[key] or "")!=req[key]:
                # A redacted snapshot can cancel its exact handoff by task
                # and serial, but must never redirect or accept it.
                _require(cancel and req[key]=="" and (ledger.was_deleted(db,case[key]) or
                         case[key] not in (server.directory.read(force=True) or {})))
        tid,target,review=case["source"],case["target"],case["review"]
        if target:
            _require(not server.chats.hub.active(target),_local_text('successor.finish_3'))
        if not cancel:
            ledger.require_dispatch(db)
            _require(case["state"]=="pending" and tid and target,_local_text('successor.finish_4'))
            _require(ledger.get_task(db,n)["thread"]==tid and tid!=server.owner)
            _require(target!=server.owner and ledger.get_task(db,review)["thread"]==target)
            with threads.connection(experimental=True) as rpc:
                verified=threads._list(rpc,Path.cwd())
                stamp=_idle(db,server,rpc,verified,target)
                _require(stamp[:2]==[case["turn"],"completed"],_local_text('successor.finish_5'))
                latest,lines,_=conversation.page(rpc,target,1,include_steers=True)
                reply=next((line for line in reversed(lines) if line["role"]=="assistant"),{})
                _require(list(latest)==stamp[:3] and not reply.get("truncated")
                         and review_ready(reply.get("text","")),
                         _local_text('successor.finish_6'))
                scope=_scope(db,server,rpc,verified,n,tid)
                _require(scope[-1]==case["proof"],_local_text('successor.finish_7'))
        state="cancelled" if cancel else "accepted"
        db.execute("""UPDATE desk_successors SET state=?,proof=NULL,turn=NULL,brief='',utc=CURRENT_TIMESTAMP
                    WHERE serial=?""",(state,serial))
        if not cancel:
            _move(db,case)
        note=(_local_text('successor.finish') if cancel else
              _local_text('successor.finish_2'))
        if review:
            record=ledger.get_task(db,review,True)
            if not record["archived"] and (not cancel or record["thread"]==target):
                ledger.update(db,review,"done",note)
                ledger.archive(db,review)
        ledger.event(db,n,note)
        server.directory.invalidate()
        return dict(thread=req["source"] if cancel else target,notice=note)

