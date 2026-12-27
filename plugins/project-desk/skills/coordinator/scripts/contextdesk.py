"""Bounded observations and explicit, project-scoped context management.

Only the last model request is an estimate of the current working set. A
lifetime usage counter is never substituted. No transcript or summary content
is cached. Native project defaults require a separate, verified config read.
"""
from desk_catalog import native as _local_text
from collections import OrderedDict
from contextlib import ExitStack, nullcontext
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import threading
import time
import uuid

import channel
import ledger
import live
import meter
import native_compaction
import operations
import stdio_transport
import thread_actions
import thread_usage
import threads


KEY = "context-policy-v1"
LIMIT = native_compaction.LIMIT
SCOPE = native_compaction.SCOPE
PERCENT = native_compaction.PERCENT
STALE_SECONDS = 1800
_STATES = {"running":_local_text('contextdesk.labels_3'), "completed":_local_text('contextdesk.labels_4'),
           "failed":_local_text('contextdesk.labels_5'), "lost":_local_text('contextdesk.labels_6'),
           "interrupted":_local_text('contextdesk.labels_7')}
_NO_DATA = _local_text('contextdesk.labels')
OCCUPIED = _local_text('contextdesk.labels_2')
# Match only the native envelope. Newer rollouts number events with an
# integer ordinal. A nested payload must never count as a compaction.
_COMPACT_HEADER = re.compile(
    br'^\s*\{\s*(?:"timestamp"\s*:\s*"(?P<stamp>[^"\\]{1,48})"\s*,\s*)?'
    br'(?:"ordinal"\s*:\s*\d+\s*,\s*)?"type"\s*:\s*"compacted"\s*[,}]')


def _utc(stamp=None):
    return datetime.fromtimestamp(stamp if stamp is not None else time.time(),
                                  timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _time(text):
    if not isinstance(text,str) or len(text)>48:
        return None
    try:
        d=datetime.fromisoformat(text.replace("Z","+00:00"))
        if d.tzinfo is not None and 0 < d.timestamp() <= time.time()+60:
            return d.timestamp()
    except (ValueError,OverflowError,OSError):
        pass
    return None


ROLES=("coordinator","worker")
FIELDS={"remind","handoff","percent","limit"}


def _policy(db):
    value=json.loads(ledger.meta(db,KEY) or '{"revision":0,"remind":75,"limit":null}')
    if "worker" not in value:
        # 0.9.2 token requests belonged to new workers only. A read doesn't
        # migrate storage or silently impose that request on a future lead.
        lead=dict(limit=None,percent=None) if value["limit"] is not None else {}
        value.update(percent=None,handoff=90,worker={},coordinator=lead,followWorker=False)
    return value


def effective(policy,role):
    if role not in ROLES:
        raise ValueError(_local_text('contextdesk.effective'))
    return {key:policy[role].get(key,policy[key]) for key in FIELDS}


def _validate(scope,partial=False):
    if (not isinstance(scope,dict) or set(scope)-FIELDS or not partial and set(scope)!=FIELDS
            or ("limit" in scope)!=("percent" in scope)):
        raise ValueError(_local_text('contextdesk.validate'))
    if "remind" in scope and (type(scope["remind"]) is not int or not 10<=scope["remind"]<=95):
        raise ValueError(_local_text('contextdesk.validate_2'))
    for name in ("handoff","percent"):
        value=scope.get(name)
        if value is not None and (type(value) is not int or not 10<=value<=99):
            raise ValueError(_local_text('contextdesk.validate_4'))
    if scope.get("percent") is not None and scope.get("limit") is not None:
        raise ValueError(_local_text('contextdesk.validate_3'))
    _config(scope.get("limit"))
    return dict(scope)


def _config(limit):
    if limit is None:
        return {}
    if type(limit) is not int or not 4096<=limit<=2000000:
        raise ValueError(_local_text('contextdesk.config'))
    return {LIMIT:limit,SCOPE:"total"}


def _resolve(scope):
    if scope["percent"] is None:
        return _config(scope["limit"])
    # Native post-turn percentage follows the actual model window, including
    # first turns and model switches where we have no prior usage sample.
    _validate(scope)
    return {PERCENT:scope["percent"]}


def start_config(db,role="worker"):
    return _resolve(effective(_policy(db),role))


def _key(tid):
    return "context-start-"+operations.identity(tid)


def remember(db,tid,config,role="worker"):
    """Record a creation request, never an assertion of runtime support."""
    if config and (LIMIT in config or PERCENT in config):
        if role=="worker":
            ledger._check_worker_id(db,tid)
        elif role=="coordinator" and tid==ledger.meta(db,"coordinator"):
            ledger.check_root(db)
        else:
            raise ValueError(_local_text('contextdesk.remember_2'))
        if not db.in_transaction or ledger.was_deleted(db,tid):
            raise ValueError(_local_text('contextdesk.remember'))
        if not thread_config(db,tid):
            value=_validate(dict(limit=config.get(LIMIT),percent=config.get(PERCENT)),partial=True)
            if value["percent"] is not None:
                ledger.put(db,_key(tid)+"-percent",str(value["percent"]))
            elif value["limit"] is not None:
                ledger.put(db,_key(tid),str(value["limit"]))


def thread_config(db,tid):
    if ledger.was_deleted(db,tid):
        return {}
    pct=ledger.meta(db,_key(tid)+"-percent")
    if pct:
        return {PERCENT:_validate(dict(limit=None,percent=int(pct)),partial=True)["percent"]}
    number=ledger.meta(db,_key(tid))
    return _config(int(number)) if number else {}


def resume_config(db,tid):
    """Respect old worker pins until the worker compaction policy is changed."""
    policy=_policy(db)
    if policy["followWorker"]:
        return _resolve(effective(policy,"worker"))
    return thread_config(db,tid)


def restore(current,saved):
    """Reconcile the staging DB only. Native config is outside board backups."""
    old=_policy(saved)
    # No live authority in rescue mode. Inherit what Codex actually loads,
    # without resurrecting a sync claim or a historical thread override.
    saved.execute("DELETE FROM desk_meta WHERE name=? OR name GLOB 'context-start-*'",(KEY,))
    policy=_policy(current if current is not None else saved)
    revisions=(old["revision"],policy["revision"])
    if not all(type(v) is int and 0<=v<2**53-1 for v in revisions):
        raise ValueError(_local_text('contextdesk.restore'))
    for role in ROLES:
        _validate(effective(policy,role))
    policy["revision"]=max(revisions)+1
    ledger.put(saved,KEY,json.dumps(policy))
    if current is not None:
        # Creation requests are historical facts about the surviving chats.
        # Keep current pins even when the project has not migrated to followWorker.
        for tid in ledger.member_ids(saved)|{ledger.meta(saved,"coordinator")}:
            config=thread_config(current,tid)
            if PERCENT in config:
                ledger.put(saved,_key(tid)+"-percent",str(config[PERCENT]))
            elif LIMIT in config:
                ledger.put(saved,_key(tid),str(config[LIMIT]))


def _model(name):
    if isinstance(name,str) and re.fullmatch(r"[\w.:+/-]{1,100}",name,re.ASCII):
        return name
    return None


def _point(used=None,window=None,stamp=None,source=None,model=None):
    used,window=meter._count(used),meter._count(window) or None
    # Zero after compaction or a placeholder zero is not a measured empty window.
    if not used or not stamp:
        used=None
    return dict(used=used,window=window,utc=_utc(stamp) if stamp else None,model=_model(model),
                source=source,stamp=stamp)


def _display(point,policy):
    view=dict(point)
    stamp=view.pop("stamp")
    view["stale"]=bool(stamp and time.time()-stamp>STALE_SECONDS)
    view["high"]=bool(not view["stale"] and view["used"] and view["window"]
                      and view["used"]*100>=view["window"]*policy["remind"])
    view["handoffDue"]=bool(not view["stale"] and view["used"] and view["window"]
                            and policy.get("handoff")
                            and view["used"]*100>=view["window"]*policy["handoff"])
    return view


def _compact_event(message):
    event=message.get("method")
    return event=="thread/compacted" or (event=="item/completed" and
        ((message.get("params") or {}).get("item") or {}).get("type")=="contextCompaction")


def observe(run,message):
    """Called with run.cv held by live.Run, never do file or DB I/O here."""
    p=message.get("params") or {}
    if ("id" in message or not run.active or not run.turn or
            p.get("threadId")!=run.tid or p.get("turnId")!=run.turn):
        return
    model=getattr(run,"context_model",None)
    if message.get("method")=="thread/tokenUsage/updated":
        usage=p.get("tokenUsage")
        if isinstance(usage,dict):
            last=usage.get("last")
            run.context_point=_point(last.get("totalTokens") if isinstance(last,dict) else None,
                                     usage.get("modelContextWindow"),time.time(),"live",model)
    elif _compact_event(message):
        # The transport reader must not touch SQLite. The next admission or
        # scheduler settlement consumes this signal, including in-turn steers.
        run.context_reset=secrets.token_hex(16)
        run.context_point=_point(stamp=time.time(),source="live",model=model)
        run.context_history=([dict(utc=_utc(),state="completed",detail=_local_text('contextdesk.observe'))]+
                             getattr(run,"context_history",[]))[:20]


_offsets=OrderedDict()
_offset_lock=threading.Lock()


def _edges(stream, offset):
    # Guard an append cursor against file truncation, replacement or rewriting.
    stream.seek(0)
    head=stream.read(min(512,offset))
    stream.seek(max(0,offset-512))
    return hashlib.sha256(head+stream.read(min(512,offset))).digest()


def _scan(path,tid,model,*,markers=None):
    """Use the same verified native source as Usage. Skip tool and message bodies.

    A row's timestamp belongs to its envelope, unlike meter._events. Only parse
    short metadata and token records. A compacted row may contain a very long
    private summary, so only examine its header.
    """
    point=None
    history=[]
    prior=None
    with ExitStack() as stack:
        stream=meter._rollout(stack,path,tid)
        first=True
        tags=(b'"session_meta"',b'"turn_context"')
        if markers is None:
            tags+=(b'"token_count"',)
        else:
            info=os.fstat(stream.fileno())
            key=(Path.cwd(),tid,info.st_dev,info.st_ino)
            with _offset_lock:
                previous=_offsets.get(key)
            markers["session"]=""
            markers["review"]=(None,None,False)
            markers["reviewAt"]=None
            if previous:
                offset,modified,edges,marker,review,at=previous
                if ((info.st_size>offset or info.st_size==offset and modified==info.st_mtime_ns)
                        and _edges(stream,offset)==edges):
                    first=False
                    markers["session"]=marker
                    markers["review"]=review
                    markers["reviewAt"]=at
                else:
                    stream.seek(0)
        while True:
            offset=stream.tell()
            line=stream.readline(1024*1024)
            if not line:
                break
            head=line[:256]
            large=not line.endswith(b"\n")
            while line and not line.endswith(b"\n"):
                line=stream.readline(65536)
            if not line:
                break
            compact=_COMPACT_HEADER.match(head) if b'"compacted"' in head else None
            if compact:
                if first:
                    raise ValueError(_local_text('contextdesk.scan_4'))
                if markers is not None:
                    # Distinguish even two records within the same second.
                    markers["session"]=operations.identity(str(stream.tell())+compact[0].hex())
                    continue
                raw=compact.group("stamp")
                stamp=_time(raw.decode("ascii","ignore")) if raw else None
                history.append(dict(utc=_utc(stamp) if stamp else None,state="completed",detail=_local_text('contextdesk.scan_6')))
                history=history[-20:]
                point=_point(stamp=stamp,source="session",model=model)
                continue
            if not first and not any(tag in head for tag in tags):
                continue
            if large:
                raise ValueError(_local_text('contextdesk.scan_2'))
            row=json.loads(line)
            kind=row.get("type")
            payload=row.get("payload") or {}
            if first or kind=="session_meta":
                if (kind!="session_meta" or payload.get("id")!=tid
                        or payload.get("cwd")!=str(Path.cwd())):
                    raise ValueError(_local_text('contextdesk.scan_5'))
                first=False
            elif kind=="turn_context":
                if payload.get("cwd",str(Path.cwd()))!=str(Path.cwd()):
                    raise ValueError(_local_text('contextdesk.scan_7'))
                if markers is not None:
                    policy=payload.get("sandbox_policy")
                    reviewer=None
                    if (isinstance(policy,dict) and policy.get("type")=="workspace-write"
                            and payload.get("cwd")==str(Path.cwd())):
                        reviewer=live._reviewer(dict(approvalPolicy=payload.get("approval_policy"),
                                                     approvalsReviewer=payload.get("approvals_reviewer")))
                    turn=payload.get("turn_id")
                    read_only=(isinstance(policy,dict) and policy.get("type")=="read-only"
                               and payload.get("cwd")==str(Path.cwd()))
                    markers["review"]=(turn if isinstance(turn,str) and len(turn)<=128 else None,
                                       reviewer,read_only)
                    stamp=_time(row.get("timestamp"))
                    markers["reviewAt"]=_utc(stamp) if stamp else None
                current=_model(payload.get("model"))
                if current and current!=model:
                    point=None
                    model=current
            elif kind=="event_msg" and payload.get("type")=="token_count":
                info=payload.get("info") or {}
                if not info:
                    continue
                last=info.get("last_token_usage") or {}
                # Replayed quota updates can repeat the previous observation.
                # Use the lifetime counter only as a change detector.
                total=(info.get("total_token_usage") or {}).get("total_tokens")
                # Window metadata can change independently of usage. Keep
                # the prior counters across a compaction so a repeated sample
                # cannot revive the pre-compaction occupancy.
                sample=total,last.get("total_tokens")
                if sample==prior:
                    continue
                prior=sample
                point=_point(sample[1],info.get("model_context_window"),_time(row.get("timestamp")),"session",model)
        if first:
            raise ValueError(_local_text('contextdesk.scan'))
        if markers is not None:
            if offset!=info.st_size:
                raise ValueError(_local_text('contextdesk.scan_3'))
            entry=(offset,info.st_mtime_ns,_edges(stream,offset),markers["session"],markers["review"],markers["reviewAt"])
            with _offset_lock:
                _offsets[key]=entry
                if len(_offsets)>128:
                    _offsets.popitem(last=False)
    return point,list(reversed(history))


def _session_marks(info,tid):
    marks={}
    if info.get("id")==tid and info.get("path") and not info.get("forkedFromId"):
        try:
            _scan(info["path"],tid,None,markers=marks)
        except meter.UNAVAILABLE:
            marks.clear()
    return marks


def recorded_access(info,tid,turn):
    """Historical indicators only. Never use them as send options or write authority."""
    prior,reviewer,read_only=_session_marks(info,tid).get("review",(None,None,False))
    return (reviewer,read_only) if turn and prior==turn else (None,False)


def recorded_reviewer(info,tid,turn):
    return recorded_access(info,tid,turn)[0]


def review_evidence(db,owner,info,tid,turn,reviewer,read_only):
    """Only report a route when an exact native turn has a local receipt."""
    if not reviewer and not read_only:
        return None
    marks=_session_marks(info,tid)
    if not turn or marks.get("review")!=(turn,reviewer,read_only):
        return None
    route="native"
    if operations.present(db):
        row=db.execute("""SELECT queuedStamp,queueProof,turn FROM desk_activity
            WHERE owner=? AND worker=? ORDER BY id DESC LIMIT 1""",
            (operations.identity(owner),operations.identity(tid))).fetchone()
        if row and row[2]==turn:
            if row[0] and row[1]:
                route="desktop-queue"
            elif not row[0] and not row[1]:
                route="overview-live"
    return dict(turn=turn,source="turn_context",route=route,utc=marks.get("reviewAt"))


def delivery_marks(info,tid,run=None):
    """Only verified session envelopes and the owned live run are evidence."""
    marks=_session_marks(info,tid)
    marks.pop("review",None)
    marks.pop("reviewAt",None)
    if run and getattr(run,"tid",None)==tid and getattr(run,"context_reset",None):
        marks["event"]=run.context_reset
        marks["native"]=operations.identity(run.turn)
    return marks


def _native(info,tid,turns):
    model=_model(info.get("model"))
    point,history=None,[]
    if info.get("path") and not info.get("forkedFromId"):
        try:
            point,history=_scan(info["path"],tid,model)
        except meter.UNAVAILABLE:
            pass
    if not history:
        for turn in turns:
            if turn.get("status")!="completed":
                continue
            if any(i.get("type")=="contextCompaction" for i in turn.get("items",[])):
                ts=turn.get("completedAt")
                history.append(dict(utc=_utc(ts) if type(ts) in (float,int) and 0<ts<253402300799 else None,
                                    state="completed",detail=_local_text('contextdesk.native')))
    if point and model and point["model"]!=model:
        point=None
    return point or _point(model=model),history[:20]


class _Compact(live.Run):
    """A non-steerable execution slot, never a regular turn/start request."""
    def __init__(self,tid):
        super().__init__(tid)
        # The native response is {}, so reserve with a separate, local ID.
        self.turn="compact/"+str(uuid.uuid4())
        self.state="compacting"
        self.steps["compact"]=_local_text('contextdesk.init')
        self.native=None
        self.seen=False
        self.sent=False
        self.timer=None

    def view(self,turn=None,after=None):
        # Keep the activity/watch ID stable. The native compaction can already
        # be the history head by the time a watcher first sees this slot.
        return dict(super().view(turn,after),compaction=True,canSteer=False)

    def finish(self,state):
        if self.timer:
            self.timer.cancel()
        if self.sent:
            self.context_point=_point(stamp=time.time(),source="live",model=getattr(self,"context_model",None))
        super().finish(state)

    def event(self,message):
        with self.cv:
            if "id" in message:
                self._unsupported(message)
                return
            p=message.get("params") or {}
            if not self.sent or not self.active or p.get("threadId")!=self.tid:
                return
            turn=p.get("turn") or {}
            ident=live._turn_id(p)
            if not ident or (self.native and self.native!=ident):
                return
            if message["method"]=="turn/started" or _compact_event(message):
                self.native=ident
                self.seen=self.seen or _compact_event(message)
            if message["method"]=="turn/completed" and ident==self.native:
                status=turn.get("status")
                if status not in live.FINAL or status=="completed" and not self.seen:
                    status="lost"
                self.finish(status)
                self.pipe.close()

    def submit(self):
        with self.cv:
            if not self.active:
                raise ValueError(_local_text('contextdesk.submit'))
            self.sent=True
            self.timer=threading.Timer(180,self.close)
            self.timer.daemon=True
            self.timer.start()
        try:
            result=self.pipe.call("thread/compact/start",dict(threadId=self.tid))
            if not isinstance(result,dict):
                raise ValueError
        except meter.UNAVAILABLE:
            self.close()
        return "running" if self.active else self.state


def _point_for(server,tid,point):
    hub=getattr(getattr(server,"chats",None),"hub",None)
    run=hub.lookup(tid) if hub else None
    other=getattr(run,"context_point",None)
    if isinstance(other,dict) and (other["stamp"] or 0)>(point["stamp"] or 0):
        return other
    return point


def summary(db,editor,server=None,workers=()):
    result=dict(_policy(db),threads={})
    if not server:
        return result
    cache=getattr(getattr(server,"contextdesk",None),"cache",{})
    # Reuse the same short-lived membership evidence as Directory.validate.
    # Do not initiate a second thread/list on every snapshot. A board with
    # no bound tasks can skip validation, so never trust an expired result.
    directory=getattr(server,"directory",None)
    lock=getattr(directory,"lock",None)
    with lock if hasattr(lock,"__enter__") else nullcontext():
        entries=getattr(directory,"entries",None)
        expires=getattr(directory,"expires",None)
        if not isinstance(entries,dict) or not isinstance(expires,(float,int)) or time.monotonic()>=expires:
            entries=None
    if not entries or server.owner not in entries or server.owner!=ledger.meta(db,"coordinator"):
        cache.clear()
        return result
    visible={server.owner}|{w["id"] for w in workers if w["id"] in entries}
    for tid in set(cache)-visible:
        cache.pop(tid,None)
    if not editor:
        return result
    for tid in visible:
        point=_point_for(server,tid,cache.get(tid,_point()))
        if point["stamp"] or point["model"]:
            role="coordinator" if tid==server.owner else "worker"
            result["threads"][tid]=_display(point,effective(result,role))
    return result


def _member(db,server,tid,send):
    if not isinstance(tid,str) or not threads.THREAD_ID.fullmatch(tid):
        raise ValueError(_local_text('contextdesk.member'))
    verified=threads._list(send,Path.cwd())
    if server.owner not in verified or tid not in verified or ledger.was_deleted(db,tid):
        raise ValueError(_local_text('contextdesk.member_2'))
    if tid!=server.owner:
        return ledger.worker(db,tid,verified)


def _check_info(info,tid):
    if not meter._identity(info,tid):
        raise ValueError(_local_text('contextdesk.check_info'))


def _idle(db,s,tid,row,send):
    import successor
    ledger.require_dispatch(db)
    if tid.lower()==s.owner.lower():
        raise ValueError(_local_text('contextdesk.idle'))
    if row["resolved"]:
        raise ValueError(_local_text('contextdesk.idle_2'))
    if successor.is_locked(db,tid):
        raise ValueError(_local_text('contextdesk.idle_3'))
    if operations.present(db) and db.execute("""SELECT 1 FROM desk_activity WHERE owner=? AND worker=?
            AND (state IN ('running','queued') OR retry IN ('dispatch','waiting','requested','manual'))""",
            (operations.identity(s.owner),operations.identity(tid))).fetchone():
        raise ValueError(_local_text('contextdesk.idle_4'))
    info,stamp=thread_actions.check_idle(send,s.chats.hub,tid,False,s.owner)
    _check_info(info,tid)
    if not stamp[0] or info.get("canAcceptDirectInput") is False:
        raise ValueError(_local_text('contextdesk.idle_5'))
    return [tid,row["revision"],stamp[:3],info.get("projectId"),s.owner,
            ledger.meta(db,"project-revision")]


def _read(db,s,tid,cache):
    with threads.connection(experimental=True) as send:
        row=_member(db,s,tid,send)
        info=send("thread/read",dict(threadId=tid,includeTurns=False),101)["thread"]
        _check_info(info,tid)
        try:
            turns=send("thread/turns/list",dict(threadId=tid,itemsView="summary",
                       sortDirection="desc",limit=20),102)["data"]
        except meter.UNAVAILABLE:
            turns=[]
        try:
            _idle(db,s,tid,row,send)
            reason=""
        except ValueError as exc:
            reason=str(exc)
    point,history=_native(info,tid,turns)
    point=_point_for(s,tid,point)
    run=s.chats.hub.lookup(tid)
    if not history:
        history=list(getattr(run,"context_history",[]))
    state=None
    settling=False
    if isinstance(run,_Compact):
        state="running" if run.active else run.state
        # The scheduler releases the activity slot on its next tick. Keep the
        # controls locked and signal a short read-only refresh for this turn.
        if state=="completed" and reason and time.time()-run.updated<20:
            settling=any(r["turn"]==run.turn and r["worker"]==operations.identity(tid)
                         for r in operations.active(db,s.owner))
        if state!="completed" or not history:
            history.insert(0,dict(utc=_utc(run.updated),state=state,detail=_STATES[state]))
    if tid!=s.owner:
        ledger.worker(db,tid,{tid})
    s.lifecycle.check_board(db)
    if ledger.meta(db,"coordinator")!=s.owner:
        raise ValueError(_local_text('contextdesk.read'))
    cache[tid]=point
    policy=_policy(db)
    scope=effective(policy,"coordinator" if tid==s.owner else "worker")
    view=_display(point,scope)
    requested=thread_config(db,tid)
    return dict(view,thread=tid,provider=_model(info.get("modelProvider")),state=state,settling=settling,canCompact=not reason,reason=reason,
                policy=scope,followWorker=policy["followWorker"],
                requested=requested.get(LIMIT),requestedPercent=requested.get(PERCENT),history=history[:20],
                hint="" if view["used"] and view["window"] else _NO_DATA)


def _save(db,s,req):
    sync="nativeRevision" in req
    keys=set(req)-{"op","revision","nativeRevision"}
    legacy=keys=={"remind","limit"}
    if (legacy and sync) or (not legacy and keys!=FIELDS.union(ROLES)):
        raise ValueError(_local_text('contextdesk.save'))
    scope={key:req[key] for key in keys & FIELDS}
    if legacy:
        scope.update(handoff=90,percent=None)
    updated=_validate(scope)
    if not legacy:
        for role in ROLES:
            updated[role]=_validate(req[role],partial=True)
    if s.owner not in (s.directory.read(force=True) or {}):
        raise ValueError(_local_text('contextdesk.save_2'))
    db.execute("BEGIN IMMEDIATE")
    ledger.require_active(db)
    s.lifecycle._admin(db,s,True)
    previous=_policy(db)
    rev=previous["revision"]
    if type(req.get("revision")) is not int or req["revision"]!=rev:
        raise ValueError(_local_text('contextdesk.save_3'))
    if legacy:
        if "worker" in json.loads(ledger.meta(db,KEY) or "{}"):
            raise ValueError(_local_text('contextdesk.save_3'))
        updated={key:req[key] for key in keys}
    else:
        before=effective(previous,"worker")
        after=effective(updated,"worker")
        # An explicit role selection can equal the project default. It still
        # supersedes older per-thread pins, unlike edits to alert levels.
        changed_source=("limit" in previous["worker"])!=("limit" in updated["worker"])
        changed=changed_source or any(before[k]!=after[k] for k in ("percent","limit"))
        # Older panels only asked to edit board settings. Never infer consent
        # to write TOML or silently split a previously synced worker policy.
        if previous.get("nativeWorker") and changed and not sync:
            raise ValueError(_local_text('contextdesk.save_5'))
        if sync or previous.get("nativeWorker"):
            updated["nativeWorker"]=True
        updated["followWorker"]=sync or previous["followWorker"] or changed
    updated["revision"]=rev+1
    ledger.put(db,KEY,json.dumps(updated))
    result=dict(_policy(db),notice=_local_text('contextdesk.save_4'))
    if sync:
        result["native"]=native_compaction.apply(db,s,rev,req["nativeRevision"],_resolve(after))
    return result


class Manager:
    def __init__(self):
        self.cache={}
        self.tickets={}
        self.usage=thread_usage.History()

    def process(self,db,server,req,editor):
        server.lifecycle._admin(db,server,editor)
        op=req["op"]
        if op=="context-usage":
            return self.usage.read(db,server,req)
        if op=="context-native-read" and set(req)=={"op"}:
            policy=_policy(db)
            result=native_compaction.read(db,server,policy["revision"])
            if _policy(db)!=policy:
                raise ValueError(_local_text('contextdesk.process_3'))
            return result
        if op=="context-save":
            return _save(db,server,req)
        if op=="context-read":
            result=_read(db,server,req.get("thread"),self.cache)
            if req.get("includeNative") is True and ledger.project_state(db)=="active":
                try:
                    native=native_compaction.read(db,server,_policy(db)["revision"],thread=result)
                    result["native"]=dict(effective=native["effective"],local=native["local"],
                                          managed=native["managed"],resolvedWindow=native["resolvedWindow"],
                                          fixedCap=native["fixedCap"])
                except ValueError:
                    result["native"]=None
            return result
        ledger.require_dispatch(db)
        now=time.monotonic()
        self.tickets={k:t for k,t in list(self.tickets.items())[-15:] if t[0]>now}
        if op=="context-preview":
            tid=req.get("thread")
            with threads.connection(experimental=True) as send:
                row=_member(db,server,tid,send)
                proof=_idle(db,server,tid,row,send)
            ticket=secrets.token_urlsafe(24)
            self.tickets[ticket]=(now+120,proof)
            return dict(ticket=ticket,notice=_local_text('contextdesk.process_6')+row["label"]+_local_text('contextdesk.process_4'))
        if op!="context-apply" or set(req)!={"op","ticket"} or type(req["ticket"])!=str:
            raise ValueError(_local_text('contextdesk.process'))
        saved=self.tickets.pop(req["ticket"],None)
        if not saved:
            raise ValueError(_local_text('contextdesk.process_2'))
        until,proof=saved
        tid=proof[0]
        db.execute("BEGIN IMMEDIATE")
        server.lifecycle._admin(db,server,editor)
        try:
            operations.ensure(db,server.owner,tid)
        except operations.SlotBusy as exc:
            raise ValueError(str(exc)) from None

        def verify(send):
            row=_member(db,server,tid,send)
            if proof!=_idle(db,server,tid,row,send) or time.monotonic()>=until:
                raise ValueError(_local_text('contextdesk.verify'))

        with threads.connection(experimental=True) as send:
            verify(send)
        run=_Compact(tid)
        try:
            run.previous_turn=proof[2][0]
            run.context_config=resume_config(db,tid)
            try:
                run.connect()
            except channel.Occupied:
                # Occupied is a typed pre-submission refusal. Do not expose
                # native errors or convert other transport failures into it.
                raise ValueError(OCCUPIED) from None
            except stdio_transport.Unconfirmed:
                raise ValueError(_local_text('contextdesk.process_5')) from None
            verify(run.pipe.call)
            server.chats.hub.register(run)
            server.chats.invalidate_offers(tid)
            operations.record(db,server.owner,tid,run.turn,source="compact",allow_auto=False)
            self.tickets.clear()
            state=run.submit()
            if run.sent and state not in ("failed","interrupted"):
                import settings
                settings.invalidate(db,tid)
        except Exception:
            run.close()
            raise
        return dict(notice=_STATES[state],state=state)
