"""Project-scoped execution slots, event feed, scheduled delivery and quota recovery."""
from desk_catalog import native as _local_text
import hashlib
import json
import os
import sqlite3
import threading
import time

import failures
import ledger
import relay
import workflow

EXTRA = ('errors', 'schedule', 'quota', 'tasks')
ACTIVE = "('running','queued')"
FEEDS = (("desk_messages","mail"),("desk_proposals","proposal"),("tasks","task"))


def identity(tid):
    return hashlib.sha256(tid.encode()).hexdigest()


def policy(db):
    value=json.loads(ledger.meta(db, "execution-policy") or '{"cap":3,"auto":false,"revision":0}')
    if ledger.meta(db,"execution-owner") != ledger.meta(db,"coordinator"):
        value["auto"]=False
    return value


def present(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_activity'").fetchone()


def check(db, owner):
    ledger.check_root(db)
    if not db.in_transaction or ledger.meta(db, "coordinator") != owner:
        raise ValueError(_local_text('operations.check'))


def prepare(db):
    db.execute("""CREATE TABLE IF NOT EXISTS desk_activity(
        id INTEGER PRIMARY KEY, owner TEXT NOT NULL, worker TEXT NOT NULL, turn TEXT,
        source TEXT, job INTEGER, reservation INTEGER, state TEXT, scope TEXT,
        retry TEXT DEFAULT '', reason TEXT DEFAULT '', automatic INTEGER,
        queuedStamp TEXT, created INTEGER, utc TEXT DEFAULT CURRENT_TIMESTAMP, queueProof TEXT,
        readOnlyTurn INTEGER)""")
    columns={column[1] for column in db.execute("PRAGMA table_info(desk_activity)")}
    if "queueProof" not in columns:
        db.execute("ALTER TABLE desk_activity ADD COLUMN queueProof TEXT")
    if "readOnlyTurn" not in columns:
        db.execute("ALTER TABLE desk_activity ADD COLUMN readOnlyTurn INTEGER")
    # Nullable on pre-upgrade receipts. An old scope digest cannot tell us
    # which tasks were linked when that turn was dispatched.
    for name,kind in (("meterTask","INTEGER"),("meterLink","INTEGER"),("meterBasis","TEXT"),("localSite","TEXT")):
        if name not in columns:
            db.execute(f"ALTER TABLE desk_activity ADD COLUMN {name} {kind}")
    db.execute("""CREATE TABLE IF NOT EXISTS desk_alerts(
        id INTEGER PRIMARY KEY AUTOINCREMENT, category TEXT, detail TEXT, worker TEXT,
        ref TEXT UNIQUE, job INTEGER, seen INTEGER DEFAULT 0, utc TEXT DEFAULT CURRENT_TIMESTAMP)""")
    db.execute("CREATE INDEX IF NOT EXISTS desk_active ON desk_activity(owner,state)")
    db.execute("CREATE INDEX IF NOT EXISTS desk_activity_worker ON desk_activity(owner,worker,id)")
    db.execute("CREATE INDEX IF NOT EXISTS desk_activity_run ON desk_activity(reservation) WHERE reservation IS NOT NULL")
    # Idle scheduler probes must not walk completed turns for this owner.
    db.execute("""CREATE INDEX IF NOT EXISTS desk_activity_retries ON desk_activity(owner,retry)
                  WHERE retry IN ('requested','waiting')""")
    # Existing projects start with a clean inbox, not a replay of all their events.
    if ledger.meta(db, "feed-started") is None:
        for table, name in FEEDS:
            ledger.put(db, "feed-"+name, str(maximum(db,table)))
        ledger.put(db,"feed-started","1")
        ledger.put(db,"feed-reviews",json.dumps(reviews(db)))


def maximum(db,table):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone():
        return 0
    return db.execute("SELECT coalesce(max(id),0) FROM "+table).fetchone()[0]


def configure(db, values):
    ledger.require_lead(db)
    check(db, ledger.actor())
    old = policy(db)
    if (not isinstance(values,dict) or type(values.get("cap")) is not int or not 1<=values["cap"]<=6
            or type(values.get("auto")) is not bool or type(values.get("revision")) is not int
            or values["revision"]!=old["revision"]):
        raise ValueError(_local_text('operations.configure'))
    if not values["auto"] and present(db):
        db.execute("""UPDATE desk_activity SET automatic=0,
            retry=CASE WHEN retry='waiting' THEN 'manual' ELSE retry END WHERE owner=?""",
            (identity(ledger.actor()),))
    ledger.put(db,"execution-owner",ledger.actor())
    ledger.put(db, "execution-policy", json.dumps(dict(cap=values["cap"],auto=values["auto"],
                                                        revision=old["revision"]+1)))


def alert(db,category,detail,ref,worker="",job=None):
    prefs=json.loads(ledger.meta(db,"settings-notifications") or "{}")
    if not prefs.get(category,True):
        return
    db.execute("""INSERT OR IGNORE INTO desk_alerts(category,detail,worker,ref,job)
               VALUES(?,?,?,?,?)""",(category,detail[:220],worker,ref,job))
    db.execute("DELETE FROM desk_alerts WHERE id IN (SELECT id FROM desk_alerts ORDER BY id DESC LIMIT -1 OFFSET 200)")


def reviews(db):
    return {str(t["id"]):[t["revision"],t["state"]] for t in db.execute(
        "SELECT id,revision,state FROM tasks WHERE archived=0 AND state IN ('review','waiting')")}


def collect(db,owner):
    for table,key in FEEDS:
        last=int(ledger.meta(db,"feed-"+key) or 0)
        end=maximum(db,table)
        if end<=last:
            continue
        # Advance through the oldest unprocessed page, including filtered
        # events. A burst larger than one page must not move past unseen IDs.
        page=db.execute("SELECT * FROM "+table+" WHERE id>? ORDER BY id LIMIT 100",(last,)).fetchall()
        for row in page:
            ref=key+"/"+str(row["id"])
            if key=="mail" and row["recipient"]==owner and row["state"]=="pending":
                alert(db,"messages",_local_text('operations.collect_4').format(row["task"]),ref,identity(row["sender"]))
            if key=="proposal" and row["status"]=="pending":
                alert(db,"messages",_local_text('operations.collect'),ref,row["member"])
            if key=="task":
                alert(db,"tasks",_local_text('operations.collect_2')+str(row["id"]),ref)
        ledger.put(db,"feed-"+key,str(page[-1]["id"]))
    previous=json.loads(ledger.meta(db,"feed-reviews") or "{}")
    current=reviews(db)
    if previous!=current:
        for task,(revision,state) in current.items():
            if previous.get(task)!=[revision,state]:
                alert(db,"tasks",_local_text('operations.collect_3').format(task)+ledger.STATES[state],f"review/{task}/{revision}")
        ledger.put(db,"feed-reviews",json.dumps(current))


def links(db):
    return {identity(tid):tid for tid in ledger.member_ids(db)}


def handover_pending(db,tid=None,*,task=None):
    """Skip a background candidate without consuming its retry or watch permit."""
    if task is not None:
        tid=ledger.get_task(db,task,include_archived=True)["thread"]
    try:
        ledger.check_handover(db,tid,task)
    except ValueError:
        return True
    return False


def scope(db,tid):
    tasks=ledger.rows(db,ledger.TASKS+" WHERE t.archived=0 AND w.id=? AND t.state!='done' ORDER BY t.id",(tid,))
    worker=ledger.worker(db,tid,{tid})
    plans=workflow.summary(db)
    # A change in assignment, state, dependencies, instructions or declared write paths invalidates a retry.
    ids=[t["id"] for t in tasks]
    footprint=[(t["id"],t["revision"],plans[str(t["id"])]) for t in tasks]
    import settings
    return ids,identity(json.dumps([worker["revision"],footprint,settings._current(db)["version"],
                                    settings.memory_revision(db)],sort_keys=True))


def active(db,owner):
    if not present(db):
        return []
    return ledger.rows(db,"SELECT * FROM desk_activity WHERE owner=? AND state IN "+ACTIVE,(identity(owner),))


# The project service is single-instance (launcher.instance). Its temporary
# side chat spans multiple SQLite connections and warm scheduler restarts.
# No selection, provider, answer, source thread or client key enters the index.
_sides = {}
_side_lock = threading.Lock()


def _board_key(db,owner):
    path=db.execute("PRAGMA database_list").fetchone()[2]
    if not path:
        return owner,id(db)
    entry=os.stat(path,follow_symlinks=False)
    return owner,entry.st_dev,entry.st_ino


def side_slot(db,owner):
    key=_board_key(db,owner)
    with _side_lock:
        return _sides.get(key)


class SideSlot:
    """Admit under the lifecycle gate. Only the original execution may release."""
    def __init__(self,db,owner):
        self.board=_board_key(db,owner)
        self.stop=threading.Event()
        self.utc=db.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0]
        if capacity(db,owner).full:
            raise SlotBusy(_local_text('operations.init'))
        with _side_lock:
            if self.board in _sides:
                raise SlotBusy(_local_text('operations.init_2'))
            _sides[self.board]=self

    def release(self):
        with _side_lock:
            if _sides.get(self.board) is self:
                del _sides[self.board]


class Capacity:
    """One snapshot of project slots, including queued, PR and ephemeral work."""
    def __init__(self, db, owner):
        import gitdesk
        self.runs = active(db, owner)
        self.fixes = [i for i in gitdesk.read(db)["items"] if i["busy"]]
        self.side = side_slot(db,owner)
        self.used = len(self.runs) + len(self.fixes) + int(self.side is not None)
        self.limit = policy(db)["cap"]
        self.available = max(0,self.limit-self.used)
        self.full = not self.available
        self.awaiting_review = set()
        if present(db) and workflow._has_table(db, "desk_schedule_paths"):
            self.awaiting_review = {r[0] for r in db.execute("""
                SELECT DISTINCT a.worker FROM desk_schedule_paths p
                JOIN desk_schedule_runs r ON p.run=r.id
                JOIN desk_activity a ON a.reservation=r.id
                WHERE r.status='uncertain' AND a.owner=? AND a.retry IN ('','uncertain')""",
                (identity(owner),))}

    def occupied(self, tid):
        worker = identity(tid)
        return worker in self.awaiting_review or any(i["worker"] == worker for i in self.runs + self.fixes)


def capacity(db, owner):
    return Capacity(db, owner)


class SlotBusy(ValueError):
    """Capacity was denied before any external submission."""


def ensure(db,owner,tid=None):
    check(db,owner)
    ledger.require_dispatch(db)
    prepare(db)
    slots=capacity(db,owner)
    if slots.fixes and (slots.full or (tid and any(i["worker"]==identity(tid) for i in slots.fixes))):
        raise SlotBusy(_local_text('operations.ensure'))
    if tid and identity(tid) in slots.awaiting_review:
        raise SlotBusy(_local_text('operations.ensure_2'))
    if tid and slots.occupied(tid):
        raise SlotBusy(_local_text('operations.ensure_3'))
    if slots.full:
        raise SlotBusy(_local_text('operations.ensure_4'))


def uncertain_schedule(db, owner, run):
    """A lost turn/start may have rolled back the entire local activity insert.

    Keep the existing failure-review path available even without a turn ID.
    A real activity, if present, is settled by end() or service recovery.
    """
    if not run["thread"] or not workflow._has_table(db, "desk_schedule_paths"):
        return
    if not db.execute("SELECT 1 FROM desk_schedule_paths WHERE run=?", (run["id"],)).fetchone():
        return
    check(db, owner)
    prepare(db)
    db.execute("""INSERT INTO desk_activity(owner,worker,source,job,reservation,state,scope,
                  automatic,retry,created) SELECT ?,?,'schedule',?,?,'lost','',0,'uncertain',?
                  WHERE NOT EXISTS (SELECT 1 FROM desk_activity WHERE reservation=?)""",
               (identity(owner),identity(run["thread"]),run["job"],run["id"],int(time.time()),run["id"]))


def close_hold(db,owner,row,note):
    import timetable
    held=row["reservation"]
    if held and timetable.run(db,owner,held)["status"]=="sent":
        timetable.finish(db,owner,held,"failed",note,row["turn"])


MAIL_QUEUE="worker-mail:"


class DeliveryAttempt:
    """Track the first call that can submit a message, independently of its receipt."""
    def __init__(self, validate):
        self.validate = validate
        self.check_permit = None
        self.submitted = False

    def __call__(self, *args):
        return self.validate(*args)

    def before_input(self):
        # An in-memory wake can expire while the transaction prepares context.
        if self.check_permit:
            self.check_permit()
        self.submitted = True


def queue_proof(submission,client,text,*,worker_mail=False):
    """Bind the exact input, including any legacy suffix, to the random client ID."""
    if not all(isinstance(value,str) and value for value in (submission,client,text)):
        return None
    # Only an interactive, coordinator-authorized queue can attest a worker
    # mail call. Older and basic sessions can still settle their receipts.
    return (MAIL_QUEUE if worker_mail else "")+identity(submission)+":"+identity(json.dumps([client,text],ensure_ascii=False))


def record(db,owner,tid,turn,source="chat",job=None,reservation=None,queued=False,baseline=None,proof=None,
           *,allow_auto=True,read_only=False,task=None,project=...):
    check(db,owner)
    ids,digest=scope(db,tid)
    worker=identity(tid)
    basis=None
    link=None
    if task is not None and task in ids:
        basis="launch"
    elif source in ("chat","batch","wake","recovery") and reservation is None:
        task=ids[0] if len(ids)==1 else None
        basis="single" if task else "multiple" if ids else None
    else:
        task=None
    if task is not None:
        link=db.execute("SELECT rowid FROM task_links WHERE worker=? AND task=? AND ended IS NULL",
                        (tid,task)).fetchone()[0]
    for held in db.execute("""SELECT * FROM desk_activity WHERE owner=? AND worker=?
            AND retry IN ('waiting','manual','requested')""",(identity(owner),worker)).fetchall():
        close_hold(db,owner,held,_local_text('operations.record'))
        db.execute("UPDATE desk_activity SET retry='superseded' WHERE id=?",(held["id"],))
    auto=bool(allow_auto and ids and not queued and source not in ("recovery","wake") and policy(db)["auto"])
    local = None
    if project is not ...:
        import device_checks
        try:
            local = device_checks.site(db, owner, project)
        except (ValueError, OSError):
            # Missing location evidence must not lose the native receipt.
            pass
    db.execute("""INSERT INTO desk_activity(owner,worker,turn,source,job,reservation,state,scope,
                automatic,queuedStamp,created,queueProof,readOnlyTurn,meterTask,meterLink,meterBasis,localSite)
                VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
               (identity(owner),worker,turn,source,job,reservation,"queued" if queued else "running",
                digest,int(auto),baseline,int(time.time()),proof,int(read_only),task,link,basis,local))


def withdrawn(db,owner,tid):
    if present(db):
        check(db,owner)
        db.execute("UPDATE desk_activity SET state='withdrawn' WHERE owner=? AND worker=? AND state='queued'",
                   (identity(owner), identity(tid)))


def _visible_job(db,job,verified):
    """The board may retain receipts after the original worker left the project."""
    if job["thread"] not in verified or ledger.was_deleted(db,job["thread"]):
        job["thread"]=None
    for entry in job["history"]:
        tid=entry.get("thread")
        if tid not in verified or ledger.was_deleted(db,tid):
            entry.update(task=None,thread=None,turn=None)
    return job


def summary(db,server,workers,editor):
    import timetable
    owner=server.owner
    verified={identity(w["id"]):w["id"] for w in workers}
    report=policy(db)
    slots=capacity(db,owner)
    jobs=timetable.summary(db,owner)
    for job in jobs:
        _visible_job(db,job,verified.values())
        if not editor:
            job["prompt"]=""
    report.update(jobs=jobs,used=slots.used,available=slots.available,running=[dict(thread=verified.get(r["worker"]),
        state=r["state"],source=r["source"],job=r["job"],utc=r["utc"]) for r in slots.runs],
        alerts=[],retries=[],ready=os.getenv("CODEX_THREAD_ID")==owner)
    for view,row in zip(report["running"],slots.runs):
        if row["source"]=="lead-wake" and row["state"]=="queued" and not row.get("queueProof"):
            view["unverified"]=True
    for item in slots.fixes:
        report["running"].append(dict(thread=verified.get(item["worker"]),state="running",source="pull",job=None,utc=item.get("started","")))
    if slots.side:
        report["running"].append(dict(thread=None,state="stopping" if slots.side.stop.is_set() else "running",
                                      source="sidechat",job=None,utc=slots.side.utc))
    if not present(db):
        return report
    for r in db.execute("SELECT * FROM desk_alerts ORDER BY id DESC LIMIT 200"):
        report["alerts"].append(dict(id=r["id"],category=r["category"],detail=r["detail"],seen=bool(r["seen"]),
            utc=r["utc"],thread=verified.get(r["worker"]),job=r["job"],kind=r["ref"].split('/')[0]))
    for r in db.execute("""SELECT * FROM desk_activity WHERE owner=? AND retry IN ('waiting','manual','requested')
                         ORDER BY id DESC""",(identity(owner),)):
        report["retries"].append(dict(id=r["id"],thread=verified.get(r["worker"]),status=r["retry"],
                                      note=r["reason"],utc=r["utc"]))
    return report


def _offer_review(db,owner,row):
    """Only the unchanged, dedicated assignment can be offered for human review."""
    import timetable
    receipt=timetable.run(db,owner,row["reservation"])
    tid=receipt["thread"]
    if (receipt.get("mode")!="new" or receipt["status"]!="sent" or not tid
            or receipt["job"]!=row["job"] or identity(tid)!=row["worker"]
            or ledger.project_state(db)!="active" or handover_pending(db,tid,task=receipt["task"])):
        return
    task=ledger.get_task(db,receipt["task"],include_archived=True)
    if (task["state"]!="working" or task["archived"] or task["thread"]!=tid
            or scope(db,tid)!=([task["id"]],row["scope"])):
        return
    ledger.update(db,task["id"],"review",_local_text('operations.offer_review'))


def end(db,owner,row,state,quota=False,failure=None):
    import timetable
    check(db,owner)
    n=row["id"]
    retry=""
    reason=failures.reason(failure) if state=="failed" and not quota else ""
    if state=="failed" and quota:
        auto=(row["automatic"] and policy(db)["auto"] and ledger.project_state(db)=="active"
              and ledger.dispatch_allowed(db))
        retry="waiting" if auto else "manual"
        reason=_local_text('operations.end_4') if retry=="waiting" else _local_text('operations.end_5')
    changed=db.execute("""UPDATE desk_activity SET state=?,retry=?,reason=?,created=?,utc=CURRENT_TIMESTAMP
                       WHERE id=? AND state IN """+ACTIVE,(state,retry,reason,int(time.time()),n)).rowcount
    if not changed:
        return
    label={"completed":_local_text('operations.end_6'),"interrupted":_local_text('operations.end_7'),"failed":_local_text('operations.end_8'),
           "lost":_local_text('operations.end_9')}.get(state,_local_text('operations.end'))
    if row["reservation"] and not retry:
        if state=="completed":
            _offer_review(db,owner,row)
        timetable.finish(db,owner,row["reservation"],"uncertain" if state=="lost" else state,
                         label,row["turn"])
    elif row["reservation"]:
        db.execute("UPDATE desk_schedules SET notes=? WHERE id=? AND owner=?",(reason,row["job"],owner))
    kind="quota" if retry else "errors" if state in ("failed","lost") else "finished"
    name={"schedule":_local_text('operations.end_10'),"recovery":_local_text('operations.end_11'),"batch":_local_text('operations.end_12'),"wake":_local_text('operations.end_13'),
          "lead-wake":_local_text('operations.end_14')}.get(row["source"],_local_text('operations.end_2'))
    detail=QUEUE_UNKNOWN if state=="lost" and row["state"]=="queued" else name+" · "+(reason if retry else label)
    if row["source"]=="lead-wake" and state=="lost":
        detail=_local_text('operations.end_3')
    if row["source"]=="lead-wake":
        import lead_reports
        lead_reports.ended(db,n,state,row["turn"])
    alert(db,kind,detail,"end/"+str(n),row["worker"],row["job"])


def _activity_target(row,owner,names):
    # Never register the Coordinator as a worker or include it in links().
    if row["source"]=="lead-wake":
        return owner if row["worker"]==identity(owner) else None
    return names.get(row["worker"])


def live_pending(db,owner):
    """A quiet board, including a native queue awaiting observation, needs no writer."""
    ledger.check_root(db)
    if not present(db) or db.execute(
            "SELECT 1 FROM desk_activity WHERE owner=? AND state='running' LIMIT 1",
            (identity(owner),)).fetchone():
        return True
    return (any(maximum(db,table)>int(ledger.meta(db,"feed-"+key) or 0) for table,key in FEEDS)
            or reviews(db)!=json.loads(ledger.meta(db,"feed-reviews") or "{}"))


class LiveStartUnavailable(sqlite3.OperationalError):
    """No transaction opened and no bookkeeping or external work attempted."""


def _begin_live(db):
    try:
        db.execute("BEGIN IMMEDIATE")
    except sqlite3.OperationalError as exc:
        # Python 3.9 has no sqlite_errorcode. Limit its fallback to known messages.
        code=getattr(exc,"sqlite_errorcode",None)
        # Mask out the extended result code (SQLITE_BUSY, SQLITE_LOCKED, SQLITE_IOERR).
        transient=((code & 0xff) in (5,6,10) if isinstance(code,int) else
                   str(exc) in ("disk I/O error","database is locked","database table is locked"))
        if not db.in_transaction and transient:
            raise LiveStartUnavailable(_local_text('operations.begin_live')) from exc
        raise


def tick_live(db,server):
    owner=server.owner
    with db:
        _begin_live(db)
        check(db,owner)
        if not present(db):
            prepare(db)
        collect(db,owner)
        names=links(db)
        for row in active(db,owner):
            if row["state"]=="queued":
                continue
            tid=_activity_target(row,owner,names)
            run=server.chats.hub.lookup(tid) if tid else None
            if not run or run.turn!=row["turn"]:
                end(db,owner,row,"lost")
                continue
            status=run.summary()
            if getattr(run,"context_reset",None):
                import settings
                settings.invalidate(db,tid,run.context_reset)
            if status["pending"] and not db.execute("SELECT 1 FROM desk_alerts WHERE ref=?",(
                    "approval/{}/{}".format(row["id"],status.get("approvalSerial",0)),)).fetchone():
                alert(db,"requests",_local_text('operations.tick_live'),"approval/{}/{}".format(
                      row["id"],status.get("approvalSerial",0)),row["worker"])
            if not status["active"]:
                # A Coordinator review cannot be resumed as a worker job.
                quota=status.get("quota",False) and row["source"]!="lead-wake"
                end(db,owner,row,status["status"],quota,status.get("failure"))


QUEUE_TIMEOUT = 2.5
HOST_UNAVAILABLE = _local_text('operations.labels')
QUEUE_ERROR = _local_text('operations.labels_2')
QUEUE_UNKNOWN = _local_text('operations.labels_3')
_NATIVE_ERRORS = (OSError, ValueError, EOFError, AttributeError, TypeError, KeyError, IndexError, RuntimeError)


def queue_plan(db,owner):
    rows=[r for r in active(db,owner) if r["state"]=="queued"]
    names=links(db) if rows else {}
    return [(r,_activity_target(r,owner,names)) for r in rows]


def _matches(turn,proof,tid=None):
    # Only the original user message counts. A steer, item ID, identical text,
    # turn ID or position in history cannot establish submission identity.
    first=next((item for item in turn.get("items",[]) if item.get("type")=="userMessage"),None)
    expected_thread = tid or turn.get("threadId")
    if (not first or first.get("phase") == "steer" or not proof
            or turn.get("threadId",expected_thread)!=expected_thread
            or first.get("turnId",turn.get("id"))!=turn.get("id")
            or first.get("threadId",expected_thread)!=expected_thread):
        return False
    mid=first.get("clientId") or first.get("clientUserMessageId")
    content=first.get("content")
    if (not isinstance(mid,str) or not mid or first.get("clientUserMessageId",mid)!=mid
            or not isinstance(content,list) or len(content)!=1 or content[0].get("type")!="text"):
        return False
    text=content[0].get("text")
    qid=first.get("queuedSubmissionId")
    if not isinstance(text,str) or not text:
        return False
    expected,_,digest=proof.removeprefix(MAIL_QUEUE).partition(":")
    return ((qid is None or (isinstance(qid,str) and identity(qid)==expected))
            and identity(json.dumps([mid,text],ensure_ascii=False))==digest)


def _observe(send,current,owner,tid,row,verified,checks=None):
    import live
    # Each reader has its own connection. Check the current account on that
    # connection too, before reading messages or recording an outcome.
    if (owner not in current or tid not in current
            or current.account_project!=getattr(verified,"account_project",current.account_project)):
        raise ValueError
    read=send("thread/read",dict(threadId=tid,includeTurns=False),103)
    if read.get("threadId",tid)!=tid:
        raise ValueError
    info=read["thread"]
    live.check_identity(info,tid,current.account_project)
    queue=send("thread/queue/list",dict(threadId=tid,limit=1),104)
    if queue.get("threadId",tid)!=tid or queue["data"]!=[] or queue.get("nextCursor"):
        return None
    runtime=info["status"]["type"]
    requests=[nonce for nonce,(who,_) in (checks or {}).items() if who==tid]
    report=(tid==owner and row.get("source")=="lead-wake" and row.get("scope")=="report"
            and row.get("queueProof"))
    if runtime not in ("idle","notLoaded") and not ((requests or report) and runtime=="active"):
        return None
    # A different client can finish a later turn before the next poll.
    # Read a bounded window one turn at a time, never crossing the baseline.
    params=dict(threadId=tid,limit=1,sortDirection="desc",itemsView="summary")
    for offset in range(8):
        page=send("thread/turns/list",params,105+offset)
        if page.get("threadId",tid)!=tid or not page["data"] or len(page["data"])!=1:
            return None
        turn=page["data"][0]
        # Consumption advances the report, not the capacity slot. Only the
        # matching completed turn can release the slot and start readback.
        if (report and not offset and turn.get("completedAt") is None and turn.get("status")=="inProgress"
                and turn.get("threadId",tid)==tid and isinstance(turn.get("id"),str) and turn["id"]
                and turn["id"]!=row["queuedStamp"] and _matches(turn,report,tid)):
            return "started",turn["id"],None
        # A desktop-owned turn can appear as notLoaded/interrupted without
        # an end time. This is never proof of activity or successful execution.
        # Only the exact new head can attest a queued goal or settings read.
        if not offset and requests and turn.get("completedAt") is None:
            if (row.get("source") in ("thread","chat") and row.get("queuedStamp")
                    and turn.get("threadId",tid)==tid and isinstance(turn.get("id"),str)
                    and turn["id"] and turn["id"]!=row["queuedStamp"]
                    and (runtime,turn.get("status")) in (("active","inProgress"),
                         ("notLoaded","inProgress"),("notLoaded","interrupted"))
                    and _matches(turn,row.get("queueProof"),tid)):
                for nonce in requests:
                    checks[nonce]=(tid,row)
            return None
        if runtime=="active":
            return None
        if (turn.get("threadId",tid)!=tid or not isinstance(turn["id"],str) or not turn["id"] or turn["status"] not in live.FINAL
                or not turn.get("completedAt")):
            return None
        if turn["id"]==row["queuedStamp"]:
            if not offset and time.time()-row["created"]<120:
                return None
            break
        proof=row.get("queueProof")
        if row.get("source")=="direct":
            import pair_queue
            proof=pair_queue.parse(row)[3]
        if _matches(turn,proof,tid):
            return turn["status"],turn["id"],failures.classify(turn.get("error"))
        cursor=page.get("nextCursor")
        if not cursor or not row.get("queueProof"):
            break
        if cursor==params.get("cursor"):
            raise ValueError
        params=dict(params,cursor=cursor)
    # Idle, empty queue and a verified terminal history, but no proof that
    # any turn was ours. Offer human review without claiming another result.
    return "lost",None,None


def _directory_check(directory,owner,stop):
    import threads
    try:
        with threads.budget(QUEUE_TIMEOUT,cancel=stop):
            verified=directory.read(force=True)
    except _NATIVE_ERRORS:
        return None
    return verified if verified and owner in verified else None


def observe_queues(directory,owner,plan,stop=None,checks=None):
    """No project lock or SQLite transaction during native reads."""
    import threads
    started=time.monotonic()
    verified=_directory_check(directory,owner,stop)
    if not verified:
        return None,[]
    results=[]
    failed=False
    for row,tid in plan:
        if stop and stop.is_set():
            return None,[]
        if not tid or tid not in verified:
            continue
        try:
            with threads.budget(QUEUE_TIMEOUT,cancel=stop), threads.directory_connection(owner=owner) as (send,current):
                outcome=_observe(send,current,owner,tid,row,verified,checks)
        except _NATIVE_ERRORS:
            # Discard even a half-open or poisoned client before the next peer.
            failed=True
            outcome="unavailable"
        if outcome:
            results.append((row,tid,outcome))
    # The host can go offline after the first read. Distinguish that from
    # one bad worker before allowing other dispatchers to take reservations.
    if failed or time.monotonic()-started>QUEUE_TIMEOUT:
        current=_directory_check(directory,owner,stop)
        if not current or getattr(current,"account_project",...)!=getattr(verified,"account_project",...):
            return None,[]
        verified=current
        results=[result for result in results if result[1] in current]
    return verified,results


def settle_queues(db,owner,results):
    if not results:
        return
    with db:
        db.execute("BEGIN IMMEDIATE")
        check(db,owner)
        current={r["id"]:(r,tid) for r,tid in queue_plan(db,owner)}
        for row,tid,outcome in results:
            # A withdrawal, worker change or replacement invalidates the read.
            if current.get(row["id"])!=(row,tid):
                continue
            if outcome=="unavailable":
                alert(db,"errors",QUEUE_ERROR,"queue-check/"+str(row["id"]),row["worker"])
                continue
            state,turn,failure=outcome
            if state=="started":
                if tid==owner and row["source"]=="lead-wake" and row.get("scope")=="report" and turn:
                    import lead_reports
                    lead_reports.started(db,row["id"],turn)
                continue
            if turn:
                db.execute("UPDATE desk_activity SET turn=? WHERE id=?",(turn,row["id"]))
                row=dict(row,turn=turn)
            if row.get("source")=="direct":
                import pair_queue
                pair_queue.settle(db,row,tid,state,turn)
            elif tid and row.get("queueProof"):
                import settings
                settings.settle_context(db,tid,row["queueProof"],turn,state)
            end(db,owner,row,state,failure=failure)


def queued(db,server):
    plan=queue_plan(db,server.owner)
    if not plan:
        return True
    verified,results=observe_queues(server.directory,server.owner,plan)
    if not verified:
        return False
    settle_queues(db,server.owner,results)
    return True


def retry_control(db,owner,req):
    check(db,owner)
    ledger.require_lead(db)
    action=req.get("action")
    if action not in ("dismiss","resume") or type(req.get("id")) is not int:
        raise ValueError(_local_text('operations.retry_control_3'))
    if action=="resume":
        ledger.require_dispatch(db)
    target="requested" if action=="resume" else "cancelled"
    note=_local_text('operations.retry_control') if action=="resume" else _local_text('operations.retry_control_2')
    row=db.execute("SELECT * FROM desk_activity WHERE owner=? AND id=? AND retry IN ('manual','waiting','requested')",
                   (identity(owner),req["id"])).fetchone()
    if not row or (target=="requested" and row["retry"]=="requested"):
        raise ValueError(_local_text('operations.retry_control_4'))
    if action=="dismiss":
        close_hold(db,owner,row,_local_text('operations.retry_control_5'))
    else:
        ledger.check_handover(db,links(db).get(row["worker"]))
    db.execute("UPDATE desk_activity SET retry=?,reason=? WHERE id=?",(target,note,row["id"]))
    return {"ok":True}


def resume_check(db,owner,row,tid,verified):
    check(db,owner)
    ledger.require_lead(db)
    ledger.require_dispatch(db)
    relay.active(db,tid,verified)
    ledger.check_handover(db,tid)
    current=db.execute("SELECT retry FROM desk_activity WHERE id=? AND owner=?",(row["id"],identity(owner))).fetchone()
    ids,stamp=scope(db,tid)
    if not current or current[0]!="dispatch" or not ids or stamp!=row["scope"]:
        raise ValueError(_local_text('operations.resume_check'))
    if row["retry"]=="waiting" and not policy(db)["auto"]:
        raise ValueError(_local_text('operations.resume_check_2'))
    if row["reservation"]:
        import timetable
        timetable.validate(db,owner,row["reservation"],verified)
        receipt=timetable.run(db,owner,row["reservation"])
        if (receipt["status"]!="sent" or receipt["thread"]!=tid
                or receipt["job"]!=row["job"] or receipt["task"] not in ids):
            raise ValueError(_local_text('operations.resume_check_3'))
    for task in ids:
        workflow.check(db,task,"working")


def recovery(db,server,verified=None):
    """Retries are continuations, never a replay of the user's prompt or the failed tool call."""
    import meter
    owner=server.owner
    if ledger.project_state(db)!="active" or not ledger.dispatch_allowed(db):
        return False
    workers=None
    for candidate in db.execute("""SELECT * FROM desk_activity WHERE owner=? AND
        (retry='requested' OR (retry='waiting' AND automatic=1 AND created<=?))
        ORDER BY retry='requested' DESC,id""",(identity(owner),int(time.time())-30)):
        if workers is None:
            workers=links(db)
        tid=workers.get(candidate["worker"])
        if not handover_pending(db,tid):
            break
    else:
        return False
    n=candidate["id"]
    manual=candidate["retry"]=="requested"
    if not manual and time.monotonic()<getattr(server,"check_quota_after",0):
        return False
    server.check_quota_after=time.monotonic()+60
    try:
        quota=meter.limits()
    except (ValueError,OSError,KeyError,TimeoutError):
        quota=None
    if not quota or quota.get("ordinaryUsageAllowed") is not True:
        reason=_local_text('operations.recovery') if quota and quota.get("ordinaryUsageAllowed") is False else _local_text('operations.recovery_2')
        with db:
            db.execute("UPDATE desk_activity SET retry=?,reason=? WHERE owner=? AND id=? AND retry=?",
                       ("manual" if manual else "waiting",reason,identity(owner),n,candidate["retry"]))
        return False
    if server.scheduler.stop_event.is_set():
        return False
    with db:
        db.execute("BEGIN IMMEDIATE")
        check(db,owner)
        if handover_pending(db,tid):
            return False
        try:
            ensure(db,owner,tid)
        except SlotBusy:
            return False
        if not db.execute("UPDATE desk_activity SET retry='dispatch' WHERE id=? AND retry=?",
                          (n,candidate["retry"])).rowcount:
            return False
    def guard(verified):
        if server.scheduler.stop_event.is_set():
            raise ValueError(_local_text('operations.guard'))
        resume_check(db,owner,candidate,tid,verified)
    attempted=False
    def submitting():
        nonlocal attempted
        attempted=True
    guard.before_input=submitting
    try:
        with db:
            db.execute("BEGIN")
            guard(verified if verified is not None else server.directory.read(force=True))
            revision=ledger.worker(db,tid,{tid})["revision"]
        with db:
            status=server.chats.request(db,owner,tid,revision,limit=1)
            if (status["turn"]!=candidate["turn"] or status["status"]!="failed"
                    or not status["ticket"] or not status["paginated"]):
                raise ValueError(_local_text('operations.recovery_5'))
        with db:
            prompt=(_local_text('operations.recovery_3'))
            # A pre-upgrade batch or recovery without a recorded sandbox
            # cannot prove write authority. Recheck scheduled scopes separately.
            prior=dict(candidate).get("readOnlyTurn")
            read_only=bool(prior) if prior is not None else (
                not candidate["reservation"] and candidate["source"] in ("batch","recovery"))
            server.chats.request(db,owner,tid,revision,text=prompt,token=status["ticket"],realtime=True,
                automatic=True,before_send=guard,recovery_turn=candidate["turn"],source="recovery",
                job=candidate["job"],reservation=candidate["reservation"],read_only=read_only)
            db.execute("UPDATE desk_activity SET retry='sent' WHERE id=?",(n,))
            alert(db,"quota",_local_text('operations.recovery_4'),"retry/"+str(n),candidate["worker"])
    except (ValueError,KeyError,TypeError,EOFError,RuntimeError,OSError,sqlite3.Error):
        with db:
            db.execute("BEGIN IMMEDIATE")
            check(db,owner)
            if not db.execute("UPDATE desk_activity SET retry='uncertain' WHERE id=? AND retry='dispatch'",(n,)).rowcount:
                return True  # Project pause or plan cancellation already settled this retry.
            if attempted and candidate["reservation"]:
                import timetable
                timetable.finish(db,owner,candidate["reservation"],"uncertain",_local_text('operations.recovery_7'))
            else:
                close_hold(db,owner,candidate,_local_text('operations.recovery_8'))
            alert(db,"errors",_local_text('operations.recovery_6'),
                  "retry-blocked/"+str(n),candidate["worker"])
    return True


def schedule(db,server,verified=None):
    import timetable
    owner=server.owner
    if (ledger.project_state(db)!="active" or not ledger.dispatch_allowed(db)
            or server.scheduler.stop_event.is_set() or ledger.pending_coordinator(db)):
        return False
    job=timetable.due(db,owner)
    if not job:
        return False
    if verified is None:
        verified=server.directory.read(force=True)
    if not verified or owner not in verified:
        return False
    with db:
        db.execute("BEGIN IMMEDIATE")
        check(db,owner)
        ledger.require_lead(db)
        ledger.require_dispatch(db)
        slots=capacity(db,owner)
        if slots.full or server.scheduler.stop_event.is_set() or ledger.pending_coordinator(db):
            return False
        if job["thread"] and slots.occupied(job["thread"]):
            # Give another due job a chance without taking a reservation.
            db.execute("""UPDATE desk_schedules SET next=?,notes=?,revision=revision+1
                          WHERE id=? AND revision=? AND owner=?""",
                       (int(time.time())+15,_local_text('operations.schedule_4'),job["id"],job["revision"],owner))
            return False
        reserved=timetable.claim(db,owner,job,verified)
        if not reserved:
            if any(j["id"]==job["id"] and j["state"]=="blocked" for j in timetable.summary(db,owner)):
                alert(db,"errors",_local_text('operations.schedule_5'),"blocked/{}/{}".format(
                    job["id"],job["revision"]),job=job["id"])
            return False
    tid=job["thread"]
    fresh=job.get("mode")=="new"
    def guard(valid):
        check(db,owner)
        ledger.require_lead(db)
        ledger.require_dispatch(db)
        if server.scheduler.stop_event.is_set() or ledger.pending_coordinator(db):
            raise ValueError(_local_text('operations.guard_2'))
        timetable.validate(db,owner,reserved,valid)
        if not fresh:
            workflow.check(db,job["task"],"working")
    sending=False
    def submitting():
        nonlocal sending
        sending=True
    # Only turn/start on a resumed thread has an external delivery effect.
    # Capacity, directory, and queue checks can still fail before that point.
    guard.before_input=submitting
    def starting(valid):
        guard(valid)
        # A missing thread/start acknowledgement is already ambiguous, even
        # if the service never receives an ID to send the first message to.
        submitting()
    try:
        if fresh:
            with db:
                db.execute("BEGIN IMMEDIATE")
                guard(verified)
                ensure(db,owner)
                if not server.chats.managed:
                    raise ValueError(_local_text('operations.schedule_11'))
                label=_local_text('operations.schedule').format(job['id'], job['used'] + 1)
                title=" ".join(job["title"].split())[:90]+" · "+label
                task=ledger.add(db,title,label+_local_text('operations.schedule_12'))
                result=server.chats.launch(db,owner,ledger.get_task(db,task),job["prompt"],
                    source="schedule",job=job["id"],reservation=reserved,
                    before_start=starting,before_input=guard)
                tid=result["thread"]
                timetable.bind_run(db,owner,reserved,task)
                timetable.finish(db,owner,reserved,"sent",_local_text('operations.schedule_6'),result["turn"])
                alert(db,"schedule",_local_text('operations.schedule_8')+title,"job/"+str(reserved),identity(tid),job["id"])
            return True
        with db:
            db.execute("BEGIN")
            guard(verified)
            revision=ledger.worker(db,tid,verified)["revision"]
        with db:
            status=server.chats.request(db,owner,tid,revision,limit=1)
            if not status["ticket"] or not status["paginated"] or status["status"]!="completed":
                raise ValueError(_local_text('operations.schedule_7'))
        with db:
            result=server.chats.request(db,owner,tid,revision,text=job["prompt"],token=status["ticket"],
                        realtime=True,automatic=True,before_send=guard,source="schedule",
                        job=job["id"],reservation=reserved)
            submitting()
            turn=result["live"]["turn"]
            timetable.finish(db,owner,reserved,"sent",_local_text('operations.schedule_2'),turn)
            alert(db,"schedule",_local_text('operations.schedule_8')+job["title"],"job/"+str(reserved),
                  identity(tid),job["id"])
    except (ValueError,KeyError,TypeError,AttributeError,EOFError,RuntimeError,OSError,sqlite3.Error) as exc:
        import channel
        uncertain=sending and not isinstance(exc,channel.Occupied)
        if uncertain:
            note=_local_text('operations.schedule_3')
        elif fresh:
            note=_local_text('operations.schedule_9')
        else:
            note=_local_text('operations.schedule_10')
        with db:
            db.execute("BEGIN IMMEDIATE")
            check(db,owner)
            if timetable.run(db,owner,reserved)["status"]!="reserved":
                return True  # A concurrent project pause already invalidated this claim.
            timetable.finish(db,owner,reserved,"uncertain" if uncertain else "blocked",note)
            alert(db,"errors",_local_text('operations.schedule_13')+note,"job/"+str(reserved),identity(tid) if tid else "",job["id"])
    return True


def initialize(db,server):
    import timetable
    owner=server.owner
    with db:
        db.execute("BEGIN IMMEDIATE")
        check(db,owner)
        prepare(db)
        if os.getenv("CODEX_THREAD_ID")==owner:
            timetable.reconcile(db,owner)
            db.execute("""UPDATE desk_activity SET retry='uncertain' WHERE owner=? AND
                       reservation IS NOT NULL AND retry IN ('waiting','requested','manual')""",(identity(owner),))
        # Only the original service can own a live turn. Never infer a safe retry from a restart.
        db.execute("UPDATE desk_activity SET retry='manual',reason='{}'\n                   WHERE owner=? AND retry IN ('waiting','requested')".format(_local_text('operations.initialize').replace("'", "''")),(identity(owner),))
        db.execute("""UPDATE desk_activity SET retry='uncertain' WHERE owner=? AND retry='dispatch'""",
                   (identity(owner),))
        for r in active(db,owner):
            if r["state"]=="running":
                db.execute("UPDATE desk_activity SET state='lost' WHERE id=?",(r["id"],))
                alert(db,"errors",_local_text('operations.initialize_2'),"lost/"+str(r["id"]),r["worker"])


def background(db,server,verified=None):
    owner=server.owner
    if verified is None:
        tick_live(db,server)
        if not queued(db,server):
            return False
    if ledger.project_state(db)!="active" or not ledger.dispatch_allowed(db):
        return False
    if os.getenv("CODEX_THREAD_ID")!=owner or server.scheduler.stop_event.is_set():
        return False
    if capacity(db,owner).full:
        return False
    if recovery(db,server,verified):
        return True
    return schedule(db,server,verified)


def report(db,server):
    """Do not hold a write lock or run metering on the three-second snapshot path."""
    owner=server.owner
    verified=server.directory.read(force=True)
    if not verified or owner not in verified:
        raise ValueError(_local_text('operations.report'))
    data=ledger.snapshot(db)
    workers=[dict(id=w["id"],label=verified[w["id"]] or w["label"])
             for w in data["workers"] if w["id"] in verified and w["id"]!=owner]
    stats=server.meter.report(owner,workers)
    current=server.directory.read(force=True)
    if (not current or owner not in current or getattr(current,"account_project",None)!=getattr(verified,"account_project",None)
            or os.getenv("CODEX_THREAD_ID")!=owner):
        raise ValueError(_local_text('operations.report_2'))
    db.execute("BEGIN")
    check(db,owner)
    if hasattr(server,"lifecycle"):
        server.lifecycle._admin(db,server,True)
    valid=links(db)
    if any(w["id"] not in current or valid.get(identity(w["id"]))!=w["id"] for w in workers):
        raise ValueError(_local_text('operations.report_2'))
    import usage_attribution
    usage_attribution.annotate(db,owner,stats,{owner,*(w["id"] for w in workers)})
    return stats


def api(db,req,server,editor):
    owner=server.owner
    op=req["op"]
    if not editor or os.getenv("CODEX_THREAD_ID")!=owner:
        raise ValueError(_local_text('operations.api_2'))
    if op=="usage-report":
        return report(db,server)
    if op=="schedule-preview":
        ledger.require_active(db)
    verified=server.directory.read(force=op!="alert-read")
    if not verified or owner not in verified:
        raise ValueError(_local_text('operations.api_3'))
    if op=="schedule-preview":
        import timetable
        # Do not prepare tables, initialize feeds, create jobs or claim a slot
        # while the user is still reviewing the proposed calendar.
        db.execute("BEGIN")
        check(db,owner)
        ledger.require_lead(db)
        ledger.require_active(db)
        if hasattr(server,"lifecycle"):
            server.lifecycle.check_board(db)
        return _visible_job(db,timetable.preview(db,owner,req,verified),verified)
    db.execute("BEGIN IMMEDIATE")
    check(db,owner)
    ledger.require_lead(db)
    prepare(db)
    if op=="alert-read":
        number=relay.identifier(req.get("id"))
        if req.get("all") is True:
            db.execute("UPDATE desk_alerts SET seen=1 WHERE id<=?",(number,))
        else:
            db.execute("UPDATE desk_alerts SET seen=1 WHERE id=?",(number,))
        return {"ok":True}
    if op=="quota-control":
        return retry_control(db,owner,req)
    import timetable
    if op=="schedule-edit":
        if req.get("action") not in ("cancel","pause"):
            ledger.require_dispatch(db)
        result=timetable.edit(db,owner,req,verified)
        if req.get("action") in ("cancel","pause"):
            for row in db.execute("""SELECT * FROM desk_activity WHERE owner=? AND job=?
                    AND retry IN ('waiting','manual','requested','dispatch')""",
                    (identity(owner),result["id"])).fetchall():
                close_hold(db,owner,row,_local_text('operations.api_4'))
                db.execute("UPDATE desk_activity SET retry='cancelled' WHERE id=?",(row["id"],))
                result=timetable._display(timetable._job(db,owner,result["id"]),int(time.time()))
        return _visible_job(db,result,verified) if result else {"ok":True}
    raise ValueError(_local_text('operations.api'))
