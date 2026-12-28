"""Bounded, opt-in delivery for new project messages. No login item or browser timer."""
from desk_catalog import native as _local_text
from contextlib import closing
import sqlite3
import threading
import time

import channel
import direct
import ledger
import membership
import relay
import thread_pair
import workflow


class Wake:
    def __init__(self):
        self.lock = threading.RLock()
        self.serial = 0
        self.targets = {}
        self.until = self.budget = self.used = self.after = 0
        self.direct_after=0
        self.note = ""
        self.retry = {}
        self.last = {}
        self.pair_wait = {}

    def _on(self):
        return bool(self.targets and self.used < self.budget and time.time() < self.until
                    and time.monotonic() < self.deadline)

    def status(self, workers):
        with self.lock:
            active = self._on()
            ids = [w["id"] for w in workers if active and not w["resolved"]
                   and self.targets.get(w["id"])==w["revision"]]
            note = self.note
            if not active and self.targets:
                note = (_local_text('wake.status_2') if self.used>=self.budget else _local_text('wake.status_3')) + (" · "+note if note else "")
            elif active and len(ids)!=len(self.targets):
                note = _local_text('wake.status')
            return dict(active=active,threads=ids,until=int(self.until),used=self.used,
                        budget=self.budget,note=note,serial=self.serial,directAfter=self.direct_after)

    def stop(self):
        with self.lock:
            self.serial += 1
            self.targets = {}
            self.note = _local_text('wake.stop')

    def configure(self, db, server, req):
        if req.get("action")=="stop":
            self.stop()
            return {"active":False}
        ledger.require_dispatch(db)
        ids = req.get("threads")
        minutes = req.get("minutes")
        budget = req.get("budget")
        if (req.get("action")!="enable" or not isinstance(ids,list) or not 1<=len(ids)<=12 or
                not all(isinstance(t,str) for t in ids) or len(set(ids))!=len(ids) or
                type(minutes)!=int or minutes not in (15,60,120) or
                type(budget)!=int or not 1<=budget<=12):
            raise ValueError(_local_text('wake.configure_2'))
        verified = server.directory.read(force=True)
        db.execute("BEGIN IMMEDIATE")
        ledger.check_root(db)
        ledger.require_dispatch(db)
        if ledger.meta(db,"coordinator")!=server.owner:
            raise ValueError(_local_text('wake.configure_3'))
        targets = {}
        for tid in ids:
            relay.active(db,tid,verified)
            ledger.check_handover(db,tid)
            targets[tid]=ledger.worker(db,tid,verified)["revision"]
        mid = db.execute("SELECT coalesce(max(id),0) FROM desk_messages").fetchone()[0] if relay.exists(db) else 0
        with self.lock:
            if req.get("serial")!=self.serial:
                raise ValueError(_local_text('wake.configure_4'))
            self.serial += 1
            self.targets = targets
            self.until = time.time()+minutes*60
            self.deadline = time.monotonic()+minutes*60
            self.budget, self.used, self.after = budget, 0, mid
            import operations
            self.direct_after=operations.maximum(db,"desk_notices")
            self.retry, self.last = {}, {}
            self.note = _local_text('wake.configure')
        return {"active":True}

    def _check(self, serial):
        if serial!=self.serial or not self._on():
            raise ValueError(_local_text('wake.check'))

    def _report(self, serial, mid, note, delay=45):
        with self.lock:
            if serial==self.serial:
                self.note = (_local_text('wake.report') if mid<0 else _local_text('wake.report_2'))+str(abs(mid))+" · "+note
                self.retry[mid] = time.monotonic()+delay

    def tick(self, db, server, remind):
        if ledger.project_state(db)!="active" or not ledger.dispatch_allowed(db):
            return
        grant=thread_pair.active(db)
        if grant and direct.tick(db,server,self,None,dict(zip(grant["threads"],grant["revisions"])),pair=grant):
            return
        with self.lock:
            if not self._on():
                return
            serial, after, targets = self.serial, self.after, self.targets.copy()
        if direct.tick(db,server,self,serial,targets):
            return
        if not relay.exists(db):
            return
        # No prompt text, file path, or label from a sender enters the native wake input.
        marks=",".join("?" for _ in targets)
        candidates=db.execute("""SELECT m.id,m.task,m.recipient,m.responsible,w.revision
            FROM desk_messages m JOIN tasks t ON t.id=m.task JOIN workers w ON w.id=m.recipient
            LEFT JOIN desk_messages p ON p.id=m.replyTo AND p.task=m.task
            WHERE m.id>? AND m.recipient IN ("""+marks+""") AND m.reminder IS NULL
            AND m.state='pending' AND w.resolved=0 AND t.archived=0 AND t.state NOT IN ('done','review')
            AND (m.kind IN ('assign','ask','handoff') OR (m.kind IN ('decision','reply')
                  AND p.kind IN ('ask','block','submit')))
            ORDER BY m.id""", (after,*targets)).fetchall()
        for row in candidates:
            mid,task,tid,assigned,rev = row
            with self.lock:
                if (rev!=targets[tid] or time.monotonic()<self.retry.get(mid,0)
                        or time.monotonic()-self.last.get(tid,-100)<20):
                    continue
            try:
                ledger.check_handover(db,tid,task)
            except ValueError:
                continue  # Leave the message pending and try another recipient.
            if server.chats.hub.active(tid):
                self._report(serial,mid,_local_text('wake.tick'),6)
                continue
            try:
                with db:
                    ledger.check_root(db)
                    if ledger.meta(db,"coordinator")!=server.owner:
                        self.stop()
                        return
                    if ledger.get_task(db,task)["thread"]!=assigned:
                        continue
                    workflow.check(db,task,"working")
                    status=server.chats.request(db,server.owner,tid,rev,limit=1)
                if status["status"]!="completed":
                    self._report(serial,mid,_local_text('wake.tick_2'),90)
                    continue
                if not status.get("ticket") or not status["paginated"]:
                    self._report(serial,mid,_local_text('wake.tick_3'))
                    continue

                def guard():
                    with self.lock:
                        self._check(serial)
                    ledger.require_dispatch(db)
                    ledger.check_handover(db,tid,task)
                    workflow.check(db,task,"working")

                with db:
                    guard()
                    result=remind(db,server,dict(message=mid,thread=tid,revision=rev,ticket=status["ticket"]),guard)
                if result["reminder"]=="sent":
                    with self.lock:
                        if self.serial==serial:
                            self.last[tid]=time.monotonic()
                            self.used+=1
                    self._report(serial,mid,_local_text('wake.tick_4'))
            except channel.Occupied:
                self._report(serial,mid,_local_text('wake.tick_5'))
            except (ValueError, OSError, sqlite3.Error):
                db.rollback()
                uncertain = db.execute("SELECT 1 FROM desk_messages WHERE id=? AND reminder='unknown'",(mid,)).fetchone()
                if uncertain:
                    with self.lock:
                        if serial==self.serial:
                            self.used+=1
                    self._report(serial,mid,_local_text('wake.tick_6'))
                else:
                    self._report(serial,mid,_local_text('wake.tick_7'))
            return  # Fair to interactive traffic, one attempt per tick.


class Scheduler:
    """The project service, not the visible tab, owns the lifetime of this loop."""
    def __init__(self, server, remind):
        self.server = server
        self.remind = remind
        self.stop_event = threading.Event()
        self.thread = threading.Thread(target=self.run, daemon=True, name="Project Desk")
        self.error = ""
        self.last_check = None
        self.first_attempt = None
        self.gap = None
        self.last_start = None
        self.busy = False

    def health(self):
        """Observe the local loop, independently of any wake or execution grant."""
        baseline = self.last_check if self.last_check is not None else self.first_attempt
        if self.stop_event.is_set() or not self.thread.is_alive():
            state = "stopped"
        elif self.error:
            state = "error"
        elif baseline is not None and not 0 <= time.time() - baseline < 45:
            state = "delayed"
        elif self.busy:
            state = "busy"
        elif self.last_check is None:
            state = "starting"
        else:
            state = "checking"
        return dict(state=state, gap=self.gap)

    def _step(self, gate):
        # Wall time includes sleep on machines where monotonic time does
        # not. A gap is evidence of a delay, never a reason to replay work.
        now = time.time()
        if self.first_attempt is None:
            self.first_attempt = now
        if self.last_start is not None and now - self.last_start >= 45:
            self.gap = dict(at=int(now), seconds=int(now - self.last_start))
        self.last_start = now
        self.busy = False
        try:
            self._cycle(gate)
        except Exception:
            self.error = _local_text('wake.run')
        else:
            if not self.error and not self.busy:
                self.last_check = time.time()

    def start(self):
        import batch
        import operations
        if ledger.DB.is_file():
            with closing(ledger.connect()) as db, db:
                import gitdesk
                if ledger.meta(db,gitdesk.KEY):
                    db.execute("BEGIN IMMEDIATE")
                    gitdesk.suspend(db,_local_text('wake.start'))
                    db.commit()
                batch.suspend(db,self.server.owner)
                db.commit()
                operations.initialize(db,self.server)
                if getattr(self.server,"lead_wake",None):
                    import review_batches
                    if ledger.meta(db,review_batches.EVIDENCE):
                        review_batches.invalidate(db)
                    self.server.lead_wake.restore(db,self.server)
        self.thread.start()

    def close(self):
        self.server.wake.stop()
        lead=getattr(self.server,"lead_wake",None)
        if lead:
            lead.stop()
        self.stop_event.set()
        self.thread.join(timeout=15)

    def _needed(self,db):
        """Idle services must not launch an app-server on every timer tick."""
        import batch
        import gitdesk
        import operations
        import timetable
        if membership.pending(db):
            return True
        if not ledger.dispatch_allowed(db):
            return False
        if thread_pair.pending(db):
            return True
        with self.server.wake.lock:
            if self.server.wake._on():
                return True
        owner=self.server.owner
        return bool(timetable.due(db,owner)
            or db.execute("""SELECT 1 FROM desk_activity WHERE owner=?
                           AND retry IN ('requested','waiting') LIMIT 1""",(operations.identity(owner),)).fetchone()
            or (batch._exists(db) and db.execute("""SELECT 1 FROM desk_batches WHERE owner=?
                           AND mode IN ('first','all') LIMIT 1""",(owner,)).fetchone())
            or any(i["watch"] and i["next"]<=time.time() for i in gitdesk.read(db)["items"]))

    def _current(self,gate):
        return (not self.stop_event.is_set() and not gate.retired
                and self.server.lifecycle is gate and self.server.scheduler is self)

    def _cycle(self,gate):
        # Keep the two subscriptions independent. In particular, orphaned
        # reviews don't require an enabled worker, plan or scheduled job.
        import operations
        for attempt in range(2):
            try:
                self._worker_cycle(gate)
                break
            except operations.LiveStartUnavailable:
                # Connection and admission lock have both been released. Observe
                # the board and its owner again before any dispatch. Never replay
                # a failed statement, commit, queue action or model request.
                if attempt:
                    self.error = _local_text('wake.cycle')
                    return
                if self.stop_event.wait(.06) or not self._current(gate):
                    return
        lead=getattr(self.server,"lead_wake",None)
        if lead and not self.error and self._current(gate):
            lead.tick(self.server,self)

    def _worker_cycle(self,gate):
        import batch
        import gitwatch
        import operations
        server=self.server
        if not gate.lock.acquire(blocking=False):
            self.busy = True
            return
        try:
            if not self._current(gate) or not ledger.DB.is_file():
                return
            directory,board,owner=server.directory,gate.board,server.owner
            with closing(ledger.connect()) as db:
                gate.check_board(db)
                if ledger.meta(db,"coordinator")!=owner:
                    lead=getattr(server,"lead_wake",None)
                    if lead:
                        lead.stop()
                    self.stop_event.set()
                    return
                if getattr(server,"lead_wake",None):
                    server.lead_wake.restore(db,server)
                gitwatch.reap(db,server)
                state=ledger.project_state(db)
                if state=="archived":
                    self.error=""
                    return
                if operations.live_pending(db,owner):
                    operations.tick_live(db,server)
                plan=operations.queue_plan(db,owner)
                checks=membership.goal_checks(db) if plan else {}
                if not plan and (state=="paused" or not self._needed(db)):
                    self.error=""
                    return
                mail_requests=membership.mail_checks(db,server) if state=="active" else []
                revision=ledger.meta(db,"project-revision")
        finally:
            gate.lock.release()

        # Even a read-only timeout must not delay pause, interrupt, withdrawal
        # or restore. No live database handle is retained across this boundary.
        verified,results=operations.observe_queues(directory,owner,plan,self.stop_event,checks)
        mail=membership.mail_proof.observe(verified,owner,mail_requests,self.stop_event)
        for nonce,*_ in mail_requests:
            mail.setdefault(nonce,None)

        if not gate.lock.acquire(blocking=False):
            self.busy = True
            return
        try:
            if (not self._current(gate) or board!=gate.board or server.directory is not directory
                    or owner!=server.owner or not ledger.DB.is_file()):
                return
            with closing(ledger.connect()) as db:
                gate.check_board(db)
                if (ledger.meta(db,"coordinator")!=owner or ledger.meta(db,"project-revision")!=revision
                        or ledger.project_state(db)!=state):
                    return
                if not verified or owner not in verified:
                    self.error=operations.HOST_UNAVAILABLE
                    return
                operations.settle_queues(db,owner,results)
                self.error=""
                if state!="active" or self.stop_event.is_set():
                    return
                membership.answer(db,server,verified,checks,mail)
                operations.background(db,server,verified)
                if self.stop_event.is_set() or not ledger.dispatch_allowed(db):
                    return
                gitwatch.tick(db,server)
                if not self.stop_event.is_set() and not operations.capacity(db,owner).full:
                    batch.tick(db,server)
                if not self.stop_event.is_set() and not operations.capacity(db,owner).full:
                    server.wake.tick(db,server,self.remind)
        finally:
            gate.lock.release()

    def run(self):
        gate=self.server.lifecycle
        while not self.stop_event.wait(3):
            if not self._current(gate):
                return
            self._step(gate)
