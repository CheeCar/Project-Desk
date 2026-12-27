"""Coordinator handoff. One pending, non-authoritative review per board.

Never take a destination thread ID from a browser. Create an independent chat,
or offer only the previous leader recorded by a committed transfer. A native
receipt and an explicit, expiring editor confirmation are both required.
"""
from desk_catalog import native as _local_text
import json
from pathlib import Path
import secrets
import time

import contextdesk
import lead_transfer
import ledger
import live
import model_defaults
import settings
import successor
import threads

STALE = _local_text('lead_handoff.labels')
UNCERTAIN = _local_text('lead_handoff.labels_2')


def require(ok, reason=STALE):
    if not ok:
        raise ValueError(reason)


def pending(db):
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_lead_review'").fetchone():
        return db.execute("SELECT * FROM desk_lead_review WHERE singleton=1").fetchone()


def _reserve(db, source, proof, title, config):
    db.execute("""CREATE TABLE IF NOT EXISTS desk_lead_review(
        singleton INTEGER PRIMARY KEY CHECK(singleton=1), serial TEXT NOT NULL,
        source TEXT NOT NULL, proof TEXT NOT NULL, title TEXT NOT NULL, config TEXT NOT NULL,
        target TEXT, turn TEXT, utc TEXT DEFAULT CURRENT_TIMESTAMP)""")
    serial=secrets.token_hex(16)
    db.execute("""INSERT INTO desk_lead_review(singleton,serial,source,proof,title,config)
                  VALUES(1,?,?,?,?,?)""",(serial,source,proof,title,json.dumps(config)))
    return serial


def _clear(db, serial):
    require(db.execute("DELETE FROM desk_lead_review WHERE serial=?", (serial,)).rowcount==1)


def _members(send, source, target=None):
    ids=[source]+([target] if target else [])
    page=send("thread/list",dict(cwd=str(Path.cwd()),currentAccountOnly=True,
              includedThreadIds=ids,modelProviders=[],sourceKinds=["appServer","cli","vscode"],
              limit=len(ids),archived=False,useStateDbOnly=True),221)
    entries={t["id"]:t for t in page["data"]}
    require(len(ids)==len(entries) and set(ids)==set(entries),_local_text('lead_handoff.members'))
    for tid,info in entries.items():
        live.check_identity(info,tid)
        require(info.get("projectId")==entries[source].get("projectId")
                and not info.get("attachedToThreadId"))
    return entries


def _idle(send, server, tid):
    reason=_local_text('lead_handoff.idle')
    require(not server.chats.hub.active(tid),reason)
    info=send("thread/read",dict(threadId=tid,includeTurns=False),222)["thread"]
    live.check_identity(info,tid)
    require(info["status"]["type"] in ("idle","notLoaded") and not info.get("attachedToThreadId"),reason)
    turns=send("thread/turns/list",dict(threadId=tid,limit=1,itemsView="summary",
                                        sortDirection="desc"),223)["data"]
    require(turns and turns[0].get("completedAt") and
            turns[0]["status"] in ("completed","interrupted","failed"),reason)
    require(send("thread/queue/list",dict(threadId=tid,limit=1),224)["data"]==[],reason)
    return info, [tid,turns[0]["id"],turns[0]["status"],turns[0]["completedAt"],
                  info.get("model"),info.get("modelProvider"),info.get("projectId"),info.get("reasoningEffort")]


def _brief(db,notes):
    snap=ledger.snapshot(db)
    open_tasks=[t for t in snap["tasks"] if t["state"]!="done" and not t["archived"]]
    done=[t for t in snap["tasks"] if t["state"]=="done" and not t["archived"]]
    states={"queued":_local_text('lead_handoff.brief'),"working":_local_text('lead_handoff.brief_2'),"review":_local_text('lead_handoff.brief_3'),"waiting":_local_text('lead_handoff.brief_4'),"done":_local_text('lead_handoff.brief_5')}
    def line(text,size):
        text=" ".join((text or "").split())
        return text if len(text)<=size else text[:size-1]+"…"
    def task(t):
        parts=[f'#{t["id"]} {line(t["title"],140)}',states.get(t["state"],t["state"]),
               line(t["label"],80),line(t["note"],180)]
        return " · ".join(filter(None,parts))
    material=[_local_text('lead_handoff.brief_6'),line(snap["goal"],500) or _local_text('lead_handoff.brief_8'),
              _local_text('lead_handoff.brief_7').format(len(open_tasks))]
    material.extend(task(t) for t in open_tasks[:12])
    if len(open_tasks)>12:
        material.append(_local_text('lead_handoff.brief_9').format(len(open_tasks) - 12))
    for title,items in [(_local_text('lead_handoff.brief_10'),[task(t) for t in done[-4:]]),
                        (_local_text('lead_handoff.brief_11'),[line(x["detail"],300) for x in snap["decisions"][-5:]]),
                        (_local_text('lead_handoff.brief_12'),[line(x["path"],180) for x in snap["files"][:6]]),
                        (_local_text('lead_handoff.brief_13'),[notes] if notes else [])]:
        if items:
            material.extend(["\n"+title,*items])
    return settings._text(
        _local_text('lead_handoff.brief_14')+
        "\n".join(material),16000)


def _basis(db,server,rpc,target=None):
    members=_members(rpc,server.owner,target)
    old,stamp=_idle(rpc,server,server.owner)
    require(old.get("model") and old.get("modelProvider"),_local_text('lead_handoff.basis'))
    require(members[server.owner].get("projectId")==old.get("projectId"))
    receipt=[lead_transfer.fingerprint(db,server),stamp,settings.reading(db),
             contextdesk.start_config(db,role="coordinator")]
    if target:
        info,current=_idle(rpc,server,target)
        require(info.get("projectId")==old.get("projectId"))
        receipt.append(current)
    return old,successor._digest(receipt),receipt[0]


def _title(verified):
    titles=set(verified.values())
    index=2
    while _local_text('lead_handoff.title').format(index) in titles:
        index+=1
    return _local_text('lead_handoff.title').format(index)


def _selection(db,old,rpc=None):
    choice=model_defaults.read(db)["coordinator"]
    if choice:
        require(choice["provider"]==old["modelProvider"],_local_text('lead_handoff.selection'))
        if rpc:
            # Catch stale model choices before reserving a review. The writer
            # rechecks immediately before creating the independent conversation.
            live.verify_default(rpc,choice,coordinator=True)
    return choice


def _receipt(db, server, row, rpc):
    target=row["target"]
    require(row["source"]==server.owner and target and row["turn"],UNCERTAIN)
    old,proof,fingerprint=_basis(db,server,rpc)
    require(proof==row["proof"])
    _members(rpc,server.owner,target)
    info,stamp=_idle(rpc,server,target)
    require(info.get("projectId")==old.get("projectId") and
            not any(info.get(k) for k in ("forkedFromId","parentThreadId","attachedToThreadId")))
    choice=_selection(db,old)
    model=choice["model"] if choice else old["model"]
    require(stamp[1:3]==[row["turn"],"completed"] and stamp[4:6]==[model,old["modelProvider"]])
    if choice and choice["effort"]:
        require(stamp[7]==choice["effort"])
    # A display summary can silently omit messages added during a turn. Never
    # fall back to it when granting authority, even if it shows a readiness marker.
    turns=rpc("thread/turns/list",dict(threadId=target,limit=1,itemsView="summary",
                                       sortDirection="desc"),225)
    details=rpc("thread/items/list",dict(threadId=target,turnId=row["turn"],limit=100,
                sortDirection="desc",deferOutput=dict(commandExecution=True,mcpToolCall=True)),226)
    try:
        require(not turns.get("nextCursor") and len(turns["data"])==1 and
                [turns["data"][0][k] for k in ("id","status","completedAt")]==stamp[1:4])
        require(not details.get("nextCursor") and details["data"] and
                all(i["turnId"]==row["turn"] for i in details["data"]),UNCERTAIN)
        items=[i["item"] for i in reversed(details["data"])]
        users=[i for i in items if i["type"]=="userMessage"]
        answers=[i for i in items if i["type"]=="agentMessage" and i.get("phase")!="commentary"]
        require(len(users)==1 and users[0]["content"] and answers and
                items.index(users[0])<items.index(answers[-1]),UNCERTAIN)
        raw=answers[-1]["text"]
        require(isinstance(raw,str) and raw.strip() and len(raw)<=16000,UNCERTAIN)
    except (KeyError,IndexError,TypeError,AttributeError):
        raise ValueError(UNCERTAIN) from None
    require(_idle(rpc,server,target)[1]==stamp)
    ok = successor.review_ready(raw)
    evidence=[proof,stamp,users[0]["content"],answers[-1].get("id"),raw,row["config"]]
    return raw,ok,successor._digest(evidence),fingerprint


class Manager:
    def __init__(self):
        self.tickets={}

    def _ticket(self,kind,*payload):
        now=time.monotonic()
        self.tickets={k:t for k,t in list(self.tickets.items())[-15:] if t[0]>now}
        key=secrets.token_urlsafe(24)
        self.tickets[key]=(now+180,kind,payload)
        return key

    def _take(self,req,kind):
        require(set(req)=={"op","ticket"} and type(req["ticket"])==str)
        item=self.tickets.pop(req["ticket"],None)
        require(item and time.monotonic()<item[0] and item[1]==kind,_local_text('lead_handoff.take'))
        return item[2]

    def process(self,db,s,req,editor):
        s.lifecycle._admin(db,s,editor)
        ledger.require_active(db)
        op=req["op"]
        row=pending(db)
        require(not row or row["source"]==s.owner)
        if op=="lead-status" and set(req)=={"op"}:
            if row:
                return self._status(db,s,row)
            previous=lead_transfer.previous(db)
            if previous:
                directory=s.directory.read(force=True) or {}
                if previous not in directory:
                    previous=None
            return dict(state="idle",previous=previous)
        if op=="lead-cancel":
            require(row and set(req)=={"op","serial"} and req["serial"]==row["serial"])
            db.execute("BEGIN IMMEDIATE")
            s.lifecycle._admin(db,s,editor)
            _clear(db,row["serial"])
            import system_events
            system_events.start_window(db)
            self.tickets.clear()
            return dict(ok=True)
        ledger.require_dispatch(db)
        if op=="lead-preview":
            require(not row and set(req)=={"op","notes"})
            notes=settings._text(req["notes"],1500,empty=True)
            with threads.connection(experimental=True) as rpc:
                db.execute("BEGIN")
                old,proof,_=_basis(db,s,rpc)
                brief=_brief(db,notes)
                title=_title(threads._list(rpc,Path.cwd()))
                config=contextdesk.start_config(db,role="coordinator")
                choice=_selection(db,old,rpc)
                return dict(title=title,brief=brief,model=choice["model"] if choice else old["model"],
                            provider=old["modelProvider"],effort=choice["effort"] if choice else None,config=config,
                            version=settings.reading(db)["version"],memory=bool(settings.reading(db)["memory"]),
                            ticket=self._ticket("start",proof,title,brief))
        if op=="lead-start":
            require(not row)
            return self._start(db,s,*self._take(req,"start"))
        if op=="lead-return":
            target=lead_transfer.previous(db)
            require(not row and target and set(req)=={"op"})
            with threads.connection(experimental=True) as rpc:
                db.execute("BEGIN")
                _,proof,_=_basis(db,s,rpc,target)
                return dict(target=target,ticket=self._ticket("accept",None,target,proof))
        if op=="lead-accept":
            serial,target,approved=self._take(req,"accept")
            with threads.connection(experimental=True) as rpc:
                verified=threads._list(rpc,Path.cwd())
                if serial:
                    require(row and row["serial"]==serial and row["target"]==target)
                    _,ok,proof,fingerprint=_receipt(db,s,row,rpc)
                    require(ok)
                    config=json.loads(row["config"])
                else:
                    require(not row and target==lead_transfer.previous(db))
                    _,proof,fingerprint=_basis(db,s,rpc,target)
                    config=None
                require(proof==approved)
            def finish(tx):
                if serial:
                    _clear(tx,serial)
                else:
                    require(not pending(tx))
            result=lead_transfer.transfer(db,s,target,verified,fingerprint,editor=editor,
                                          config=config,finish=finish)
            self.tickets.clear()
            return result
        raise ValueError(_local_text('lead_handoff.process'))

    def _status(self,db,s,row):
        target=row["target"]
        view=dict(serial=row["serial"],title=row["title"],state="unknown")
        if not target:
            return view
        run=s.chats.hub.active(target)
        if run:
            view.update(state="running")
            return view
        try:
            with threads.connection(experimental=True) as rpc:
                _members(rpc,s.owner,target)
                view["target"]=target
                answer,ok,proof,_=_receipt(db,s,row,rpc)
                view.update(state="ready" if ok else "declined",answer=answer)
                if ok:
                    view["ticket"]=self._ticket("accept",row["serial"],target,proof)
        except ValueError as exc:
            view["reason"]=str(exc)
        return view

    def _start(self,db,s,proof,title,brief):
        with threads.connection(experimental=True) as rpc:
            verified=threads._list(rpc,Path.cwd())
            db.execute("BEGIN IMMEDIATE")
            require(not pending(db))
            old,current,_=_basis(db,s,rpc)
            require(current==proof and _title(verified)==title)
            config=contextdesk.start_config(db,role="coordinator")
            choice=_selection(db,old,rpc)
            serial=_reserve(db,s.owner,proof,title,config)
            db.commit()
        run=live.Run(None)
        try:
            run.review_only=True
            run.start_model=old["model"]
            run.start_provider=old["modelProvider"]
            run.context_config=config
            if choice:
                run.use_defaults(choice,coordinator=True)
            run.existing_ids={tid.lower() for tid in verified}
            run.existing_ids.update(row[0].lower() for row in db.execute("SELECT id FROM workers"))
            run.connect(title)
            del run.existing_ids
            target=run.tid
            db.execute("BEGIN IMMEDIATE")
            require(not ledger.was_deleted(db,target) and not ledger.former_coordinator(db,target))
            require(not db.execute("SELECT 1 FROM workers WHERE id=? COLLATE NOCASE",(target,)).fetchone())
            require(db.execute("UPDATE desk_lead_review SET target=? WHERE serial=?",(target,serial)).rowcount==1)
            db.commit()
            db.execute("BEGIN IMMEDIATE")
            rpc=run.pipe.call
            require(_basis(db,s,rpc)[1]==proof)
            successor._check_new(run,threads._list(rpc,Path.cwd()))
            fresh=rpc("thread/read",dict(threadId=target,includeTurns=False))["thread"]
            require(fresh.get("projectId")==old.get("projectId"))
            require(pending(db)["serial"]==serial)
            s.chats.hub.register(run)
            settings.begin(db,run,brief,fresh=True)
            require(run.turn)
            db.execute("UPDATE desk_lead_review SET turn=? WHERE serial=?",(run.turn,serial))
            db.commit()
            return dict(state="running",serial=serial,title=title)
        except Exception:
            db.rollback()
            run.close()
            raise ValueError(UNCERTAIN) from None
        finally:
            s.directory.invalidate()

