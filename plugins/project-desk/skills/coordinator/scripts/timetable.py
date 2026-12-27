"""Project-owned calendar and durable reservations. The panel owns transactions.

Only explicit UI actions enable a schedule. The service commits claim before
dispatch and revalidates the reservation in a fresh transaction. A restart
never replays a reservation whose delivery is in doubt.
"""
from desk_catalog import native as _local_text
import calendar
from datetime import datetime, timedelta
import hashlib
import json
import os
import re
import time
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import ledger
import settings
import workflow

_STEPS = dict(hourly=timedelta(hours=1), daily=timedelta(days=1), weekly=timedelta(days=7))
_MONTHS = dict(monthly=1, quarterly=3, yearly=12)
_SCHEDULED = _local_text('timetable.labels')
_STALE = _local_text('timetable.labels_2')
_UNCERTAIN = _local_text('timetable.labels_3')
_MODEL_PAUSE = _local_text('timetable.labels_4')
_MODEL_RUNNING = _local_text('timetable.labels_5')
_SCOPE_CHANGED = _local_text('timetable.labels_6')


def _clock(start, zone):
    if (not isinstance(zone, str) or len(zone) > 128 or
            not re.fullmatch(r"[a-zA-Z0-9_+-]+(?:/[a-zA-Z0-9_+-]+)*", zone) or
            zone.split("/")[0] in ("posix", "right", "localtime", "posixrules")):
        raise ValueError(_local_text('timetable.clock'))
    try:
        tz = ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError, OSError):
        raise ValueError(_local_text('timetable.clock_3')) from None
    if not isinstance(start, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}", start):
        raise ValueError(_local_text('timetable.clock_2'))
    try:
        first = datetime.fromisoformat(start)
        if _instant(first, tz) is None:
            raise ValueError
    except (ValueError, OverflowError, OSError):
        raise ValueError(_local_text('timetable.clock_4')) from None
    return first, tz


def _instant(wall, tz):
    # Choose the first occurrence of a repeated wall time. A spring gap
    # does not round trip and must not silently move the user's appointment.
    stamp = int(wall.replace(tzinfo=tz, fold=0).timestamp())
    if datetime.fromtimestamp(stamp, tz).replace(tzinfo=None) == wall:
        return stamp


def _after(job, now, *, clock=None):
    """First future wall-clock occurrence, without iterating through missed runs."""
    first, tz = clock or _clock(job["start"], job["zone"])
    cadence = job["interval"]
    if cadence not in ("once", *_MONTHS, *_STEPS):
        raise ValueError(_local_text('timetable.after'))
    initial = _instant(first, tz)
    if initial > now:
        return initial
    if cadence == "once":
        return None
    current = datetime.fromtimestamp(now, tz).replace(tzinfo=None)
    months = _MONTHS.get(cadence)
    if months:
        elapsed = (current.year - first.year) * 12 + current.month - first.month
        index = elapsed // months
    else:
        index = (current - first) // _STEPS[cadence]
    index = max(0, index)
    while True:
        try:
            if months:
                year, month = divmod(first.month - 1 + index * months, 12)
                year, month = first.year + year, month + 1
                # Always anchor to the chosen day. February must not turn
                # a January 31st schedule into March 28th.
                day = min(first.day, calendar.monthrange(year, month)[1])
                candidate = first.replace(year=year, month=month, day=day)
            else:
                candidate = first + _STEPS[cadence] * index
            stamp = _instant(candidate, tz)
        except (OverflowError, OSError, ValueError):
            return None
        if stamp is not None and stamp > now:
            return stamp
        index += 1


def _forecast(job, now):
    """Natural triggers only. A due, deferred or manual request uses one future
    slot on claim. A running reservation has already consumed its slot."""
    job["upcoming"] = []
    job["catchUp"] = False
    job["recheck"] = False
    state = job["state"]
    if not job["enabled"] or state not in ("scheduled", "pending", "running"):
        return job
    left = job["limit"] - job["used"]
    if left <= 0:
        return job
    clock = _clock(job["start"], job["zone"])
    cursor = now
    if state == "scheduled":
        due = job["next"]
        # The scheduler can move 'next' to a short retry deadline without
        # moving the original calendar anchor. Never present a retry as a run.
        if due <= now or _after(job, due-1, clock=clock) != due:
            job["catchUp"] = due <= now
            job["recheck"] = due > now
            cursor = max(now, due)
            left -= 1
        else:
            # Respect the committed next trigger even if the clock moved back.
            job["upcoming"].append(due)
            cursor = due
            left -= 1
    elif state == "pending":
        cursor = max(now, job["next"] or now)
        left -= 1
    elif job.get("history"):
        # finish() also uses the later of reservation and completion time.
        stamp = job["history"][0]["utc"]
        cursor = max(now, int(datetime.fromisoformat(stamp+"+00:00").timestamp()))
    for _ in range(min(3-len(job["upcoming"]), left)):
        cursor = _after(job, cursor, clock=clock)
        if cursor is None:
            break
        job["upcoming"].append(cursor)
    return job


def _display(job, now):
    # A bad old zone must not make the rest of the project inaccessible.
    try:
        return _forecast(job, now)
    except (ValueError, TypeError, KeyError, OverflowError, OSError):
        job.update(upcoming=[], catchUp=False, recheck=False, calendarUnavailable=True)
        return job


def _guard(db, owner, write=False):
    ledger.check_root(db)
    if not owner or owner != ledger.meta(db, "coordinator"):
        raise ValueError(_local_text('timetable.guard'))
    if os.getenv("CODEX_THREAD_ID"):
        ledger.require_lead(db)
    if write and not db.in_transaction:
        raise ValueError(_local_text('timetable.guard_2'))


def _exists(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_schedules'").fetchone()


def _tables(db):
    # NULL task means a fresh worker on each occurrence. The run stores its
    # own mode because it acquires a task after launch and jobs can be edited.
    db.execute("""CREATE TABLE IF NOT EXISTS desk_schedules(
        id INTEGER PRIMARY KEY AUTOINCREMENT, owner TEXT NOT NULL,
        title TEXT NOT NULL, task INTEGER REFERENCES tasks(id),
        binding TEXT NOT NULL, prompt TEXT NOT NULL, interval TEXT NOT NULL, zone TEXT NOT NULL,
        start TEXT NOT NULL, next INTEGER, enabled INTEGER NOT NULL, quota INTEGER NOT NULL,
        used INTEGER NOT NULL DEFAULT 0, state TEXT NOT NULL, notes TEXT NOT NULL,
        revision INTEGER NOT NULL DEFAULT 0, writeScope TEXT, CHECK(task IS NOT NULL OR binding=''))""")
    db.execute("""CREATE TABLE IF NOT EXISTS desk_schedule_runs(
        id INTEGER PRIMARY KEY AUTOINCREMENT, job INTEGER NOT NULL REFERENCES desk_schedules(id),
        task INTEGER, binding TEXT NOT NULL, revision INTEGER NOT NULL,
        utc TEXT NOT NULL, status TEXT NOT NULL, note TEXT NOT NULL, turn TEXT,
        mode TEXT NOT NULL DEFAULT 'reuse' CHECK(mode IN ('new','reuse')),
        CHECK(task IS NOT NULL OR (mode='new' AND binding='')))""")
    db.execute("""CREATE INDEX IF NOT EXISTS schedule_due ON desk_schedules(owner,next)""")
    db.execute("""CREATE INDEX IF NOT EXISTS schedule_history ON desk_schedule_runs(job,id)""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS schedule_running ON desk_schedule_runs(job)
                  WHERE status IN ('reserved','sent')""")


def _ensure(db):
    columns = {col["name"]: col for col in db.execute("PRAGMA table_info(desk_schedules)")}
    if not columns or not columns["task"]["notnull"]:
        _tables(db)
        if columns and "writeScope" not in columns:
            db.execute("ALTER TABLE desk_schedules ADD COLUMN writeScope TEXT")
        return
    # SQLite can't drop a NOT NULL constraint in place. Keep foreign keys
    # enabled throughout and let the caller roll back the entire edit.
    if not db.in_transaction:
        raise ValueError(_local_text('timetable.ensure'))
    db.execute("SAVEPOINT upgrade_schedules")
    try:
        sequences = db.execute("""SELECT name,seq FROM sqlite_sequence
            WHERE name IN ('desk_schedules','desk_schedule_runs')""").fetchall()
        db.execute("CREATE TABLE desk_schedule_runs_old AS SELECT * FROM desk_schedule_runs")
        db.execute("CREATE TABLE desk_schedules_old AS SELECT * FROM desk_schedules")
        db.execute("DROP TABLE desk_schedule_runs")
        db.execute("DROP TABLE desk_schedules")
        _tables(db)
        db.execute("INSERT INTO desk_schedules SELECT *, NULL FROM desk_schedules_old")
        db.execute("INSERT INTO desk_schedule_runs SELECT *, 'reuse' FROM desk_schedule_runs_old")
        db.execute("DROP TABLE desk_schedule_runs_old")
        db.execute("DROP TABLE desk_schedules_old")
        for name, seq in sequences:
            db.execute("UPDATE sqlite_sequence SET seq=max(seq,?) WHERE name=?", (seq, name))
    except Exception:
        db.execute("ROLLBACK TO upgrade_schedules")
        raise
    finally:
        db.execute("RELEASE upgrade_schedules")


def _id(number):
    if type(number) is not int or not 0 < number < 2**63:
        raise ValueError(_local_text('timetable.id'))
    return number


def _binding(task, rowid, tid):
    # Keep an opaque link identity, never a second copy of a deleted thread ID.
    return hashlib.sha256(f"{task}/{rowid}/{tid}".encode()).hexdigest()


def _link(db, task):
    if task is None:
        return None, ""
    row = db.execute("SELECT rowid,worker FROM task_links WHERE task=? AND ended IS NULL", (task,)).fetchone()
    if row:
        return row["worker"], _binding(task, row["rowid"], row["worker"])
    return None, None


def _write_scope(binding, paths):
    # Legacy and unscoped plans carry no write authorization. Never infer it
    # from the worker's other tasks, its prior turns, or prompt text.
    if paths:
        return hashlib.sha256(json.dumps([binding, paths]).encode()).hexdigest()


def _target(db, owner, job, verified):
    if job["scopeChanged"]:
        raise ValueError(_SCOPE_CHANGED)
    if job["task"] is None and job["mode"] == "new":
        if not isinstance(verified, dict) or owner not in verified:
            raise ValueError(_local_text('timetable.target_4'))
        return None
    task = ledger.get_task(db, _id(job["task"]))
    tid, binding = _link(db, job["task"])
    if not tid or tid == owner or binding != job["binding"] or task["state"] == "done":
        raise ValueError(_local_text('timetable.target'))
    ledger.check_handover(db, tid, job["task"])
    if not isinstance(verified, dict) or owner not in verified or tid not in verified:
        raise ValueError(_local_text('timetable.target_2'))
    if ledger.was_deleted(db, tid) or ledger.worker(db, tid, verified)["resolved"]:
        raise ValueError(_local_text('timetable.target_3'))
    return tid


def _history(db, number):
    # One indexed lookup for the history, even after many independent launches.
    for row in db.execute("""SELECT r.*,l.rowid AS link_id,l.worker AS linked_worker
            FROM desk_schedule_runs r LEFT JOIN task_links l ON l.task=r.task AND l.ended IS NULL
            WHERE r.job=? ORDER BY r.id DESC LIMIT 20""", (number,)):
        item = {k: row[k] for k in ("id", "utc", "status", "note", "turn", "task")}
        item["mode"] = row["mode"] if "mode" in row.keys() else "reuse"
        tid = row["linked_worker"]
        item["thread"] = tid if tid and row["binding"] == _binding(row["task"], row["link_id"], tid) else None
        yield item


def _public(db, row):
    job = dict(row)
    job.pop("owner")
    job["mode"] = "new" if job["task"] is None else "reuse"
    stamp = job.pop("writeScope", None)
    paths = workflow._paths(db, job["task"]) if job["task"] else []
    job["scopeChanged"] = stamp != _write_scope(job["binding"], paths)
    job["readOnly"] = stamp is None
    job["writePaths"] = paths if not job["scopeChanged"] else []
    job["limit"] = job.pop("quota")
    job["enabled"] = bool(job["enabled"])
    tid, binding = _link(db, job["task"])
    job["thread"] = tid if binding == job["binding"] else None
    job["history"] = list(_history(db, job["id"]))
    return job


def _job(db, owner, number):
    if _exists(db):
        row = db.execute("SELECT * FROM desk_schedules WHERE id=? AND owner=?", (_id(number), owner)).fetchone()
        if row:
            return _public(db, row)
    raise ValueError(_local_text('timetable.job'))


def summary(db, owner):
    _guard(db, owner)
    if not _exists(db):
        return []
    now = int(time.time())
    return [_display(_public(db, row), now) for row in db.execute(
        "SELECT * FROM desk_schedules WHERE owner=? ORDER BY id DESC", (owner,))]


def pause_for_models(db, owner):
    """Stop new-worker launches on a model change. Keep sent retries on their original thread."""
    _guard(db, owner, True)
    if not _exists(db):
        return
    if db.execute("""SELECT 1 FROM desk_schedules s JOIN desk_schedule_runs r ON r.job=s.id
            WHERE s.owner=? AND s.task IS NULL AND r.status='reserved'""", (owner,)).fetchone():
        raise ValueError(_local_text('timetable.pause_for_models'))
    db.execute("""UPDATE desk_schedules SET state='paused',enabled=0,next=NULL,notes=?,revision=revision+1
        WHERE owner=? AND task IS NULL AND state IN ('scheduled','pending')""", (_MODEL_PAUSE, owner))
    # validate() depends on this revision for an in-flight quota continuation.
    db.execute("""UPDATE desk_schedules SET enabled=0,next=NULL,notes=?
        WHERE owner=? AND task IS NULL AND state='running' AND enabled=1""", (_MODEL_RUNNING, owner))


def _check_revision(job, req):
    if type(req.get("revision")) is not int or job["revision"] != req["revision"]:
        raise ValueError(_STALE)


def _schedule(job, now):
    future = _after(job, now)
    if future is None:
        raise ValueError(_local_text('timetable.schedule'))
    if job["enabled"]:
        job.update(state="scheduled", next=future, notes=_SCHEDULED)
    else:
        job.update(state="paused", next=None, notes=_local_text('timetable.schedule_2'))


def _plan(db, owner, req, verified, confirm=False):
    if not isinstance(req, dict):
        raise ValueError(_local_text('timetable.plan'))
    action = req.get("action")
    if any(k in req for k in ("readOnly", "writePaths", "writeScope", "sandbox", "sandboxPolicy", "approvalPolicy")):
        raise ValueError(_local_text('timetable.plan_2'))
    if any(k in req for k in ("model", "provider", "effort", "workerDefault", "modelProvider", "reasoningEffort")):
        raise ValueError(_local_text('timetable.plan_3'))
    now = int(time.time())
    if "id" in req:
        job = _job(db, owner, req["id"])
        _check_revision(job, req)
        if job["state"] == "cancelled":
            raise ValueError(_local_text('timetable.plan_5'))
        if action == "cancel":
            job.update(enabled=False, next=None, state="cancelled", notes=_local_text('timetable.plan_17'))
            return _forecast(job, now)
        if action == "pause":
            if job["state"] not in ("scheduled", "pending", "running"):
                raise ValueError(_local_text('timetable.plan_18'))
            active = job["state"] == "running"
            job.update(enabled=False, next=None, state="running" if active else "paused",
                       notes=_local_text('timetable.plan_21') if active else _local_text('timetable.plan_22'))
            return _forecast(job, now)
        if job["state"] in ("running", "pending"):
            raise ValueError(_local_text('timetable.plan_6'))
    elif action == "save":
        job = dict(id=None, revision=0, used=0, enabled=True, history=[])
    else:
        raise ValueError(_local_text('timetable.plan_7'))
    if action == "save":
        mode = req.get("mode", "reuse")
        if mode not in ("reuse", "new"):
            raise ValueError(_local_text('timetable.plan_8'))
        task = None if mode == "new" else _id(req.get("task"))
        interval = req.get("interval")
        if job["id"] is not None and job["task"] is not None and task != job["task"]:
            # Changing the destination must also respect the original assignment.
            ledger.check_handover(db, job["thread"], job["task"])
        if interval not in ("once", *_MONTHS, *_STEPS):
            raise ValueError(_local_text('timetable.plan_9'))
        limit = req.get("limit", 1)
        if type(limit) is not int or not job["used"] < limit <= 1000 or (interval == "once" and limit != 1):
            raise ValueError(_local_text('timetable.plan_10'))
        enabled = req.get("enabled", job["enabled"])
        if type(enabled) is not bool:
            raise ValueError(_local_text('timetable.plan_11'))
        tid, binding = _link(db, task)
        paths = workflow._paths(db, task) if task else []
        job.update(readOnly=not paths, writePaths=paths, scopeChanged=False)
        job.update(mode=mode, task=task, binding=binding, thread=tid, interval=interval, limit=limit,
                   title=settings._text(req.get("title"), 120).strip(),
                   prompt=settings._text(req.get("prompt"), 4000).strip(),
                   zone=req.get("zone"), start=req.get("start"), enabled=enabled and job["enabled"])
    elif action in ("resume", "now"):
        if req.get("mode", job["mode"]) != job["mode"]:
            raise ValueError(_STALE)
        if job["used"] >= job["limit"]:
            raise ValueError(_local_text('timetable.plan_19'))
        if action == "resume" and job["enabled"]:
            raise ValueError(_local_text('timetable.plan_20'))
    else:
        raise ValueError(_local_text('timetable.plan_12'))
    if job["mode"] == "new":
        if req.get("task") is not None or req.get("thread") is not None:
            raise ValueError(_local_text('timetable.plan_13'))
        import model_defaults
        job["workerDefault"] = model_defaults.read(db)["worker"]
        if ((confirm and "expectedWorkerDefault" not in req)
                or req.get("expectedWorkerDefault", job["workerDefault"]) != job["workerDefault"]):
            raise ValueError(_local_text('timetable.plan_14'))
    _target(db, owner, job, verified)
    if req.get("expectedWritePaths", job["writePaths"]) != job["writePaths"]:
        raise ValueError(_SCOPE_CHANGED)
    # Use the existing preview token to bind both the link and declared
    # paths. A formerly read-only preview cannot confirm new write access.
    expected = job["binding"]
    if action == "save" and job["writePaths"]:
        expected = _write_scope(job["binding"], job["writePaths"])
        if confirm and "expectedBinding" not in req:
            raise ValueError(_SCOPE_CHANGED)
    if (req.get("expectedThread", job["thread"]) != job["thread"]
            or req.get("expectedBinding", expected) != expected):
        raise ValueError(_local_text('timetable.plan_4'))
    if not confirm:
        job["binding"] = expected
    if action == "now":
        job.update(state="pending", next=now, notes=_local_text('timetable.plan_15'))
    else:
        if action == "resume":
            job["enabled"] = True
        _schedule(job, now)
        if req.get("expectedNext", job["next"]) != job["next"]:
            raise ValueError(_local_text('timetable.plan_16'))
    _forecast(job, now)
    if "expectedUpcoming" in req:
        dates = req["expectedUpcoming"]
        if (not isinstance(dates,list) or len(dates)>3 or any(type(t) is not int for t in dates)
                or dates != job["upcoming"]):
            raise ValueError(_local_text('timetable.plan_16'))
    return job


def preview(db, owner, req, verified):
    _guard(db, owner)
    return _plan(db, owner, req, verified)


def edit(db, owner, req, verified):
    _guard(db, owner, True)
    job = _plan(db, owner, req, verified, confirm=True)
    _ensure(db)
    params = dict(job, owner=owner, quota=job["limit"])
    params["scope"] = _write_scope(job["binding"], job["writePaths"])
    if job["id"] is None:
        number = db.execute("""INSERT INTO desk_schedules(owner,title,task,binding,prompt,interval,
            zone,start,next,enabled,quota,state,notes,writeScope) VALUES (:owner,:title,:task,:binding,:prompt,
            :interval,:zone,:start,:next,:enabled,:quota,:state,:notes,:scope)""", params).lastrowid
    else:
        number = job["id"]
        db.execute("""UPDATE desk_schedules SET title=:title,task=:task,binding=:binding,
            prompt=:prompt,interval=:interval,zone=:zone,start=:start,next=:next,enabled=:enabled,
            writeScope=CASE WHEN :save THEN :scope ELSE writeScope END,
            quota=:quota,state=:state,notes=:notes,revision=revision+1 WHERE id=:id""",
                   dict(params, save=req["action"]=="save"))
    saved = _display(_job(db, owner, number), int(time.time()))
    if "workerDefault" in job:
        saved["workerDefault"] = job["workerDefault"]
    return saved


def _handover_pending(db, job):
    if job["mode"] == "new":
        return False
    try:
        ledger.check_handover(db, job["thread"], job["task"])
    except ValueError:
        return True
    return False


def due(db, owner):
    _guard(db, owner)
    if not _exists(db):
        return None
    rows = db.execute("""SELECT * FROM desk_schedules WHERE owner=? AND next<=? AND used<quota
        AND ((state='scheduled' AND enabled=1) OR state='pending')
        ORDER BY next,id""", (owner, int(time.time())))
    # Sibling tasks on the same thread keep their cadence and quota. Let other
    # workers run without waiting for the review to finish.
    for row in rows:
        job = _public(db, row)
        if not _handover_pending(db, job):
            return job
    return None


def _record(db, job, status, note):
    _ensure(db)
    return db.execute("""INSERT INTO desk_schedule_runs(job,task,binding,revision,utc,status,note,mode)
        VALUES (?,?,?,?,datetime(?,'unixepoch'),?,?,?)""",
        (job["id"], job["task"], job["binding"], job["revision"] + 1,
         int(time.time()), status, note, job["mode"])).lastrowid


def claim(db, owner, job, verified):
    """Reserve one slot. A blocked/deferred plan returns None and still needs commit."""
    _guard(db, owner, True)
    current = _job(db, owner, job.get("id"))
    _check_revision(current, job)
    if (current["state"] not in ("scheduled", "pending") or current["next"] is None
            or current["next"] > int(time.time()) or current["used"] >= current["limit"]
            or current["mode"] != job.get("mode", "reuse")
            or any(current[k] != job.get(k) for k in ("next", "task", "binding", "prompt"))):
        raise ValueError(_STALE)
    try:
        tid = _target(db, owner, current, verified)
    except ValueError as exc:
        if _handover_pending(db, current):
            return None  # Review began between selection and the write transaction.
        _record(db, current, "blocked", str(exc))
        db.execute("""UPDATE desk_schedules SET state='blocked',enabled=0,next=NULL,notes=?,
            revision=revision+1 WHERE id=?""", (str(exc), current["id"]))
        return None
    if tid != job.get("thread"):
        raise ValueError(_STALE)
    try:
        if current["mode"] == "reuse":
            if any(task == current["task"] for task, _ in workflow.reserved_paths(db)):
                raise ValueError(_local_text('timetable.claim_3'))
            workflow.check(db, current["task"], "working")
    except ValueError as exc:
        # No native call. Keep the original cadence anchored to start while
        # allowing another ready schedule to proceed during transient conflicts.
        db.execute("""UPDATE desk_schedules SET next=?,notes=?,revision=revision+1 WHERE id=?""",
                   (int(time.time()) + 60, _local_text('timetable.claim_4') + str(exc)[:500], current["id"]))
        return None
    run_id = _record(db, current, "reserved", _local_text('timetable.claim'))
    if current["mode"] == "reuse":
        workflow.reserve_paths(db, current["task"], run_id)
    db.execute("UPDATE desk_schedules SET state='running',next=NULL,used=used+1,\n        revision=revision+1,notes='{}' WHERE id=?".format(_local_text('timetable.claim_2').replace("'", "''")), (current["id"],))
    return run_id


def run(db, owner, run_id):
    _guard(db, owner)
    if _exists(db):
        row = db.execute("""SELECT r.*,CAST(strftime('%s',r.utc) AS INTEGER) AS reserved_at
            FROM desk_schedule_runs r JOIN desk_schedules s ON r.job=s.id
            WHERE r.id=? AND s.owner=?""", (_id(run_id), owner)).fetchone()
        if row:
            tid, binding = _link(db, row["task"])
            record = dict(row, thread=tid if row["binding"] == binding else None)
            record.setdefault("mode", "reuse")
            return record
    raise ValueError(_local_text('timetable.run'))


def _reservation(db, owner, run_id):
    record = run(db, owner, run_id)
    job = _job(db, owner, record["job"])
    if job["mode"] == "new" and record["status"] == "sent":
        valid_target = record["task"] is not None
    else:
        valid_target = record["task"] == job["task"] and record["binding"] == job["binding"]
    if (record["status"] not in ("reserved", "sent") or job["state"] != "running"
            or job["mode"] != record["mode"] or job["revision"] != record["revision"] or not valid_target):
        raise ValueError(_local_text('timetable.reservation'))
    return job, record


def validate(db, owner, run_id, verified):
    """Final gate before a committed reservation is sent or a quota stop resumed."""
    job, record = _reservation(db, owner, run_id)
    if job["mode"] == "new" and record["status"] == "sent":
        # Retry only the exact task and link launched by this occurrence.
        job.update(task=record["task"], thread=record["thread"], binding=record["binding"])
    _target(db, owner, job, verified)
    if job["task"] is not None:
        if job["mode"] == "reuse":
            workflow.verify_paths(db, job["task"], run_id)
        workflow.check(db, job["task"], "working")
    return job


def read_only(db, owner, run_id):
    """Derive the native turn policy from the committed reservation, including retries."""
    job, record = _reservation(db, owner, run_id)
    if job["scopeChanged"]:
        raise ValueError(_SCOPE_CHANGED)
    if record["mode"] == "new":
        return True
    workflow.verify_paths(db, record["task"], run_id)
    return job["readOnly"]


def bind_run(db, owner, run_id, task_id):
    """Called after ledger.bind in the same transaction as the sent receipt."""
    _guard(db, owner, True)
    job, record = _reservation(db, owner, run_id)
    if job["mode"] != "new" or record["status"] != "reserved":
        raise ValueError(_local_text('timetable.bind_run'))
    task = ledger.get_task(db, _id(task_id))
    tid, binding = _link(db, task_id)
    if (not tid or task["state"] == "done" or ledger.was_deleted(db, tid)
            or ledger._linked_worker(db, tid)["resolved"]):
        raise ValueError(_local_text('timetable.bind_run_2'))
    ledger.check_handover(db, tid, task_id)
    db.execute("UPDATE desk_schedule_runs SET task=?,binding=? WHERE id=?", (task_id, binding, run_id))
    return run(db, owner, run_id)


def finish(db, owner, run_id, status, note, turn=None):
    """A sent acknowledgement keeps the same reservation until its terminal result."""
    _guard(db, owner, True)
    record = run(db, owner, run_id)
    if status not in ("sent", "blocked", "uncertain", "completed", "failed", "interrupted"):
        raise ValueError(_local_text('timetable.finish'))
    if status == record["status"]:
        return
    if (record["status"] not in ("reserved", "sent")
            or (record["status"] == "sent" and status == "blocked")
            or (record["mode"] == "new" and record["task"] is None
                and status not in ("blocked", "uncertain"))
            or (record["mode"] == "new" and record["task"] is not None and status == "blocked")):
        raise ValueError(_local_text('timetable.finish_2'))
    if not isinstance(note, str) or (turn is not None and (not isinstance(turn, str) or len(turn) > 256)):
        raise ValueError(_local_text('timetable.finish_3'))
    note = note[:2000]
    db.execute("""UPDATE desk_schedule_runs SET status=?,note=?,turn=coalesce(?,turn)
        WHERE id=?""", (status, note, turn, run_id))
    if status in ("blocked", "completed", "failed", "interrupted"):
        workflow.release_paths(db, run_id)
    elif status == "uncertain" and record["mode"] == "reuse":
        import operations
        operations.uncertain_schedule(db, owner, record)
    job = _job(db, owner, record["job"])
    if status == "sent":
        if job["revision"] == record["revision"]:
            db.execute("UPDATE desk_schedules SET notes='{}' WHERE id=?".format(_local_text('timetable.finish_5').replace("'", "''")), (job["id"],))
        return
    used = job["used"] - int(status == "blocked")
    future = None
    if job["state"] == "cancelled":
        state, notes = "cancelled", _local_text('timetable.finish_4')
    elif status == "uncertain":
        state, notes = "uncertain", _local_text('timetable.finish_6')
    elif job["revision"] != record["revision"]:
        state, notes = "paused", _local_text('timetable.finish_7')
    elif status != "completed":
        state, notes = "blocked", _local_text('timetable.finish_8')
    elif used >= job["limit"]:
        state, notes = "finished", _local_text('timetable.finish_9')
    elif not job["enabled"]:
        state, notes = "paused", _MODEL_PAUSE if job["notes"] == _MODEL_RUNNING else _local_text('timetable.finish_10')
    else:
        # Long-running turns and offline time are not a backlog to replay.
        future = _after(job, max(record["reserved_at"], int(time.time())))
        state, notes = ("scheduled", _SCHEDULED) if future else ("finished", _local_text('timetable.finish_11'))
    db.execute("""UPDATE desk_schedules SET state=?,enabled=?,next=?,used=?,notes=?,
        revision=revision+1 WHERE id=?""", (state, future is not None, future, used, notes, job["id"]))


def reconcile(db, owner):
    """Pause orphaned launches and requests without changing ordinary future jobs."""
    _guard(db, owner, True)
    if not _exists(db):
        return
    # Never reactivate old instructions after a handoff back to a previous owner.
    db.execute("UPDATE desk_schedules SET state='paused',enabled=0,next=NULL,revision=revision+1,\n        notes='{}' WHERE owner<>? AND state IN ('scheduled','pending')".format(_local_text('timetable.reconcile').replace("'", "''")), (owner,))
    rows = db.execute("""SELECT r.id FROM desk_schedule_runs r JOIN desk_schedules s ON s.id=r.job
        WHERE s.owner=? AND r.status IN ('reserved','sent')""", (owner,)).fetchall()
    for row in rows:
        finish(db, owner, row["id"], "uncertain", _UNCERTAIN)
    db.execute("UPDATE desk_schedules SET state='paused',enabled=0,next=NULL,revision=revision+1,\n        notes='{}' WHERE owner=? AND state='pending'".format(_local_text('timetable.reconcile_2').replace("'", "''")), (owner,))
