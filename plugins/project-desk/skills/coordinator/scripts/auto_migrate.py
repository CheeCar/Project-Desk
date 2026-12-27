"""Coordinator startup conversion for supported SQLite boards only.

Hold the offline service gate while protecting the preimage and verifying
the uncommitted conversion. SQLite's rollback journal is the switch.
"""
from contextlib import closing, contextmanager
import fcntl
from itertools import zip_longest
import json
import os
from pathlib import Path
import sqlite3
import stat

import board_backup as backup
import compatibility
from desk_catalog import native as message
import ledger
import library_backup
import library_health
import library_objects
import threads

INVALID = message("migration.incomplete")
BUSY = message("migration.busy")
MARK = ledger.FOLDER / "conversion.pending"
JOURNAL = Path(str(ledger.DB)+"-journal")


def _require(ok):
    if not ok:
        raise ValueError(INVALID)


def _check(db):
    _require(db.execute("PRAGMA integrity_check(1)").fetchone()[0]=="ok")
    _require(not db.execute("PRAGMA foreign_key_check").fetchone())
    _require(not db.execute("""SELECT 1 FROM sqlite_master WHERE type IN ('trigger','view')
                 OR upper(sql) LIKE 'CREATE VIRTUAL TABLE%'""").fetchone())


def _files(db):
    result = {"indexMismatch":False}
    entries = library_health._catalog(db,result)
    _require(not result["indexMismatch"] and not library_objects.has_retained(db))
    _require(not library_backup._has(db,"desk_backup_chunks"))
    for name,(digest,size,_) in entries.items():
        _require(library_objects.inspect(name,digest,size) is not None)
    return sum(row[1] for row in entries.values())


def _tables(db):
    return {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def _same(a,b,sql):
    for left,right in zip_longest(a.execute(sql),b.execute(sql)):
        _require(left is not None and right is not None and tuple(left)==tuple(right))


def _compare(db, saved, converted=False):
    tables = _tables(db)
    _require(_tables(saved) == (tables - ({"workers","task_links"} if converted else set()))
             | ({"desk_backup_chunks"} if library_backup._has(saved,"desk_backup_chunks") else set()))
    special = {"tasks","events","desk_meta","workers","task_links"} if converted else set()
    for name in tables-special:
        quoted = '"' + name.replace('"','""') + '"'
        _same(db,saved,'SELECT * FROM '+quoted+' NOT INDEXED')


def _verify(db, saved, verified, path):
    _check(db)
    _compare(db,saved,True)
    ledger.check_root(db)
    ledger.require_lead(db)
    ledger.require_active(db)
    _require(ledger.meta(db,"migration-backup")==path.name)
    _same(db,saved,"""SELECT name,value FROM desk_meta
            WHERE name NOT IN ('schema','root','migration-backup') ORDER BY name""")
    legacy = ledger.meta(saved,"schema") is None
    columns = "id,title,acceptance,state,note,updated" + ("" if legacy else ",archived,revision")
    _same(db,saved,"SELECT "+columns+" FROM tasks ORDER BY id")
    if legacy:
        _require(not db.execute("SELECT 1 FROM tasks WHERE archived!=0 OR revision!=0").fetchone())
    _require(not db.execute("SELECT 1 FROM tasks WHERE thread IS NOT NULL OR label IS NOT NULL").fetchone())
    count = saved.execute("SELECT count(*) FROM events").fetchone()[0]
    _same(db,saved,"SELECT rowid,* FROM events ORDER BY rowid LIMIT "+str(count))
    skipped = []
    links = []
    workers = {}
    for row in saved.execute("SELECT * FROM tasks WHERE thread IS NOT NULL ORDER BY id"):
        tid = row["thread"]
        if (legacy or row["archived"] or not isinstance(tid,str) or tid==ledger.actor()
                or not ledger.THREAD_ID.fullmatch(tid) or tid not in verified or ledger.was_deleted(saved,tid)):
            skipped.append((row["id"],compatibility._SKIPPED))
        else:
            links.append((row["id"],tid,row["updated"],None))
            workers.setdefault(tid,verified[tid] or row["label"] or message("ledger.upgrade_4"))
    _require(skipped==[tuple(r) for r in db.execute(
        "SELECT task,detail FROM events ORDER BY rowid LIMIT -1 OFFSET ?",(count,))])
    _require(links==[tuple(r) for r in db.execute(
        "SELECT task,worker,started,ended FROM task_links ORDER BY task")])
    _require(ledger.member_ids(db)==set(workers))
    _require(sorted((k,v,0,0,0) for k,v in workers.items())==[tuple(r) for r in db.execute(
        "SELECT id,label,pinned,resolved,revision FROM workers ORDER BY id")])
    _files(db)


@contextmanager
def _lock():
    with os.fdopen(os.open(ledger.FOLDER/"panel.lock",os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK,0o600),"r+") as lock:
        info=os.fstat(lock.fileno())
        _require(stat.S_ISREG(info.st_mode) and info.st_nlink==1 and info.st_uid==os.getuid()
                 and os.path.samestat(info,(ledger.FOLDER/"panel.lock").lstat()))
        try:
            fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError(BUSY) from None
        yield


def _pending(identity):
    if not os.path.lexists(MARK):
        return None
    stamp=backup._stamp(MARK)
    _require(stamp[2]<=4096 and not MARK.lstat().st_mode & 0o077)
    with os.fdopen(os.open(MARK,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as f:
        _require(os.path.samestat(os.fstat(f.fileno()),MARK.lstat()))
        data=json.loads(f.read(4097))
    _require(isinstance(data,dict) and data.get("board")==list(identity)
             and data.get("root")==str(Path.cwd()) and data.get("owner")==ledger.actor()
             and isinstance(data.get("file"),str) and compatibility._MIGRATION.fullmatch(data["file"]))
    path=ledger.FOLDER/data["file"]
    _require(backup._stamp(path)==tuple(data["stamp"]) and backup._digest(path)==data["digest"])
    _require(not path.lstat().st_mode & 0o077 and backup._stamp(MARK)==stamp)
    with backup._connect(path,True) as saved:
        _check(saved)
        compatibility._legacy_owner(saved)
        library_backup.verify(saved)
    return path,stamp


def _protect(db, identity, legacy):
    prior=_pending(identity)
    if prior:
        return prior
    path=ledger.migration_path(legacy,True)
    ledger.backup_board(path)
    with backup._connect(path) as saved:
        _check(saved)
        _compare(db,saved)
        library_backup.pack(saved)
        library_backup.verify(saved)
    data=dict(file=path.name,digest=backup._digest(path,True),stamp=backup._stamp(path),
              root=str(Path.cwd()),owner=ledger.actor(),board=identity)
    # Publish the complete receipt without overwriting unknown files.
    import tempfile
    with tempfile.NamedTemporaryFile(dir=ledger.FOLDER,mode="w",delete=False) as tmp:
        json.dump(data,tmp)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.link(tmp.name,MARK)
    os.unlink(tmp.name)
    backup._sync_folder(ledger.FOLDER)
    return _pending(identity)


def _finish(stamp):
    if backup._stamp(MARK)==stamp:
        MARK.unlink()
        backup._sync_folder(ledger.FOLDER)


def _migrate(identity, version):
    with _lock(), closing(ledger.connect(upgrade=True)) as db:
        _require(compatibility._identity()==identity)
        _require(not any(os.path.lexists(str(ledger.DB)+suffix) for suffix in ("-journal","-wal","-shm")))
        db.execute("PRAGMA synchronous=FULL")
        db.execute("BEGIN IMMEDIATE")
        try:
            _require(compatibility._legacy_owner(db)==version)
            _require(db.execute("PRAGMA journal_mode").fetchone()[0]=="delete")
            _check(db)
            info=compatibility._legacy(db,version,retry=True)
            _require(info["canUpgrade"])
            members=threads.project_threads(owner=ledger.actor())
            _require(members and ledger.actor() in members)
            size=ledger.DB.stat().st_size
            budget=max(1024*1024,size*3)
            storage=_files(db)
            library_objects.capacity(budget+(0 if os.path.lexists(MARK) else storage))
            legacy=version=="v0.2"
            path,stamp=_protect(db,identity,legacy)
            with backup._connect(path,True) as saved:
                _compare(db,saved)
                verified=threads.project_threads(owner=ledger.actor())
                _require(verified and ledger.actor() in verified and verified.keys()==members.keys()
                         and getattr(verified,"account_project",None)==getattr(members,"account_project",None))
                _require(compatibility._identity()==identity)
                ledger._convert(db,verified,legacy,path)
                _verify(db,saved,verified,path)
            _require(_pending(identity)==(path,stamp) and compatibility._identity()==identity)
            db.commit()
        except BaseException:
            db.rollback()
            raise
        _finish(stamp)


def startup():
    """Only for a new Coordinator service. Never invoked by read or status commands."""
    if not os.getenv("CODEX_THREAD_ID"):
        return
    try:
        identity=compatibility._identity()
        if not identity:
            return
        # Probe without rolling a journal forward or creating WAL sidecars.
        with backup._connect(ledger.DB,True) as db:
            schema=ledger.meta(db,"schema")
            ledger.require_lead(db)
            if schema==ledger.SCHEMA and not os.path.lexists(MARK):
                ledger.check_root(db)
                return
            _require(schema in (None,"3",ledger.SCHEMA))
            _require(ledger.meta(db,"root") in (None,str(Path.cwd())))
        _require(all(p.lstat().st_uid==os.getuid() and not p.lstat().st_mode & 0o022
                     for p in (ledger.FOLDER,ledger.DB)))
        _require(not any(os.path.lexists(str(ledger.DB)+s) for s in ("-wal","-shm")))
        if os.path.lexists(JOURNAL):
            # Only this conversion's verified preimage permits automatic
            # rollback. The recovery helper rehearses on an isolated copy.
            _require(_pending(identity))
            compatibility.recover_journal()
        _require(identity==compatibility._identity())
        with backup._connect(ledger.DB,True) as db:
            if ledger.meta(db,"schema")==ledger.SCHEMA:
                ledger.check_root(db)
                ledger.require_lead(db)
                if os.path.lexists(MARK):
                    path,stamp=_pending(identity)
                    _require(ledger.meta(db,"migration-backup")==path.name)
                    _finish(stamp)
                return
        plan=compatibility.preview(retry=True)
        _require(plan["state"]=="upgrade" and plan["canUpgrade"])
        _migrate(identity,plan["version"])
    except (OSError,sqlite3.Error,TypeError,KeyError,OverflowError,RecursionError):
        raise ValueError(INVALID) from None
