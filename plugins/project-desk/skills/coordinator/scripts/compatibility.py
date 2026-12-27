"""Read-only board preflight and explicit offline recovery of legacy SQLite journals."""
from desk_catalog import combine, native as _local_text
from contextlib import closing
import fcntl
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import tempfile

import ledger
import threads


_TARGET = combine(_local_text('compatibility.labels_4'), ledger.SCHEMA)
_BACKUPS = {"v0.2": "before-0.3.sqlite3", "v0.3.0": "before-0.3.1.sqlite3"}
_MIGRATION = re.compile(r"before-0\.3(?:\.1)?(?:-retry-(?:[1-9][0-9]{0,2}|1000))?\.sqlite3")
_SKIPPED = _local_text('compatibility.labels')
_UNSAFE = _local_text('compatibility.labels_2')
_INVALID = _local_text('compatibility.labels_3')


def _result(state, version, summary):
    return dict(state=state, version=version, target=_TARGET, canUpgrade=state == "upgrade",
                summary=summary, keep=[], skip=[], risks=[], backup="", recovery="",
                counts=dict(tasks=0, archived=0, links=0, threads=0, unlinked=0, skipped=0,
                            files=0, decisions=0, rules=0, memory=0, ended=0))


def _identity():
    """A missing file is not interchangeable with a dangling link or a denied read."""
    try:
        folder = ledger.FOLDER.lstat()
        if not stat.S_ISDIR(folder.st_mode):
            raise ValueError(_UNSAFE)
        entry = ledger.DB.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1:
        raise ValueError(_UNSAFE)
    return (folder.st_dev, folder.st_ino, entry.st_dev, entry.st_ino)


def _base_counts(db, counts, archived):
    def count(table, where=""):
        return db.execute(f"SELECT count(*) FROM {table} {where}").fetchone()[0]

    tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    if not {"project","tasks","events","attachments","desk_meta"} <= tables or count("project") != 1:
        raise ValueError(_INVALID)
    counts.update(tasks=count("tasks"), archived=count("tasks", "WHERE archived=1") if archived else 0,
                  decisions=count("events", "WHERE task IS NULL"), files=count("attachments"),
                  rules=count("desk_rules") if "desk_rules" in tables else 0,
                  memory=count("desk_memory_notes") if "desk_memory_notes" in tables else 0)
    if "desk_library" in tables:
        counts["files"] += count("desk_library", "WHERE folder=0")
    if "desk_materials" in tables:
        counts["files"] += count("desk_materials")
    return tables


def _scope(result):
    c = result["counts"]
    result["keep"].extend([
        _local_text('compatibility.scope_2').format(c['tasks'], c['archived'], c['decisions']),
        _local_text('compatibility.scope_3').format(c['files'], c['rules'], c['memory']),
        _local_text('compatibility.scope_4').format(c['links'], c['threads'], c['unlinked'])])
    if c["skipped"]:
        result["skip"].append(_local_text('compatibility.scope_5').format(c['skipped']))
    if c["ended"]:
        result["skip"].append(_local_text('compatibility.scope_6').format(c['ended']))
    result["skip"].append(_local_text('compatibility.scope'))
    return result


def report(db):
    """The panel supplies its already authenticated local connection; this path never launches Codex."""
    try:
        if not _identity() or Path(db.execute("PRAGMA database_list").fetchone()[2]) != ledger.DB.absolute():
            raise ValueError(_UNSAFE)
        ledger.check_root(db)
        if os.getenv("CODEX_THREAD_ID"):
            ledger.require_lead(db)
        result = _result("current", _TARGET, _local_text('compatibility.report'))
        c = result["counts"]
        _base_counts(db, c, True)
        c["links"], c["threads"] = db.execute(
            "SELECT count(*), count(DISTINCT worker) FROM task_links WHERE ended IS NULL").fetchone()
        # Legacy preflight counts describe task links. Report additional workers
        # separately without changing the meaning of a pre/post-upgrade comparison.
        independent = len(ledger.member_ids(db)) - c["threads"]
        if independent < 0:
            raise ValueError(_INVALID)
        c["unlinked"] = c["tasks"] - c["links"]
        c["ended"] = db.execute("SELECT count(*) FROM task_links WHERE ended IS NOT NULL").fetchone()[0]
        c["skipped"] = db.execute(
            "SELECT count(*) FROM events WHERE task IS NOT NULL AND detail=?", (_SKIPPED,)).fetchone()[0]
        result["risks"].append(_local_text('compatibility.report_2'))
        # Boards upgraded before v1.0 lack a receipt. Once present, never
        # silently substitute an older file for the successful attempt.
        receipt = ledger.meta(db, "migration-backup")
        names = _BACKUPS.values() if receipt is None else (receipt,)
        for name in names:
            if not isinstance(name, str) or not _MIGRATION.fullmatch(name):
                result["risks"].append(_local_text('compatibility.report_6'))
                continue
            path = ledger.FOLDER / name
            try:
                entry = path.lstat()
            except FileNotFoundError:
                if receipt:
                    result["risks"].append(_local_text('compatibility.report_9'))
                continue
            if not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1 or entry.st_uid != os.getuid():
                result["risks"].append(_local_text('compatibility.report_7'))
            elif not result["backup"]:
                result["backup"] = str(path)
            else:
                result["risks"].append(_local_text('compatibility.report_8'))
        result["recovery"] = (_local_text('compatibility.report_3')
                              if result["backup"] else _local_text('compatibility.report_4'))
        _scope(result)
        if independent:
            result["keep"].append(_local_text('compatibility.report_5').format(independent))
        return result
    except (sqlite3.Error, OSError, TypeError, IndexError):
        raise ValueError(_INVALID) from None


def _legacy(db, version, retry=False):
    # Match ledger.upgrade: v0.2 has no recorded root and cannot retain any old links.
    old = version == "v0.2"
    result = _result("upgrade", version, _local_text('compatibility.legacy_2'))
    c = result["counts"]
    tables = _base_counts(db, c, not old)
    if tables & {"workers", "task_links", "desk_members"} or db.execute(
            "SELECT 1 FROM sqlite_master WHERE type IN ('trigger','view')").fetchone():
        raise ValueError(_INVALID)
    expected = {"id","title","acceptance","state","note","updated","thread","label"}
    if not old:
        expected.update(("archived","revision"))
    if {row[1] for row in db.execute("PRAGMA table_info(tasks)")} != expected:
        raise ValueError(_INVALID)
    # A recovery rehearsal operates on a verified, rolled-back copy. Looking
    # up the owner by opening the original could trigger its hot journal.
    ledger.require_lead(db)
    owner = ledger.actor()
    try:
        verified = threads.project_threads(owner=owner)
    except (OSError, ValueError, RuntimeError, TypeError):
        raise ValueError(_local_text('compatibility.legacy_9')) from None
    if not verified or owner not in verified:
        raise ValueError(_local_text('compatibility.legacy_3'))
    if old:
        result["risks"].append(_local_text('compatibility.legacy_4'))
    else:
        result["risks"].append(_local_text('compatibility.legacy_5'))
    workers = set()
    sql = "SELECT thread," + ("0" if old else "archived") + ",updated FROM tasks WHERE thread IS NOT NULL"
    for tid, archived, updated in db.execute(sql):
        if old or archived or tid == owner or not isinstance(tid, str) or tid not in verified or not threads.THREAD_ID.fullmatch(tid):
            c["skipped"] += 1
        else:
            if not updated or ledger.was_deleted(db, tid):
                raise ValueError(_INVALID)
            workers.add(tid)
            c["links"] += 1
    c["threads"] = len(workers)
    c["unlinked"] = c["tasks"] - c["links"]
    backup = ledger.migration_path(old, retry)
    result["backup"] = str(backup)
    result["recovery"] = _local_text('compatibility.legacy')
    blockers = []
    if os.path.lexists(backup):
        blockers.append(_local_text('compatibility.legacy_6'))
    if ledger.project_state(db) != "active":
        blockers.append(_local_text('compatibility.legacy_7'))
    if not all(p.stat().st_mode & 0o222 and os.access(p, os.W_OK) for p in (ledger.DB, ledger.FOLDER)):
        blockers.append(_local_text('compatibility.legacy_8'))
    if blockers:
        result.update(state="blocked", canUpgrade=False, summary=_local_text('compatibility.legacy_10'))
        result["risks"].extend(blockers)
    return _scope(result)


def _journal_files():
    folder = ledger.FOLDER.lstat()
    if (not _identity() or folder.st_uid != os.getuid() or folder.st_mode & 0o022
            or any(os.path.lexists(str(ledger.DB)+ext) for ext in ("-wal", "-shm"))):
        raise ValueError(_UNSAFE)
    stamps = []
    for path in (ledger.DB, Path(str(ledger.DB)+"-journal")):
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
            raise ValueError(_UNSAFE)
        stamps.append((info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns))
    return stamps


def _legacy_owner(db, interrupted=False):
    ledger.require_lead(db)
    ledger.require_active(db)
    schema, root = ledger.meta(db, "schema"), ledger.meta(db, "root")
    # v0.2 records the current directory just before its format marker.
    # The rollback rehearsal must still recover the original, rootless form.
    if schema is None and (root is None or (interrupted and root == str(Path.cwd()))):
        return "v0.2"
    if schema == "3" and root == str(Path.cwd()):
        return "v0.3.0"
    if interrupted and schema == ledger.SCHEMA and root == str(Path.cwd()):
        # The final marker can spill to disk before commit. Only consider
        # this case with a known migration receipt. The isolated rollback
        # still has to produce a genuine old board, never a current one.
        receipt = ledger.meta(db, "migration-backup")
        if isinstance(receipt, str) and _MIGRATION.fullmatch(receipt):
            return "v0.3.0" if receipt.startswith("before-0.3.1") else "v0.2"
    raise ValueError(_local_text('compatibility.legacy_owner'))


def _rollback(path, version, rehearse):
    # Opening the database normally can itself roll back a hot journal. Only
    # reach the real database after the isolated copy has passed all checks.
    uri = path.absolute().as_uri()+"?mode=rw"
    with closing(sqlite3.connect(uri, uri=True, timeout=0)) as db:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("BEGIN EXCLUSIVE")
        if (version != _legacy_owner(db) or db.execute("PRAGMA journal_mode").fetchone()[0] != "delete"
                or db.execute("PRAGMA integrity_check(1)").fetchone()[0] != "ok"
                or db.execute("PRAGMA foreign_key_check").fetchone()):
            raise ValueError(_INVALID)
        if rehearse and not _legacy(db, version, retry=True)["canUpgrade"]:
            raise ValueError(_INVALID)
        if os.path.lexists(str(path)+"-journal"):
            # A crash before any dirty pages spill can leave a zero-header
            # journal. Let SQLite finalize it in a rollback, never unlink it.
            value = db.execute("PRAGMA user_version").fetchone()[0]
            db.execute(f"PRAGMA user_version={value}")
        db.rollback()
    if os.path.lexists(str(path)+"-journal"):
        raise ValueError(_local_text('compatibility.rollback'))


def recover_journal():
    """Explicit offline operation only. Do not start an upgrade or replace a board."""
    try:
        stamps = _journal_files()
        # immutable prevents SQLite touching any sidecar before authority checks.
        with closing(sqlite3.connect(ledger.DB.absolute().as_uri()+"?mode=ro&immutable=1", uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            version = _legacy_owner(db, interrupted=True)
        flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK
        with os.fdopen(os.open(ledger.FOLDER/"panel.lock", flags, 0o600), "r+") as lock:
            info = os.fstat(lock.fileno())
            if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
                raise ValueError(_UNSAFE)
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            with tempfile.TemporaryDirectory(dir=ledger.FOLDER, prefix=".check-journal-") as tmp:
                staged = Path(tmp)/ledger.DB.name
                for stamp, suffix in zip(stamps, ("", "-journal")):
                    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
                    with os.fdopen(os.open(str(ledger.DB)+suffix, flags), "rb") as src:
                        opened = os.fstat(src.fileno())
                        if (opened.st_dev, opened.st_ino) != stamp[:2]:
                            raise ValueError(_UNSAFE)
                        head = src.read(20)
                        if not suffix:
                            if head[:16] != b"SQLite format 3\0" or head[18:] != b"\x01\x01":
                                raise ValueError(_INVALID)
                        elif stamp[2]:
                            magic = bytes.fromhex("d9d505f920a163d7")
                            if head[:8] not in (magic, bytes(8)) or stamp[2] < 512:
                                raise ValueError(_INVALID)
                            src.seek(-8, os.SEEK_END)
                            if src.read(8) == magic:  # never follow a multi-database journal
                                raise ValueError(_INVALID)
                        src.seek(0)
                        with open(str(staged)+suffix, "xb") as out:
                            shutil.copyfileobj(src, out)
                _rollback(staged, version, True)
            if stamps != _journal_files() or not os.path.samestat(info, (ledger.FOLDER/"panel.lock").lstat()):
                raise ValueError(_local_text('compatibility.recover_journal_4'))
            _rollback(ledger.DB, version, False)
        return dict(state="recovered", version=version,
                    summary=_local_text('compatibility.recover_journal'))
    except BlockingIOError:
        raise ValueError(_local_text('compatibility.recover_journal_2')) from None
    except (OSError, sqlite3.Error, TypeError, IndexError):
        raise ValueError(_local_text('compatibility.recover_journal_3')) from None


def preview(*, retry=False):
    """CLI only. No initialization, migration, temporary snapshot or sidecar is created."""
    try:
        identity = _identity()
        if not identity:
            return _result("empty", _local_text('compatibility.preview'), _local_text('compatibility.preview_2'))
        # Project Desk uses rollback journals. Avoid touching WAL files and interrupted writes.
        if any(os.path.lexists(str(ledger.DB) + suffix) for suffix in ("-wal","-shm")):
            raise ValueError(_local_text('compatibility.preview_3'))
        if os.path.lexists(str(ledger.DB)+"-journal"):
            raise ValueError(_local_text('compatibility.preview_4'))
        # Even a read-only SQLite connection can create missing WAL sidecars.
        # Check both file format bytes before SQLite opens a checkpointed WAL database.
        with os.fdopen(os.open(ledger.DB, os.O_RDONLY | os.O_NOFOLLOW), "rb") as stream:
            info = os.fstat(stream.fileno())
            header = stream.read(20)
            if (info.st_dev, info.st_ino) != identity[-2:] or header[:16] != b"SQLite format 3\0":
                raise ValueError(_INVALID)
            if header[18:] != b"\x01\x01":
                raise ValueError(_local_text('compatibility.preview_5'))
        with closing(sqlite3.connect(ledger.DB.absolute().as_uri()+"?mode=ro", uri=True, timeout=2)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA temp_store=MEMORY")
            db.execute("BEGIN")
            ledger.require_lead(db)
            schema, root = ledger.meta(db,"schema"), ledger.meta(db,"root")
            if not ((schema is None and root is None) or
                    (schema in ("3", ledger.SCHEMA) and root == str(Path.cwd()))):
                raise ValueError(_local_text('compatibility.preview_6'))
            if db.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok" or db.execute(
                    "PRAGMA foreign_key_check").fetchone() is not None:
                raise ValueError(_INVALID)
            result = report(db) if schema == ledger.SCHEMA else _legacy(db, "v0.2" if schema is None else "v0.3.0", retry)
            if _identity() != identity:
                raise ValueError(_local_text('compatibility.preview_7'))
            return result
    except (sqlite3.Error, OSError, TypeError, IndexError):
        raise ValueError(_INVALID) from None
