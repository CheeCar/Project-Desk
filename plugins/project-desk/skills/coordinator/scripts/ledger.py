"""Project-local state. All changes are made in a caller-owned transaction."""
from desk_catalog import native as _local_text
import hashlib
import os
import sqlite3
from pathlib import Path
from threads import THREAD_ID

FOLDER = Path(".project-desk")
DB = FOLDER / "desk.sqlite3"
STATES = dict(waiting=_local_text('ledger.labels'), review=_local_text('ledger.labels_2'), working=_local_text('ledger.labels_3'), queued=_local_text('ledger.labels_4'), done=_local_text('ledger.labels_5'))
PREVIEW_LIMIT = 64 * 1024
SCHEMA = "4"


def create_workers(db):
    # Do not use executescript here: it would commit an upgrade mid-transaction.
    db.execute("""CREATE TABLE workers(id TEXT PRIMARY KEY, label TEXT NOT NULL,
        pinned INTEGER NOT NULL DEFAULT 0, resolved INTEGER NOT NULL DEFAULT 0,
        revision INTEGER NOT NULL DEFAULT 0)""")
    db.execute("""CREATE TABLE task_links(task INTEGER NOT NULL, worker TEXT NOT NULL,
        started TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, ended TEXT,
        FOREIGN KEY(task) REFERENCES tasks(id), FOREIGN KEY(worker) REFERENCES workers(id))""")
    db.execute("CREATE UNIQUE INDEX one_active_link ON task_links(task) WHERE ended IS NULL")
    db.execute("CREATE INDEX by_worker ON task_links(worker,ended)")


TASKS = """SELECT t.id,t.title,t.acceptance,t.state,t.note,t.updated,t.archived,t.revision,
                  w.id AS thread,w.label
           FROM tasks t LEFT JOIN task_links l ON l.task=t.id AND l.ended IS NULL
           LEFT JOIN workers w ON w.id=l.worker"""


def meta(db, name):
    row = db.execute("SELECT value FROM desk_meta WHERE name=?", (name,)).fetchone()
    return row[0] if row else None


def put(db, key, value):
    db.execute("INSERT OR REPLACE INTO desk_meta VALUES (?,?)", (key, value))


def check_root(db):
    root = meta(db, "root")
    if not root or meta(db, "schema") != SCHEMA:
        raise ValueError(_local_text('ledger.check_root'))
    if root != str(Path.cwd()):
        raise ValueError(_local_text('ledger.check_root_2'))


def project_state(db):
    state=meta(db,"project-state")
    if state is None:
        return "active"
    if state not in ("active","paused","archived"):
        raise ValueError(_local_text('ledger.project_state'))
    return state


def require_active(db):
    state=project_state(db)
    if state!="active":
        raise ValueError(_local_text('ledger.require_active') if state=="archived" else _local_text('ledger.require_active_2'))


def dispatch_allowed(db):
    """A process-level restriction cannot be lifted from the project panel."""
    return os.getenv("PROJECT_DESK_DISPATCH","") in ("","on") and meta(db,"dispatch-mode")!="off"


def require_dispatch(db):
    require_active(db)
    if not dispatch_allowed(db):
        raise ValueError(_local_text('ledger.require_dispatch'))


def check_handover(db,tid=None,task=None):
    """Serialize handover against ordinary mutations, even from a second client."""
    import successor
    import manual_launch
    if manual_launch.pending(db,tid=tid,task=task):
        raise ValueError(manual_launch.UNKNOWN)
    if ((tid and successor.is_locked(db,tid)) or
            (task and successor.task_locked(db,task))):
        raise ValueError(_local_text('ledger.check_handover'))


def actor():
    tid = os.getenv("CODEX_THREAD_ID", "")
    if not THREAD_ID.fullmatch(tid):
        raise ValueError(_local_text('ledger.actor'))
    return tid


def require_lead(db):
    if meta(db, "coordinator") != actor():
        raise ValueError(_local_text('ledger.require_lead'))


def connect(create=False, upgrade=False, *, staging=None):
    if FOLDER.is_symlink() or DB.is_symlink():
        raise ValueError(_local_text('ledger.connect'))
    target = DB
    if staging is not None:
        if not create or staging.parent != FOLDER or staging == DB or staging.is_symlink():
            raise ValueError(_local_text('ledger.connect_3'))
        target = staging
    if create:
        FOLDER.mkdir(mode=0o700, exist_ok=True)
        if DB.exists():
            raise ValueError(_local_text('ledger.connect_4'))
        target.touch(mode=0o600, exist_ok=False)
    if not target.is_file() or target.stat().st_nlink != 1:
        raise ValueError(_local_text('ledger.connect_2'))
    from library_objects import Connection
    db = sqlite3.connect(target.absolute().as_uri()+"?mode=rw",uri=True,factory=Connection)
    db.row_factory = sqlite3.Row
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA foreign_keys=ON")
        if create:
            db.executescript("""
            BEGIN IMMEDIATE;
            CREATE TABLE project(goal TEXT);
            CREATE TABLE tasks(id INTEGER PRIMARY KEY,title TEXT,acceptance TEXT,
              state TEXT DEFAULT 'queued',note TEXT DEFAULT '',
              updated TEXT DEFAULT CURRENT_TIMESTAMP, archived INTEGER NOT NULL DEFAULT 0,
              revision INTEGER NOT NULL DEFAULT 0);
            CREATE TABLE events(task INTEGER,detail TEXT,utc TEXT DEFAULT CURRENT_TIMESTAMP);
            CREATE TABLE desk_meta(name TEXT PRIMARY KEY,value TEXT);
            CREATE TABLE attachments(id INTEGER PRIMARY KEY, task INTEGER, path TEXT,
                preview TEXT, utc TEXT DEFAULT CURRENT_TIMESTAMP, UNIQUE(task,path));
            """)
            create_workers(db)
            put(db, "root", str(Path.cwd()))
            put(db, "schema", SCHEMA)
        elif not upgrade:
            check_root(db)
        return db
    except Exception:
        db.close()
        raise


def backup_board(backup):
    backup.touch(mode=0o600, exist_ok=False)
    # BEGIN IMMEDIATE excludes other writers. Back up via a separate reader.
    source = sqlite3.connect(DB)
    target = sqlite3.connect(backup)
    try:
        source.backup(target)
        if target.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError(_local_text('ledger.backup_board'))
    finally:
        source.close()
        target.close()


def migration_path(legacy, retry=False):
    base = FOLDER / ("before-0.3.sqlite3" if legacy else "before-0.3.1.sqlite3")
    if not retry or not os.path.lexists(base):
        return base
    for index in range(1, 1001):
        path = base.with_name(f"{base.stem}-retry-{index}.sqlite3")
        if not os.path.lexists(path):
            return path
    raise ValueError(_local_text('ledger.migration_path'))


def upgrade(db, verified, *, retry=False):
    require_lead(db)
    schema = meta(db, "schema")
    root = meta(db, "root")
    if schema == SCHEMA:
        check_root(db)
        return
    legacy = schema is None and root is None
    if not legacy and (schema != "3" or root != str(Path.cwd())):
        raise ValueError(_local_text('ledger.upgrade'))
    if actor() not in verified:
        raise ValueError(_local_text('ledger.upgrade_2'))
    backup = migration_path(legacy, retry)
    backup_board(backup)
    _convert(db,verified,legacy,backup)


def _convert(db, verified, legacy, backup):
    """The caller owns the write transaction and verified recovery copy."""
    if not db.in_transaction:
        raise ValueError(_local_text('ledger.upgrade'))
    require_lead(db)
    create_workers(db)
    if legacy:
        db.execute("ALTER TABLE tasks ADD COLUMN archived INTEGER NOT NULL DEFAULT 0")
        db.execute("ALTER TABLE tasks ADD COLUMN revision INTEGER NOT NULL DEFAULT 0")
    for row in db.execute("SELECT * FROM tasks WHERE thread IS NOT NULL ORDER BY id"):
        tid = row["thread"]
        if (legacy or row["archived"] or tid == actor() or not isinstance(tid, str)
                or not THREAD_ID.fullmatch(tid) or tid not in verified or was_deleted(db,tid)):
            event(db,row["id"],_local_text('ledger.upgrade_3'))
            continue
        db.execute("INSERT OR IGNORE INTO workers(id,label) VALUES (?,?)",
                   (tid,verified[tid] or row["label"] or _local_text('ledger.upgrade_4')))
        db.execute("INSERT INTO task_links(task,worker,started) VALUES (?,?,?)",
                   (row["id"],tid,row["updated"]))
    # 3.0 columns remain empty on older macOS SQLite versions without DROP COLUMN.
    db.execute("UPDATE tasks SET thread=NULL,label=NULL")
    put(db, "migration-backup", backup.name)
    put(db, "root", str(Path.cwd()))
    put(db, "schema", SCHEMA)


def rows(db, sql, args=()):
    return [dict(row) for row in db.execute(sql, args)]


def _has_members(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_members'").fetchone()


def _remember_member(db, tid):
    # Older boards stored both active and former workers. Only live links may
    # confer implicit membership. Never backfill from workers or ended links.
    db.execute("""CREATE TABLE IF NOT EXISTS desk_members(
        worker TEXT PRIMARY KEY NOT NULL REFERENCES workers(id) ON DELETE CASCADE)""")
    db.execute("INSERT OR IGNORE INTO desk_members(worker) VALUES (?)", (tid,))


def unregister(db, tid):
    import thread_lifecycle
    thread_lifecycle.forget(db, tid)
    import thread_pair
    thread_pair.revoke(db,tid)
    import keep_list
    import thread_goal
    import thread_mail
    keep_list.detach(db, tid)
    thread_goal.forget(db, tid)
    thread_mail.forget(db, tid)
    if _has_members(db):
        db.execute("DELETE FROM desk_members WHERE worker=? COLLATE NOCASE", (tid,))


def _membership(db):
    query = "SELECT worker FROM task_links WHERE ended IS NULL"
    if _has_members(db):
        query += " UNION SELECT worker FROM desk_members"
    return query


def members(db):
    check_root(db)
    reserved = {(meta(db, "coordinator") or "").lower(), (pending_coordinator(db) or "").lower()}
    retired = {r[0].split("/", 1)[1] for r in db.execute(
        "SELECT name FROM desk_meta WHERE name LIKE 'deleted/%' OR name LIKE 'former-lead/%'")}
    result = []
    # Upgrade previews use tuple connections. Keep the caller's row factory intact.
    cursor = db.cursor()
    cursor.row_factory = sqlite3.Row
    for row in cursor.execute("SELECT * FROM workers WHERE id IN (" + _membership(db) + ") ORDER BY id"):
        tid = row["id"]
        if (isinstance(tid, str) and THREAD_ID.fullmatch(tid) and tid.lower() not in reserved
                and hashlib.sha256(tid.lower().encode("ascii")).hexdigest() not in retired):
            result.append(dict(row))
    return result


def member_ids(db):
    return {row["id"] for row in members(db)}


def snapshot(db, history=False):
    check_root(db)
    data = dict(goal=db.execute("SELECT goal FROM project").fetchone()[0],
                coordinator=meta(db, "coordinator"), root=meta(db, "root"),
                tasks=rows(db, TASKS + " ORDER BY t.id"),
                workers=members(db),
                decisions=rows(db, "SELECT detail,utc FROM events WHERE task IS NULL ORDER BY rowid"),
                files=rows(db, "SELECT id,task,path,utc FROM attachments ORDER BY id DESC"))
    if history:
        data["events"] = rows(db, "SELECT * FROM events WHERE task IS NOT NULL ORDER BY rowid DESC")
    data["counts"] = counts(data["tasks"], data["workers"])
    return data


def counts(tasks, workers=None):
    return dict(threads=len(workers) if workers is not None else len({t["thread"] for t in tasks if t["thread"]}),
                tasks=sum(not t["archived"] for t in tasks),
                pending=sum(t["state"] != "done" for t in tasks),
                archived=sum(t["archived"] for t in tasks))


def get_task(db, number, include_archived=False):
    task = db.execute(TASKS + " WHERE t.id=?", (number,)).fetchone()
    if not task:
        raise ValueError(_local_text('ledger.get_task'))
    if task["archived"] and not include_archived:
        raise ValueError(_local_text('ledger.get_task_2'))
    return task


def event(db, number, detail):
    db.execute("INSERT INTO events(task,detail) VALUES (?,?)", (number, detail))


def add(db, title, acceptance):
    number = db.execute("INSERT INTO tasks(title,acceptance) VALUES (?,?)",
                        (title, acceptance)).lastrowid
    event(db, number, "queued " + title + " · " + acceptance)
    return number


def update(db, number, state, note):
    import workflow
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    workflow.check(db, number, state)
    if state=="done":
        import gitdesk
        gitdesk.suspend(db,_local_text('ledger.update'),number)
    db.execute("UPDATE tasks SET state=?,note=?,updated=CURRENT_TIMESTAMP,revision=revision+1 WHERE id=?",
               (state, note, number))
    event(db, number, state + " " + note)


def _deleted_key(tid):
    return "deleted/" + hashlib.sha256(tid.lower().encode("ascii")).hexdigest()


def was_deleted(db, tid):
    return bool(isinstance(tid, str) and THREAD_ID.fullmatch(tid) and
                meta(db, _deleted_key(tid)) is not None)


def register(db, thread, label, verified):
    check_root(db)
    if (not isinstance(thread, str) or not THREAD_ID.fullmatch(thread)
            or thread.lower() == (meta(db, "coordinator") or "").lower()
            or not verified or thread not in verified or former_coordinator(db, thread)
            or thread.lower() == (pending_coordinator(db) or "").lower()):
        raise ValueError(_local_text('ledger.register'))
    if was_deleted(db, thread):
        raise ValueError(_local_text('ledger.register_2'))
    active = db.execute("SELECT resolved FROM workers WHERE id=? AND id IN (" + _membership(db) + ")",
                        (thread,)).fetchone()
    if active and active["resolved"]:
        raise ValueError(_local_text('ledger.register_3'))
    title = verified[thread] or label
    db.execute("""INSERT INTO workers(id,label) VALUES (?,?)
                  ON CONFLICT(id) DO UPDATE SET label=excluded.label,
                  pinned=CASE WHEN ? THEN pinned ELSE 0 END,
                  revision=revision+1,resolved=0""", (thread, title, active is not None))
    _remember_member(db, thread)
    return title


def bind(db, number, thread, label, verified):
    task = get_task(db, number)
    if task["thread"]:
        raise ValueError(_local_text('ledger.bind'))
    title = register(db, thread, label, verified)
    db.execute("INSERT INTO task_links(task,worker) VALUES (?,?)", (number, thread))
    db.execute("UPDATE tasks SET updated=CURRENT_TIMESTAMP,revision=revision+1 WHERE id=?", (number,))
    event(db, number, "bind " + thread + " " + title)


def check_unsettled(db, tid):
    import operations
    import manual_launch
    import workflow
    if manual_launch.pending(db,tid=tid):
        raise ValueError(manual_launch.UNKNOWN)
    if any(db.execute("SELECT 1 FROM task_links WHERE worker=? AND task=? AND ended IS NULL",
                      (tid, n)).fetchone() for n, _ in workflow.reserved_paths(db)):
        raise ValueError(_local_text('ledger.check_unsettled'))
    if operations.present(db) and db.execute("""SELECT 1 FROM desk_activity
            WHERE worker=? AND (state IN ('running','queued') OR retry='dispatch')""",
            (operations.identity(tid),)).fetchone():
        raise ValueError(_local_text('ledger.check_unsettled_2'))


def unbind(db, number):
    import workflow
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    tid = get_task(db, number, include_archived=True)["thread"]
    if not tid:
        raise ValueError(_local_text('ledger.unbind_3'))
    if any(n == number for n, _ in workflow.reserved_paths(db)):
        raise ValueError(_local_text('ledger.unbind_4'))
    if not db.execute("SELECT 1 FROM task_links WHERE worker=? AND task<>? AND ended IS NULL",
                      (tid, number)).fetchone():
        check_unsettled(db, tid)
    _remember_member(db, tid)
    import relay
    relay.release(db,number,tid)
    import gitdesk
    gitdesk.suspend(db,_local_text('ledger.unbind'),number)
    db.execute("UPDATE task_links SET ended=CURRENT_TIMESTAMP WHERE task=? AND ended IS NULL",(number,))
    db.execute("UPDATE workers SET revision=revision+1 WHERE id=?", (tid,))
    db.execute("UPDATE tasks SET updated=CURRENT_TIMESTAMP,revision=revision+1 WHERE id=?", (number,))
    event(db, number, _local_text('ledger.unbind_2'))


def archive(db, number, restore=False):
    task = get_task(db, number, include_archived=True)
    if task["state"] != "done" or bool(task["archived"]) != restore:
        raise ValueError(_local_text('ledger.archive'))
    db.execute("""UPDATE tasks SET archived=?,updated=CURRENT_TIMESTAMP,
                  revision=revision+1 WHERE id=?""", (int(not restore), number))
    event(db, number, _local_text('ledger.archive_2') if restore else _local_text('ledger.archive_3'))


WORKER_OPS = {"pin": ("pinned", 1), "unpin": ("pinned", 0),
              "resolve-thread": ("resolved", 1), "reopen-thread": ("resolved", 0)}


def _check_worker_id(db, tid):
    check_root(db)
    if (not isinstance(tid, str) or not THREAD_ID.fullmatch(tid)
            or tid.lower() == (meta(db, "coordinator") or "").lower()):
        raise ValueError(_local_text('ledger.check_worker_id'))


def _linked_worker(db, tid):
    _check_worker_id(db, tid)
    row = db.execute("SELECT * FROM workers WHERE id=? AND id IN (" + _membership(db) + ")",
                     (tid,)).fetchone()
    if (not row or was_deleted(db, tid) or former_coordinator(db, tid)
            or tid.lower() == (pending_coordinator(db) or "").lower()):
        raise ValueError(_local_text('ledger.linked_worker'))
    return row


def worker(db, tid, verified):
    row = _linked_worker(db, tid)
    if not verified or tid not in verified:
        raise ValueError(_local_text('ledger.worker'))
    return row


def _check_cleanup(db):
    if not db.in_transaction or not meta(db, "coordinator"):
        raise ValueError(_local_text('ledger.check_cleanup'))
    if os.getenv("CODEX_THREAD_ID"):
        require_lead(db)


def scrub_deleted(db, tid):
    """Forget a confirmed deletion, including detached descendants. Safe to replay."""
    _check_cleanup(db)
    _check_worker_id(db, tid)
    import relay
    relay.forget(db,tid,True)
    if db.execute("SELECT 1 FROM task_links WHERE worker=? COLLATE NOCASE AND ended IS NULL",
                  (tid,)).fetchone():
        raise ValueError(_local_text('ledger.scrub_deleted_2'))
    # Leave the current worker of a reassigned task and its independent records intact.
    unregister(db, tid)
    db.execute("DELETE FROM task_links WHERE worker=? COLLATE NOCASE", (tid,))
    db.execute("DELETE FROM workers WHERE id=? COLLATE NOCASE", (tid,))
    db.execute("UPDATE events SET detail='{}'\n                  WHERE task IS NOT NULL AND (detail=? COLLATE NOCASE OR detail LIKE ?)".format(_local_text('ledger.scrub_deleted').replace("'", "''")),
               ("bind " + tid, "bind " + tid + " %"))
    put(db, _deleted_key(tid), "1")


def detach_worker(db, tid, revision, *, deleted=False):
    """Detach all current tasks. Only pass deleted after confirmed native deletion.

    The caller owns the write transaction and validates the panel owner, including
    project actions launched without CODEX_THREAD_ID. Missing native metadata alone
    never implies deletion. Return the affected task numbers in display order.
    """
    _check_cleanup(db)
    row = _linked_worker(db, tid)
    if type(revision) is not int or row["revision"] != revision or type(deleted) is not bool:
        raise ValueError(_local_text('ledger.detach_worker_3'))
    check_unsettled(db, tid)
    numbers = [r["task"] for r in db.execute(
        "SELECT task FROM task_links WHERE worker=? AND ended IS NULL ORDER BY task", (tid,))]
    db.execute("""UPDATE tasks SET revision=revision+1, updated=CURRENT_TIMESTAMP,
                  state=CASE WHEN archived OR state='done' THEN state ELSE 'queued' END
                  WHERE id IN (SELECT task FROM task_links WHERE worker=? AND ended IS NULL)""", (tid,))
    db.execute("UPDATE task_links SET ended=CURRENT_TIMESTAMP WHERE worker=? AND ended IS NULL", (tid,))
    if deleted:
        scrub_deleted(db, tid)
        detail = _local_text('ledger.detach_worker')
    else:
        import relay
        relay.forget(db,tid,False)
        unregister(db, tid)
        db.execute("UPDATE workers SET pinned=0,resolved=0,revision=revision+1 WHERE id=?", (tid,))
        detail = _local_text('ledger.detach_worker_2')
    import gitdesk
    for number in numbers:
        gitdesk.suspend(db,_local_text('ledger.detach_worker_4'),number)
        event(db, number, detail)
    return numbers


def edit_worker(db, tid, verified, op, revision):
    row = worker(db, tid, verified)
    if row["revision"] != revision:
        raise ValueError(_local_text('ledger.edit_worker'))
    if op=="resolve-thread":
        import thread_pair
        thread_pair.revoke(db,tid)
        import gitdesk
        for number, in db.execute("SELECT task FROM task_links WHERE worker=? AND ended IS NULL",(tid,)):
            gitdesk.suspend(db,_local_text('ledger.edit_worker_2'),number)
    field, value = WORKER_OPS[op]
    db.execute(f"UPDATE workers SET {field}=?,revision=revision+1 WHERE id=?", (value, tid))


def seal_lead(db):
    """Older cached CLIs used INSERT OR REPLACE to take over by knowing the owner ID."""
    db.execute("CREATE TRIGGER IF NOT EXISTS desk_no_legacy_takeover\n        BEFORE INSERT ON desk_meta WHEN NEW.name='coordinator' AND EXISTS\n        (SELECT 1 FROM desk_meta WHERE name='coordinator' AND value IS NOT NEW.value)\n        BEGIN SELECT RAISE(ABORT, '{}'); END".format(_local_text('ledger.seal_lead').replace("'", "''")))


def former_coordinator(db, tid):
    """Never expose former main conversations as assignable workers."""
    return meta(db, "former-lead/" + hashlib.sha256(tid.lower().encode("ascii")).hexdigest()) is not None


def pending_coordinator(db):
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_lead_review'").fetchone():
        row = db.execute("SELECT target FROM desk_lead_review WHERE singleton=1").fetchone()
        return row[0] if row else None


def lead_here(db, previous=None, verified=None):
    # Registration only. An ID and directory membership do not confer authority.
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    check_root(db)
    thread = actor()
    old = meta(db, "coordinator")
    if previous is not None or old is not None and old != thread:
        raise ValueError(_local_text('ledger.lead_here'))
    if db.execute("SELECT 1 FROM workers WHERE id=? COLLATE NOCASE", (thread,)).fetchone():
        raise ValueError(_local_text('ledger.lead_here_2'))
    seal_lead(db)
    if old is None:
        put(db, "coordinator", thread)


def attach(db, number, filename):
    import library_fs
    import library_store
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    get_task(db, number)
    # Traverse the original path without following links. Verify the opened
    # object and its name again before saving any preview or version history.
    rel = Path(filename).absolute().relative_to(Path.cwd())
    entry = library_fs.stat_entry(db, 0, str(rel))
    if entry["folder"]:
        raise ValueError(_local_text('ledger.attach'))
    library_store.attach(db, number, rel, entry["stamp"])
    event(db, number, "attach " + str(rel))
