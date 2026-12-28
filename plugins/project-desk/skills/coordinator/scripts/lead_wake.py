"""Opt-in temporary or project-persistent subscription to new submissions.

Only record references and verification instructions enter the existing chat.
Starting a review or receiving a queue receipt is never acceptance of the work.
"""
from desk_catalog import native as _local_text
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3
import threading
import time

import channel
import direct
import lead_handoff
import lead_reports
import ledger
import live
import operations
import relay
import review_batches
import threads
import wake_binding as binding


BUSY = _local_text('lead_wake.labels')
FULL = _local_text('lead_wake.labels_2')
OFFLINE = _local_text('lead_wake.labels_3')
UNKNOWN = _local_text('lead_wake.labels_4')
QUEUED = _local_text('lead_wake.labels_5')
STARTED = _local_text('lead_wake.labels_6')
UNCONFIRMED = _local_text('lead_wake.labels_7')
LISTENING = _local_text('lead_wake.labels_8')
REVIEWS_ONLY = _local_text('lead_wake.labels_9')
KEY = "lead-wake"
VERSION = "lead-wake-version"
INVALID = _local_text('lead_wake.labels_10')


def _version(db):
    # Keep the concurrency token independent of the grant being decoded.
    raw=ledger.meta(db,VERSION) if db is not None else None
    if isinstance(raw,str) and len(raw)<=16 and raw.isascii() and raw.isdigit() and int(raw)<2**53-1:
        return int(raw)
    return 0


def revoke(db, current=None):
    """Discard both the grant and its private cursor on restoration or transfer."""
    review_batches.invalidate(db,retire=True)
    prior=max(_version(db),_version(current))
    if prior or ledger.meta(db,KEY) is not None:
        ledger.put(db,VERSION,str(prior+1))
    db.execute("DELETE FROM desk_meta WHERE name=?", (KEY,))
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_lead_attempts'").fetchone():
        db.execute("DELETE FROM desk_lead_attempts")


def _project_id(project):
    if project is not None and (not isinstance(project,str) or not project.strip()):
        raise ValueError(OFFLINE)
    return operations.identity(json.dumps(project))


def establish_identity(db, server):
    """Upgrade only a valid, still-exact subscription with a verified live owner."""
    raw = ledger.meta(db, KEY)
    if (not raw or os.getenv("CODEX_THREAD_ID") != server.owner or LeadWake._paused(db)):
        return
    try:
        row = binding.original(db, raw, server.owner, _version(db))
        if row.keys() != binding.BASE or not binding.bound(db, KEY, row, binding.BASE):
            return
        upgraded = binding.seal(db, KEY, row)
        if "proof" not in upgraded:
            return
        verified = server.directory.read(force=True)
        if not verified or server.owner not in verified or _project_id(verified.account_project) != row["project"]:
            return
        db.execute("BEGIN IMMEDIATE")
        server.lifecycle._admin(db, server, True)
        if (not LeadWake._paused(db) and ledger.meta(db, KEY) == raw and _version(db) == row["serial"]
                and binding.seal(db, KEY, row) == upgraded):
            db.execute("SELECT kind,number,outcome FROM desk_lead_attempts LIMIT 1")
            ledger.put(db, KEY, json.dumps(upgraded))
    except (ValueError, TypeError, KeyError, OSError, AttributeError, RecursionError, sqlite3.Error):
        return


class _ReviewTurn(live.Run):
    """Ask for read-only inspection without changing sticky thread settings.

    The native turn inherits the existing sandbox and reviewer. Do not set
    read_only_turn here: sandboxPolicy and approvalPolicy also change future
    turns. Reject any server request routed to this unattended client, including
    requests received before the turn/start reply. Never leave them pending.
    """
    def event(self,message):
        if "id" in message:
            with self.cv:
                self._unsupported(message)
            return
        super().event(message)


def _pending(db, owner, after):
    """Separate task, review and decision references. Do not forward sender text."""
    import reviews
    if relay.exists(db):
        rows = db.execute("""SELECT m.id,m.sender,m.task FROM desk_messages m
            JOIN tasks t ON m.task=t.id JOIN task_links l ON l.task=t.id
            WHERE m.id>? AND m.recipient=? AND m.kind='submit' AND m.state='pending'
            AND t.archived=0 AND t.state='review' AND l.ended IS NULL
            AND m.sender=l.worker AND m.sender=m.responsible ORDER BY m.id""", (after[0],owner))
        for mid,sender,task in rows:
            yield ("submit",relay.identifier(mid),sender,relay.identifier(task))
    for row in reviews.pending(db,owner):
        if row["id"]>after[1]:
            yield ("review",relay.identifier(row["id"]),row["sender"],None)
    # A missing cursor means no consent for that feed, even after a restart.
    if len(after)==3:
        yield from direct.pending_decisions(db,owner,after[2])


def _prompt(item,db=None,*,desktop=False):
    kind,number,_,task=item
    if kind=="decision":
        return direct.decision_prompt(db,number,desktop=desktop)
    # 'team inbox' would require a write. Only inspect this pending submission.
    command=f"review inspect {number}"+(f" --task {task}" if kind=="submit" else "")
    return (_local_text('lead_wake.prompt').format(command))


def _idle(send, owner, project):
    info=send("thread/read",dict(threadId=owner,includeTurns=False),201)["thread"]
    live.check_identity(info,owner,project)
    if info["status"]["type"] not in ("idle","notLoaded"):
        return None
    page=send("thread/turns/list",dict(threadId=owner,limit=1,itemsView="summary",
                                       sortDirection="desc"),202)
    if page.get("threadId",owner)!=owner:
        return None
    turns=page["data"]
    if (not turns or turns[0].get("threadId",owner)!=owner
            or turns[0]["status"]!="completed" or not turns[0].get("completedAt")
            or not isinstance(turns[0]["id"],str) or not turns[0]["id"]):
        return None
    queue=send("thread/queue/list",dict(threadId=owner,limit=1),203)
    if queue.get("threadId",owner)!=owner or queue["data"]!=[] or queue.get("nextCursor"):
        return None
    return turns[0]["id"]


class LeadWake:
    def __init__(self):
        self.lock=threading.RLock()
        self.serial=self.budget=self.used=self.until=self.deadline=0
        self.note=""
        self.enabled=self.always=self.suspended=False
        self.saved=None
        self.batch_checks={}
        self.rebind=None
        self.reports=False

    def _on(self):
        if self.always:
            return self.enabled and not self.suspended
        return (self.enabled and self.used<self.budget and time.time()<self.until
                and time.monotonic()<self.deadline)

    def status(self,db=None):
        with self.lock:
            if db is not None and self.always:
                self.suspended=self._paused(db)
            active=self._on()
            note=self.note
            if self.enabled and not active and not self.always:
                note=(_local_text('lead_wake.status') if self.used>=self.budget else _local_text('lead_wake.status_2'))+" · "+note
            return dict(active=active,used=self.used,budget=self.budget,until=int(self.until),
                        **({"rebind":self.rebind} if self.rebind else {}),
                        decisions=(active or self.always) and len(self.after)==3,
                        serial=self.serial,note=note,always=self.always,suspended=self.suspended)

    def stop(self):
        # Retire this in-memory manager. Only an explicit stop or a change of
        # authority revokes a saved grant in the caller's board transaction.
        with self.lock:
            if self.always:
                self.saved=None
            self.enabled=self.always=self.suspended=False
            self.reports=False
            self.note=_local_text('lead_wake.stop')

    @staticmethod
    def _paused(db):
        return ledger.project_state(db)!="active" or not ledger.dispatch_allowed(db) or bool(lead_handoff.pending(db))

    def _matches(self,db):
        return self.serial==_version(db) and self.saved==ledger.meta(db,KEY)

    def _resume(self,db,server,raw):
        try:
            value=binding.original(db,raw,server.owner,self.serial)
            used=db.execute("SELECT count(*) FROM desk_lead_attempts").fetchone()[0]
            latest=db.execute("SELECT outcome FROM desk_lead_attempts ORDER BY rowid DESC LIMIT 1").fetchone()
            if not server.lifecycle.board or not binding.bound(db,KEY,value,binding.BASE):
                self.rebind=binding.renewal(db,value)
                return False
        except (ValueError,TypeError,KeyError,OSError,RecursionError,sqlite3.Error):
            return False
        self.owner=server.owner
        self.project=value["project"]
        self.board=server.lifecycle.board
        self.after=tuple(value["after"])
        self.used=used
        listening=LISTENING if len(self.after)==3 else REVIEWS_ONLY
        self.note=latest[0] if latest and latest[0] in (UNKNOWN,UNCONFIRMED,STARTED,QUEUED) else listening
        self.enabled=self.always=True
        return True

    def restore(self,db,server):
        """Rehydrate local state only. Every actual dispatch still needs native checks."""
        with self.lock:
            if os.getenv("CODEX_THREAD_ID")!=server.owner:
                if self.enabled:
                    self.stop()
                return
            server.lifecycle._admin(db,server,True)
            self.reports=ledger.meta(db,lead_reports.KEY) is not None
            raw=ledger.meta(db,KEY)
            version=_version(db)
            missing=self.always and not db.execute("""SELECT 1 FROM sqlite_master
                         WHERE type='table' AND name='desk_lead_attempts'""").fetchone()
            if raw!=self.saved or version!=self.serial or missing or self.rebind:
                self.enabled=self.always=self.suspended=False
                self.rebind=None
                self.used=self.budget=self.until=self.deadline=0
                self.note=""
                self.serial=version
                if raw is not None and not self._resume(db,server,raw):
                    self.note=_local_text("report.rebind") if self.rebind else INVALID
                self.saved=raw
            if self.always:
                self.suspended=self._paused(db)

    def transition(self,db,server):
        with self.lock:
            if self.always:
                self.restore(db,server)
            else:
                self.stop()

    def configure(self,db,server,req):
        action=req.get("action")
        extend=action=="enable-decisions"
        renew=action=="rebind"
        persistent=action=="always" or extend or renew
        minutes,budget=req.get("minutes"),req.get("budget")
        if (set(req)-{"op","action","serial","minutes","budget"}-({"ref"} if renew else set())
                or action not in ("enable","always","stop","enable-decisions","rebind")
                or (renew and set(req)!={"op","action","serial","ref"})
                or (extend and set(req)!={"op","action","serial"})
                or type(req.get("serial")) is not int or (action=="enable" and
                (type(minutes) is not int or minutes not in (15,60,120)
                 or type(budget) is not int or not 1<=budget<=12))):
            raise ValueError(_local_text('lead_wake.configure'))
        server.lifecycle._admin(db,server,True)
        if action!="stop":
            ledger.require_dispatch(db)
            verified=server.directory.read(force=True)
            relay.active(db,server.owner,verified)
        db.execute("BEGIN IMMEDIATE")
        server.lifecycle._admin(db,server,True)
        with self.lock:
            self.restore(db,server)
            if req["serial"]!=self.serial:
                raise ValueError(_local_text('lead_wake.configure_3'))
            if (renew and (not self.rebind or req.get("ref")!=self.rebind["ref"])
                    or self.rebind and not renew and action!="stop"):
                raise ValueError(_local_text('lead_wake.configure_3'))
            config=dict(serial=self.serial+1)
            if action!="stop":
                ledger.require_dispatch(db)
                if lead_handoff.pending(db):
                    raise ValueError(_local_text('lead_wake.configure_4'))
                project=getattr(verified,"account_project",...)
                if persistent:
                    if not server.lifecycle.board:
                        raise ValueError(OFFLINE)
                    project=_project_id(project)
                    if self.always and self.project!=project:
                        raise ValueError(_local_text('lead_wake.configure_3'))
                    if self.always and not extend:
                        return self.status()
                if renew:
                    previous=binding.original(db,self.saved,server.owner,self.serial)
                    if previous["project"]!=project or self.rebind!=binding.renewal(db,previous):
                        raise ValueError(_local_text('lead_wake.configure_3'))
                    after=tuple(operations.maximum(db,name) for name in
                                ("desk_messages","desk_reviews","desk_notices")[:len(previous["after"])])
                elif extend:
                    # Add only the newly authorized feed under the same writer
                    # lock as notice submission. Never revoke the review grant.
                    if not self.always or len(self.after)!=2 or self.board!=server.lifecycle.board:
                        raise ValueError(_local_text('lead_wake.configure_3'))
                    after=(*self.after,operations.maximum(db,"desk_notices"))
                else:
                    after=(operations.maximum(db,"desk_messages"),operations.maximum(db,"desk_reviews"),
                           operations.maximum(db,"desk_notices"))
                if persistent:
                    config.update(after=after,owner=operations.identity(server.owner),
                                  board=server.lifecycle.board,project=project)
                    config=binding.seal(db,KEY,config)
            if not extend and not renew:
                revoke(db)
            ledger.put(db,VERSION,str(config["serial"]))
            if action=="always":
                db.execute("""CREATE TABLE IF NOT EXISTS desk_lead_attempts(
                    kind TEXT NOT NULL, number INTEGER NOT NULL, outcome TEXT NOT NULL,
                    PRIMARY KEY(kind,number))""")
            if persistent:
                ledger.put(db,KEY,json.dumps(config))
            db.commit()
            self.restore(db,server)
            if self.serial!=config["serial"] or self.always!=persistent or (persistent and self.after!=after):
                raise ValueError(_local_text('lead_wake.configure_3'))
            if action=="stop":
                self.note=_local_text('lead_wake.configure_2')
            elif action=="enable":
                self.after=after
                self.owner=server.owner
                self.project=project
                self.board=server.lifecycle.board
                self.revision=ledger.meta(db,"project-revision")
                self.until=time.time()+minutes*60
                self.deadline=time.monotonic()+minutes*60
                self.used,self.budget,self.seen=0,budget,set()
                self.note=LISTENING
                self.enabled=True
            return self.status()

    def _report(self,serial,note):
        with self.lock:
            if self.serial==serial:
                self.note=note

    def _candidates(self,db,server,serial,verified=None):
        # Call only under the lifecycle gate. Recheck everything after native reads.
        with self.lock:
            if self.serial!=serial or not self._on():
                return []
            try:
                server.lifecycle._admin(db,server,True)
                if (self.owner!=server.owner or self.board!=server.lifecycle.board or not self._matches(db)):
                    raise ValueError
                if self.always:
                    if not binding.bound(db,KEY,binding.original(db,self.saved,self.owner,serial),binding.BASE):
                        raise ValueError
                    self.suspended=self._paused(db)
                    if self.suspended:
                        return []
                elif self.revision!=ledger.meta(db,"project-revision") or self._paused(db):
                    raise ValueError
            except ValueError:
                self.stop()
                return []
            now=time.monotonic()
            self.batch_checks={k:v for k,v in self.batch_checks.items() if v>now}
            items=[]
            for item in _pending(db,self.owner,self.after):
                kind,number,sender,task=item
                seen=(db.execute("SELECT 1 FROM desk_lead_attempts WHERE kind=? AND number=?",
                                 (kind,number)).fetchone() if self.always else (kind,number) in self.seen)
                if seen or sender==self.owner:
                    continue
                part=review_batches.part(db,item[:2])
                if part and (part["ticket"] or part["posted"] or part["batch"] in self.batch_checks):
                    continue
                try:
                    if verified is None:
                        if ledger._linked_worker(db,sender)["resolved"]:
                            continue
                    else:
                        relay.active(db,sender,verified)
                    ledger.check_handover(db,sender,task)
                except ValueError:
                    continue
                items.append(item)
            if items:
                slots=operations.capacity(db,self.owner)
                if slots.full or slots.occupied(self.owner):
                    self.note=FULL
                    return []
                if server.chats.hub.active(self.owner):
                    self.note=BUSY
                    return []
            return items

    def tick(self,server,scheduler):
        gate=server.lifecycle
        if self.enabled:
            review_batches.verify_consumption(server,scheduler,self)
        with self.lock:
            if not self._on() and not self.reports:
                return
            serial,owner=self.serial,server.owner
        if self.reports:
            lead_reports.verify(server,scheduler)
        if not gate.lock.acquire(blocking=False):
            return
        try:
            if not scheduler._current(gate):
                return
            with closing(ledger.connect()) as db:
                selection=receipt=None
                grouped=False
                checked=set()
                report=lead_reports.grant(db) if self.reports else None
                candidates=lead_reports.candidates(db,server,report) if report else []
                if candidates:
                    project,always=report["project"],True
                else:
                    report=None
                    candidates=self._candidates(db,server,serial)
                    receipt=review_batches.finished(db,serial) if self._on() else None
                    if receipt and receipt["batch"] in self.batch_checks:
                        receipt=None
                    if not candidates and not receipt:
                        return
                    grouped=review_batches.exists(db)
                    project,always=self.project,self.always
        finally:
            gate.lock.release()

        # No SQLite handle or lifecycle gate during potentially slow directory,
        # account, runtime, queue and transcript checks. Verify the same
        # membership and baseline on the final writer before admission.
        try:
            with threads.budget(6,cancel=scheduler.stop_event),threads.connection(experimental=True) as send:
                verified=threads._list(send,Path.cwd(),owner=owner)
                actual=_project_id(verified.account_project) if always else verified.account_project
                if ((project is not ... and actual!=project)
                        or (not receipt and not any(item[2] in verified for item in candidates))):
                    self._report(serial,OFFLINE)
                    return
                baseline=_idle(send,owner,verified.account_project)
                if baseline is None:
                    self._report(serial,BUSY)
                    return
                if grouped:
                    with closing(ledger.connect()) as db:
                        selection=review_batches.plan(db,[i for i in candidates if i[2] in verified],receipt)
                    if selection:
                        try:
                            checked=review_batches.screen(server,scheduler,self,serial,selection,send,verified,baseline)
                        except (ValueError,KeyError,TypeError,AttributeError,RuntimeError,OSError,EOFError):
                            # Keep ambiguous groups on hold without starving other feeds.
                            with self.lock:
                                if self.serial==serial:
                                    self.batch_checks[selection[0]]=time.monotonic()+60
                                    self.note=UNCONFIRMED
                            return
                        if not checked:
                            return
                # A busy desktop writer is the only queue fallback. Never
                # try a second submission after a failed or uncertain start.
                run=_ReviewTurn(owner)
                run.owner=owner
                run.account_project=verified.account_project
                try:
                    try:
                        run.connect()
                    except channel.Occupied:
                        run.close()
                        run=None
                    if run is not None:
                        send=run.pipe.call
                    current=threads._list(send,Path.cwd(),owner=owner)
                    if (current.account_project!=verified.account_project
                            or _idle(send,owner,current.account_project)!=baseline):
                        self._report(serial,BUSY)
                        return
                    if not gate.lock.acquire(blocking=False):
                        return
                    try:
                        if not scheduler._current(gate) or server.lead_wake is not self:
                            return
                        with closing(ledger.connect()) as db, db:
                            db.execute("PRAGMA busy_timeout=100")
                            db.execute("BEGIN IMMEDIATE")
                            ready=(lead_reports.candidates(db,server,report,current) if report
                                   else self._candidates(db,server,serial,current))
                            for item in ready:
                                if item in candidates:
                                    if not selection and review_batches.part(db,item[:2]):
                                        continue
                                    group=(review_batches.group(db,ready,item,checked,current) if selection else [])
                                    if selection and not group:
                                        continue
                                    self._deliver(db,serial,owner,item,baseline,send,run,server,current,report,group)
                                    return
                    finally:
                        gate.lock.release()
                finally:
                    if run is not None and not run.turn:
                        run.close()
        except (ValueError,OSError,EOFError,KeyError,TypeError,AttributeError,RuntimeError,sqlite3.Error):
            self._report(serial,OFFLINE)

    def _deliver(self,db,serial,owner,item,baseline,send,run,server,current,report=None,group=None):
        if not report and not group:
            text=_prompt(item,db,desktop=run is None)
        operations.ensure(db,owner,owner)
        with self.lock:
            if self.serial!=serial or (not report and (not self._on() or (not self.always and item[:2] in self.seen))):
                return
            if run is not None:
                if not run.active or run.eof or run.turn or run.tid!=owner:
                    raise ValueError
                server.chats.hub.register(run)
            # No worker scope or automatic quota retry for a Coordinator.
            # A missing proof holds a slot until native settlement determines
            # the queue is empty and the turn is idle, then reports uncertainty.
            key=operations.identity(owner)
            scope=review_batches.SCOPE if group else "report" if report else ""
            slot=db.execute("""INSERT INTO desk_activity(owner,worker,source,state,scope,
                        automatic,queuedStamp,created) VALUES(?,?,'lead-wake','queued',?,0,?,?)""",
                        (key,key,scope,baseline,int(time.time()))).lastrowid
            # Spend once before crossing the transport boundary, even if the
            # reply is lost. A new permit starts after the current high-water marks.
            pending_note=UNCONFIRMED if run is not None else UNKNOWN
            if report:
                text=lead_reports.reserve(db,report,item,slot,current)
                server.lifecycle._admin(db,server,True)
                held=db.execute("""SELECT 1 FROM desk_activity WHERE id=? AND owner=? AND worker=?
                    AND source='lead-wake' AND state='queued' AND queuedStamp=? AND queueProof IS NULL""",
                    (slot,key,key,baseline)).fetchone()
                slots=operations.capacity(db,owner)
                if not held or slots.used>slots.limit:
                    return
            elif self.always or group:
                if group:
                    text,ticket=review_batches.reserve(db,group,slot,self)
                # Spend the unique attempt and take capacity in the same durable
                # transaction, before turn/start or queue/add can possibly run.
                if self.always:
                    db.execute("INSERT INTO desk_lead_attempts VALUES (?,?,?)",(*item[:2],pending_note))
                db.commit()
                if not self.always:
                    self.seen.update(source[:2] for source,_ in group)
                self.used+=1
                self.note=pending_note
                db.execute("BEGIN IMMEDIATE")
                server.lifecycle._admin(db,server,True)
                held=db.execute("""SELECT 1 FROM desk_activity WHERE id=? AND owner=? AND worker=?
                    AND source='lead-wake' AND state='queued' AND queuedStamp=? AND queueProof IS NULL""",
                    (slot,key,key,baseline)).fetchone()
                slots=operations.capacity(db,owner)
                if (not self._matches(db) or self._paused(db)
                        or not held or slots.used>slots.limit
                        or item not in _pending(db,owner,self.after)):
                    return
                if group:
                    if not self.always and (time.time()>=self.until or time.monotonic()>=self.deadline
                            or self.revision!=ledger.meta(db,"project-revision")):
                        return
                    pending=set(_pending(db,owner,self.after))
                    if any(source not in pending for source,_ in group):
                        return
                    review_batches.claimed(db,group,ticket,current)
                else:
                    relay.active(db,item[2],current)
                    ledger.check_handover(db,item[2],item[3])
            else:
                self.seen.add(item[:2])
                self.used+=1
                self.note=pending_note
        def received(note):
            if report:
                lead_reports.received(db,slot,"started" if note==STARTED else "queued")
                return
            if group:
                review_batches.received(db,slot,"started" if note==STARTED else "queued")
            if self.always:
                db.execute("UPDATE desk_lead_attempts SET outcome=? WHERE kind=? AND number=?",
                           (note,*item[:2]))
            self._report(serial,note)
        try:
            with threads.budget(2):
                if run is not None:
                    run.begin(text)
                    db.execute("""UPDATE desk_activity SET state='running',turn=?,
                               readOnlyTurn=0,queuedStamp=NULL WHERE id=?""",(run.turn,slot))
                    received(STARTED)
                    return
                data=live.input_data(text)
                response=send("thread/queue/add",dict(threadId=owner,**data),204)
                result=response["queuedSubmission"]
                if (report or group) and (response.get("threadId",owner)!=owner or result.get("input")!=data["input"]):
                    return
            if result["clientUserMessageId"]!=data["clientUserMessageId"] or result.get("threadId",owner)!=owner:
                return
            proof=operations.queue_proof(result["id"],data["clientUserMessageId"],text)
            if proof:
                db.execute("UPDATE desk_activity SET queueProof=? WHERE id=?",(proof,slot))
                received(QUEUED)
        except (ValueError,OSError,EOFError,KeyError,TypeError,AttributeError,RuntimeError,sqlite3.Error):
            return
