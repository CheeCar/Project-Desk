"""The lifecycle belongs to a single Desk board. Native Codex chats are independent."""
from desk_catalog import native as _local_text
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import secrets
import stat
import threading
import time

import diagnostics
import gitdesk
import ledger
import quiesce
import settings

# Queries can run while the local coordinator waits on another worker. All
# admissions (including the scheduler) cross the same gate as a state change.
READ = frozenset(("system-events","overview-view","keep-read","keep-history","keep-version","thread-exchanges","decision-page",
                  "environment-conditions","snapshot","conversation","watch","thread-auto-check","thread-suggestions","schedule-preview","git-readiness","preview","result-preview","settings-read","memory-history","intake-read",
                  "library-preview","library-list","library-storage","library-health","usage-report","context-usage","project-diagnose","candidates","git-pr-inspect"))
SPECIAL = ("project-preview","project-apply","project-diagnose")
ACTIONS = {
    "pause":   (("active",), "paused", _local_text('lifecycle.labels'), _local_text('lifecycle.labels_2')),
    "resume":  (("paused",), "active", _local_text('lifecycle.labels_3'), _local_text('lifecycle.labels_4')),
    "archive": (("active","paused"), "archived", _local_text('lifecycle.labels_5'), _local_text('lifecycle.labels_6')),
    "restore": (("archived",), "paused", _local_text('lifecycle.labels_7'), _local_text('lifecycle.labels_8')),
    "restart": (("active","paused","archived"), None, _local_text('lifecycle.labels_9'), _local_text('lifecycle.labels_10')),
    "delete":  (("archived",), "deleted", _local_text('lifecycle.labels_11'), _local_text('lifecycle.labels_12'))
}


def stop_lead_wake(server):
    manager = getattr(server,"lead_wake",None)
    if manager is not None:
        manager.stop()


def permitted(request):
    op=request["op"]
    return (op in READ or op in SPECIAL or op in ("interrupt","withdraw","alert-read")
            or (op=="decide-request" and request.get("action")=="deny")
            or (op in ("wake","lead-wake","pair-wake","report-wake","thread-lifecycle") and request.get("action")=="stop")
            or (op=="quota-control" and request.get("action")=="dismiss"))


def summary(db,owner):
    return dict(state=ledger.project_state(db),revision=int(ledger.meta(db,"project-revision") or 0),
                restarts=int(ledger.meta(db,"coordinator-restarts") or 0),
                lastRestart=ledger.meta(db,"coordinator-restarted"),counts=quiesce.counts(db,owner))


def _number(db,table):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",(table,)).fetchone():
        return 0
    return db.execute("SELECT count(*) FROM "+table).fetchone()[0]


def _board(db):
    path=ledger.DB
    folder=ledger.FOLDER.lstat()
    entry=path.lstat()
    if (not stat.S_ISDIR(folder.st_mode) or not stat.S_ISREG(entry.st_mode) or entry.st_nlink!=1
            or Path(db.execute("PRAGMA database_list").fetchone()[2])!=path.absolute()):
        raise ValueError(_local_text('lifecycle.board'))
    return (folder.st_dev,folder.st_ino,entry.st_dev,entry.st_ino)


def _remove(db,expected):
    # Only the exact, locked file in the preview. No path from the request or
    # from the file library is ever used, and this never walks a directory.
    if _board(db)!=expected or db.execute("PRAGMA journal_mode").fetchone()[0]!="delete":
        raise ValueError(_local_text('lifecycle.remove'))
    fd=os.open(ledger.FOLDER,os.O_RDONLY|os.O_DIRECTORY|os.O_NOFOLLOW)
    try:
        current=os.fstat(fd)
        item=os.stat(ledger.DB.name,dir_fd=fd,follow_symlinks=False)
        if ((current.st_dev,current.st_ino,item.st_dev,item.st_ino)!=expected
                or not stat.S_ISREG(item.st_mode) or item.st_nlink!=1):
            raise ValueError(_local_text('lifecycle.remove_2'))
        for suffix in ("-journal","-wal","-shm"):
            try:
                os.stat(ledger.DB.name+suffix,dir_fd=fd,follow_symlinks=False)
            except FileNotFoundError:
                continue
            raise ValueError(_local_text('lifecycle.remove_3'))
        os.unlink(ledger.DB.name,dir_fd=fd)
    finally:
        os.close(fd)


def _plan(db,server,action):
    if not isinstance(action,str) or action not in ACTIONS:
        raise ValueError(_local_text('lifecycle.plan_3'))
    before,after,title,_=ACTIONS[action]
    status=summary(db,server.owner)
    if status["state"] not in before:
        raise ValueError(_local_text('lifecycle.plan_4'))
    counts=status["counts"]
    name=settings._preferences(db)["name"]
    confirm=""
    blockers=[]
    running,queued=counts["running"],counts["queued"]
    members=sorted((row["id"],row["revision"]) for row in ledger.members(db))
    # Detached runs still belong to the hub. Losing the last link must not
    # drop a running turn or its approval from the archive and delete checks.
    hub=server.chats.hub
    with hub.lock:
        runs=list(hub.by_id.values())
    live=sorted((item["turn"] or "",item["pending"],item.get("approvalSerial",0))
                for item in (run.summary() for run in runs) if item["active"])
    pending=sum(item[1] for item in live)
    details=[_local_text('lifecycle.plan').format(name),_local_text('lifecycle.plan_2').format(len(members), max(running, len(live)), queued, pending),
             _local_text('lifecycle.plan_11').format(**counts)]
    listeners=gitdesk.watches(db)
    if listeners and action in ("pause","archive"):
        details.append(_local_text('lifecycle.plan_5').format(listeners))
    if action in ("pause","archive"):
        details.extend([_local_text('lifecycle.plan_12'),
                        _local_text('lifecycle.plan_13')])
    if action=="archive":
        details.append(_local_text('lifecycle.plan_6'))
    if action=="restore":
        details.append(_local_text('lifecycle.plan_7'))
    if action=="resume":
        details.append(_local_text('lifecycle.plan_8'))
    if action=="restart":
        details.extend([_local_text('lifecycle.plan_14'),
                        _local_text('lifecycle.plan_15')])
    if action in ("archive","delete") and (running or queued or live):
        blockers.append(_local_text('lifecycle.plan_9'))
    if action=="delete":
        details.append(_local_text('lifecycle.plan_10'))
        confirm=name
        if not isinstance(name,str) or not name.strip() or len(name)>120 or len(name.splitlines())!=1:
            blockers.append(_local_text('lifecycle.plan_16'))
        if counts["schedules"] or counts["batches"]:
            blockers.append(_local_text('lifecycle.plan_17'))
        nfiles=sum(_number(db,t) for t in ("attachments","desk_library","desk_materials"))
        details.extend([_local_text('lifecycle.plan_18').format(_number(db, 'tasks'), nfiles, _number(db, 'desk_schedules')),
                        _local_text('lifecycle.plan_19')])
    info=dict(action=action,title=title,details=details,blockers=blockers,confirm=confirm)
    # Never authorize from the text preview alone. Include the board's identity,
    # membership, executing turns, settings and all current task revisions.
    tasks=[tuple(r) for r in db.execute("SELECT id,revision FROM tasks ORDER BY id")]
    fp=[server.owner,_board(db),gitdesk.read(db)["revision"],status,info,members,live,tasks,settings._revision(db),
        settings.memory_revision(db),ledger.meta(db,"library-generation"),server.wake.serial,
        getattr(getattr(server,"lead_wake",None),"serial",0),ledger.meta(db,"worker-question-epoch"),
        ledger.meta(db,"report-wake-epoch")]
    if action=="delete":
        fp.append(ledger.DB.stat().st_mtime_ns)
    digest=hashlib.sha256(json.dumps(fp,sort_keys=True).encode()).digest()
    return info,digest


class Manager:
    def __init__(self):
        self.lock=threading.RLock()
        self.tickets={}
        self.resolutions={}
        self.uploads={}
        self.retired=False
        self.retire_reason=_local_text('lifecycle.init')
        self.board=None

    @contextmanager
    def admission(self,op):
        # Auto-apply takes the resolve-thread gate after its native preflight.
        write=op not in READ and op!="thread-auto-apply"
        if write and not self.lock.acquire(timeout=15):
            raise ValueError(_local_text('lifecycle.admission'))
        try:
            if self.retired:
                raise ValueError(self.retire_reason)
            yield
        finally:
            if write:
                self.lock.release()

    def check_board(self,db):
        if self.board is not None and self.board!=_board(db):
            raise ValueError(_local_text('lifecycle.check_board'))

    def _admin(self,db,server,editor):
        if not editor:
            raise ValueError(_local_text('lifecycle.admin'))
        ledger.check_root(db)
        ledger.require_lead(db)
        if ledger.actor()!=server.owner:
            raise ValueError(_local_text('lifecycle.admin_2'))
        self.check_board(db)

    def process(self,db,server,req,editor):
        self._admin(db,server,editor)
        if req["op"]=="project-diagnose":
            return diagnostics.inspect_project(db,server)
        action=req.get("action")
        apply=req["op"]=="project-apply"
        if not isinstance(action,str) or action not in ACTIONS:
            raise ValueError(_local_text('lifecycle.process'))
        if apply:
            token=req.get("ticket")
            ticket=self.tickets.pop(token,None) if isinstance(token,str) else None
            if not ticket or ticket[0]!=action or time.monotonic()>=ticket[1]:
                raise ValueError(_local_text('lifecycle.process_3'))
            # Stopping local work and repairing the scheduler must remain
            # possible during a native directory outage.
            if action not in ("pause","restart") and server.owner not in (server.directory.read(force=True) or {}):
                raise ValueError(_local_text('lifecycle.process_4'))
        db.execute("BEGIN EXCLUSIVE" if apply and action=="delete" else "BEGIN IMMEDIATE" if apply else "BEGIN")
        self._admin(db,server,editor)
        info,digest=_plan(db,server,action)
        if not apply:
            rev=req.get("revision")
            if type(rev)!=int or rev!=int(ledger.meta(db,"project-revision") or 0):
                raise ValueError(_local_text('lifecycle.process_5'))
            now=time.monotonic()
            self.tickets={k:t for k,t in list(self.tickets.items())[-15:] if t[1]>now}
            key=secrets.token_urlsafe(24)
            self.tickets[key]=(action,now+120,digest,_board(db))
            return dict(info,ticket=key)
        if info["blockers"] or digest!=ticket[2] or ticket[3]!=_board(db):
            raise ValueError(_local_text('lifecycle.process_2'))
        _,after,_,message=ACTIONS[action]
        state=after or ledger.project_state(db)
        if action=="delete":
            if not info["confirm"] or req.get("confirm")!=info["confirm"]:
                raise ValueError(_local_text('lifecycle.process_6'))
            _remove(db,ticket[3])
            self.retired=True
            stop_lead_wake(server)
            server.scheduler.stop_event.set()
            db.rollback()
        else:
            if action in ("pause","archive"):
                quiesce.freeze(db,server.owner)
                server.wake.stop()
            if action=="resume":
                import system_events
                system_events.start_window(db)
            ledger.put(db,"project-state",state)
            ledger.put(db,"project-revision",str(int(ledger.meta(db,"project-revision") or 0)+1))
            if action=="restart":
                self._restart(db,server)
            else:
                db.commit()
            if getattr(server,"lead_wake",None) is not None:
                server.lead_wake.transition(db,server)
            with server.chats.lock:
                server.chats.offers.clear()
        self.tickets.clear()
        return dict(state=state,notice=message,deleted=action=="delete")

    def _restart(self,db,server):
        import wake
        import thread_actions
        # Replace only the coordinator loop, not its transport, socket, or
        # live conversation hub. A warm restart must not run crash recovery.
        old=server.scheduler
        replacement=wake.Scheduler(server,old.remind)
        replacement.thread.start()
        try:
            if not replacement.thread.is_alive():
                raise ValueError(_local_text('lifecycle.restart'))
            server.directory.invalidate()
            ledger.put(db,"coordinator-restarts",str(int(ledger.meta(db,"coordinator-restarts") or 0)+1))
            ledger.put(db,"coordinator-restarted",db.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0])
            db.commit()
        except Exception:
            replacement.stop_event.set()
            raise
        old.stop_event.set()
        if old.thread.is_alive():
            old.thread.join(timeout=2)
        server.scheduler=replacement
        server.changes=thread_actions.Changes()

