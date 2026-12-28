"""Project-local, self-contained SQLite snapshots and gated recovery.

Snapshots have no user-specified path. The content digest in the name detects
damage, not authorship. Keep the entire state directory private to its owner.
"""
from desk_catalog import native as _local_text
from contextlib import closing, contextmanager, ExitStack
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import stat
import tempfile
import time
from types import SimpleNamespace

import branch_chat
import compatibility
import gitdesk
import lead_handoff
import ledger
import lifecycle
import library_backup
import library_objects
import quiesce
import settings
import threads

# Keep compatible snapshots readable across plugin releases.
FORMAT_VERSION = "0.50.1"
READABLE_VERSIONS = frozenset((FORMAT_VERSION, "0.50.0", "0.49.2", "0.49.1", "0.49.0", "0.45.0", "0.40.0", "0.39.0", "0.37.2", "0.37.1", "0.37.0", "0.36.2", "0.36.1", "0.36.0", "0.35.1", "0.35.0", "0.34.0", "0.33.0", "0.32.0", "0.31.0", "0.30.0", "0.29.0", "0.28.1", "0.28.0", "0.27.0", "0.26.2", "0.26.1", "0.26.0", "0.25.0", "0.24.0", "0.23.0", "0.22.1", "0.22.0", "0.21.1", "0.21.0", "0.20.0", "0.19.0", "0.18.0", "0.17.0", "0.16.0", "0.15.0", "0.14.0", "0.13.1", "0.13.0", "0.12.1", "0.12.0", "0.11.5", "0.11.4", "0.11.3", "0.11.2", "0.11.1", "0.11.0", "0.10.7", "0.10.6", "0.10.5", "0.10.4", "0.10.3", "0.10.2", "0.10.1", "0.10.0", "1.0.0"))
STORE = ledger.FOLDER / "backups"
KEY = re.compile(r"(\d{8}T\d{12}Z)-(manual|upgrade|safety)-(\d+\.\d+\.\d+)-([0-9a-f]{64})")
INVALID = _local_text('board_backup.labels')
STALE = _local_text('board_backup.labels_2')
ERRORS = (OSError, sqlite3.Error, ValueError, TypeError, OverflowError)


def _directory(create=False):
    if not stat.S_ISDIR(ledger.FOLDER.lstat().st_mode):
        raise ValueError(INVALID)
    if create:
        STORE.mkdir(mode=0o700, exist_ok=True)
    if not os.path.lexists(STORE):
        return False
    s = STORE.lstat()
    if not stat.S_ISDIR(s.st_mode) or s.st_uid != os.getuid() or s.st_mode & 0o077:
        raise ValueError(_local_text('board_backup.directory'))
    return True


def _item(key):
    match = KEY.fullmatch(key) if isinstance(key, str) else None
    if not match:
        raise ValueError(INVALID)
    stamp, kind, version, _ = match.groups()
    utc = datetime.strptime(stamp, "%Y%m%dT%H%M%S%fZ").replace(tzinfo=timezone.utc)
    return dict(id=key, utc=utc.isoformat(), kind=kind, version=version, valid=False)


def _digest(path, sync=False):
    digest = hashlib.sha256()
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW), 'rb') as stream:
        if sync:
            os.fsync(stream.fileno())
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _sync_folder(folder):
    fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _stamp(path):
    s = path.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_nlink != 1 or s.st_uid != os.getuid():
        raise ValueError(INVALID)
    return (s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns)


def _check(db):
    ledger.check_root(db)
    ledger.require_lead(db)
    counts = _structure(db)
    ledger.member_ids(db)  # Verify the optional membership table before restoring.
    return counts


def _structure(db):
    if (ledger.meta(db, "schema") != ledger.SCHEMA or not ledger.meta(db, "root")
            or not ledger.THREAD_ID.fullmatch(ledger.meta(db, "coordinator") or "")):
        raise ValueError(INVALID)
    ledger.project_state(db)
    if (db.execute("PRAGMA journal_mode").fetchone()[0] != "delete"
            or db.execute("PRAGMA integrity_check(1)").fetchone()[0] != "ok"
            or db.execute("PRAGMA foreign_key_check").fetchone()
            or db.execute("""SELECT 1 FROM sqlite_master WHERE type='view' OR
                        (type='trigger' AND name!='desk_no_legacy_takeover')""").fetchone()):
        raise ValueError(INVALID)
    db.execute(ledger.TASKS + " LIMIT 0")
    return _counts(db)


def _counts(db):
    counts = {}
    compatibility._base_counts(db, counts, True)
    return dict(tasks=counts["tasks"], files=counts["files"])


@contextmanager
def _staging(folder):
    fd, name = tempfile.mkstemp(dir=folder, prefix=".stage-", suffix=".sqlite3")
    os.close(fd)
    path = Path(name)
    try:
        yield path
    finally:
        path.unlink(missing_ok=True)


@contextmanager
def _connect(path, readonly=False):
    uri = path.absolute().as_uri() + ("?mode=ro&immutable=1" if readonly else "?mode=rw")
    with closing(sqlite3.connect(uri, uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA foreign_keys=ON")
        yield db


@contextmanager
def _contents(key):
    item = _item(key)
    path = STORE / (key + ".sqlite3")
    if not _directory() or item["version"] not in READABLE_VERSIONS:
        raise ValueError(INVALID)
    stamp = _stamp(path)
    if path.lstat().st_mode & 0o077 or _digest(path) != key.rsplit("-", 1)[1]:
        raise ValueError(INVALID)
    with _connect(path, True) as saved:
        counts = _structure(saved)
        library_backup.verify(saved)
        if ledger.meta(saved, "root") != str(Path.cwd()):
            item.update(compatible=False, reason="project")
        else:
            ledger.member_ids(saved)
            if ledger.meta(saved, "coordinator") != ledger.actor():
                item.update(compatible=False, reason="coordinator")
            else:
                item.update(counts, compatible=True)
        item.update(valid=True, bytes=stamp[2])
        if _stamp(path) != stamp:
            raise ValueError(INVALID)
        yield saved, item


@contextmanager
def _snapshot(key):
    # Listing an intact but incompatible backup must never grant a preview.
    with _contents(key) as (saved, item):
        ledger.check_root(saved)
        ledger.require_lead(saved)
        yield saved, item


def _tenure(db):
    if ledger.meta(db, "previous-lead"):
        return ledger.meta(db, "coordinator-tenure") or "legacy"


def _receipt(path):
    if path.lstat().st_mode & 0o077:
        raise ValueError(INVALID)
    return list(_stamp(path))


def backup_due(db):
    """Only a confirmed manual or upgrade copy in this tenure clears the reminder."""
    tenure = _tenure(db)
    if not tenure:
        return False
    try:
        receipt = json.loads(ledger.meta(db, "protected-backup") or "{}")
        item = _item(receipt["id"])
        return not (receipt["tenure"] == tenure and receipt["owner"] == ledger.meta(db, "coordinator")
                    and item["kind"] in ("manual", "upgrade") and item["version"] in READABLE_VERSIONS
                    and _directory() and receipt["stamp"] == _receipt(STORE / (item["id"] + ".sqlite3")))
    except (KeyError, OSError, ValueError, TypeError, RecursionError):
        return True


def _confirm(db, identity, tenure, key, target):
    stamp = _receipt(target)
    if _digest(target) != key.rsplit("-", 1)[1]:
        raise ValueError(INVALID)
    own = not db.in_transaction
    if own:
        db.execute("BEGIN IMMEDIATE")
    try:
        ledger.check_root(db)
        ledger.require_lead(db)
        if (identity != lifecycle._board(db) or _tenure(db) != tenure
                or not _directory() or stamp != _receipt(target)):
            raise ValueError(STALE)
        ledger.put(db, "protected-backup", json.dumps(dict(id=key, tenure=tenure,
                   owner=ledger.actor(), stamp=stamp)))
        if own:
            db.commit()
    except Exception:
        if own:
            db.rollback()
        raise


def storage_bytes():
    if not _directory():
        return 0
    return sum(_stamp(p)[2] for p in STORE.iterdir() if
               (p.suffix==".sqlite3" and KEY.fullmatch(p.stem)) or
               re.fullmatch(r"damaged-[0-9a-f]{12}-[0-9a-f]{64}\.bin",p.name))


def _list_files(limit, inspect):
    if not _directory():
        return []
    items = []
    for p in sorted(STORE.glob("*.sqlite3"), reverse=True):
        if not KEY.fullmatch(p.stem):
            continue
        try:
            item = _item(p.stem)
        except ValueError:
            continue
        try:
            with inspect(p.stem) as (_, verified):
                items.append(verified)
        except ERRORS:
            item["valid"] = False
            item["reason"] = "version" if item["version"] not in READABLE_VERSIONS else "unverified"
            items.append(item)
        if limit and len(items) >= limit:
            break
    return items


def listing(limit=30, *, current=None):
    if current is None:
        if compatibility._identity():
            _no_journal(ledger.DB)
            try:
                with _connect(ledger.DB, True) as db:
                    return listing(limit, current=db)
            except sqlite3.DatabaseError:
                pass
        # During offline recovery, only the actor's own backups can be
        # verified. Never infer the current authority from a saved copy.
        return dict(items=_list_files(limit, _snapshot))
    ledger.check_root(current)
    ledger.require_lead(current)
    identity = lifecycle._board(current)
    items = _list_files(limit, _contents)
    ledger.require_lead(current)
    if lifecycle._board(current) != identity:
        raise ValueError(STALE)
    return dict(items=items, backupDue=backup_due(current))


def inventory(limit=30, *, current=None):
    return listing(limit, current=current)["items"]


def create(db, kind="manual", *, fallback=None):
    if kind not in ("manual", "upgrade", "safety"):
        raise ValueError(INVALID)
    identity = lifecycle._board(db)
    ledger.require_lead(db)
    ledger.check_root(db)
    _directory(True)
    with _staging(STORE) as temp:
        # An independent SQLite reader includes all committed pages, never a torn copy.
        with closing(ledger.connect()) as source, _connect(temp) as dest:
            if lifecycle._board(source) != identity:
                raise ValueError(STALE)
            library_objects.capacity(ledger.DB.stat().st_size)
            source.backup(dest)
            library_backup.pack(dest, fallback)
            counts = _check(dest)
            tenure = _tenure(dest)
            library_backup.verify(dest)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
        key = f"{stamp}-{kind}-{FORMAT_VERSION}-" + _digest(temp, True)
        item = _item(key)
        target = STORE / (key + ".sqlite3")
        if identity != compatibility._identity() or not _directory():
            raise ValueError(STALE)
        # Never overwrite any existing snapshot, even when two clocks agree.
        os.link(temp, target)
        temp.unlink()
        _sync_folder(STORE)
        if tenure and kind != "safety":
            _confirm(db, identity, tenure, key, target)
        item.update(counts, valid=True, compatible=True, bytes=_stamp(target)[2])
        return item


def _members(expected):
    owner = ledger.actor()
    with threads.connection(experimental=True) as send:
        project = branch_chat.project(send, SimpleNamespace(owner=owner))
        visible = set(threads._list(send, Path.cwd(), account_project=project))
        if owner not in visible:
            raise ValueError(_local_text('board_backup.members'))
        archived = set()
        if expected - visible:
            archived = set(threads._list(send, Path.cwd(), archived=True, account_project=project))
            if visible & archived:
                raise ValueError(_local_text('board_backup.members_2'))
    return visible, archived & expected


def _blockers(db, server):
    state = ledger.project_state(db)
    blockers = [] if state == "paused" else ["archived" if state == "archived" else "pause"]
    counts = quiesce.counts(db, ledger.actor())
    busy = counts["running"] or counts["queued"] or any(i["busy"] for i in gitdesk.read(db)["items"])
    checks = (("desk_activity", "retry='dispatch'"), ("desk_batch_items","state='starting'"),
              ("desk_schedule_runs", "status IN ('reserved','sent')"))
    for table, condition in checks:
        if settings._exists(db,table) and db.execute(f"SELECT 1 FROM {table} WHERE {condition} LIMIT 1").fetchone():
            busy = True
    if server:
        with server.chats.hub.lock:
            runs = list(server.chats.hub.by_id.values())
        busy = busy or any(v["active"] or v["pending"] for v in (run.summary() for run in runs))
        watcher = getattr(server.git, "worker", None)
        busy = busy or (watcher and watcher.is_alive())
        with server.chats.lock:
            busy = busy or bool(server.chats.sending)
        with server.sidechat.lock:
            run = server.sidechat.current
            busy = busy or (run and run.view()["state"] in ("starting", "running"))
    if busy:
        blockers.append("busy")
    if (lead_handoff.pending(db) or
            settings._exists(db, "desk_successors") and db.execute(
                "SELECT 1 FROM desk_successors WHERE state IN ('unknown','pending')").fetchone() or
            settings._exists(db, "desk_messages") and db.execute("""SELECT 1 FROM desk_messages m
                JOIN tasks t ON m.task=t.id WHERE m.kind='handoff' AND m.state IN ('pending','read')
                AND t.state!='done'""").fetchone()):
        blockers.append("handoff")
    return blockers


def _proof(plan, stamp, verified, archived):
    evidence = [plan, stamp, sorted(verified), sorted(archived), ledger.actor(), str(Path.cwd())]
    return hashlib.sha256(json.dumps(evidence, sort_keys=True).encode()).hexdigest()


def _plan(db, saved, item, server):
    import reconcile
    blockers = []
    stamp = None
    if db is not None:
        lifecycle._board(db)
        stamp = _stamp(ledger.DB)
        current = _check(db)
        blockers = _blockers(db, server)
        if library_backup.missing(db, saved):
            blockers.append("storage")
    else:
        current = None
        if os.path.lexists(ledger.DB):
            stamp = _stamp(ledger.DB)
    try:
        expected = ledger.member_ids(db) & ledger.member_ids(saved) if db is not None else set()
        verified, archived = _members(expected)
    except (ValueError, OSError, RuntimeError):
        verified, archived = set(), set()
        blockers.append("directory")
    name = settings._preferences(db if db is not None else saved)["name"]
    if not name.strip() or len(name.splitlines()) != 1:
        raise ValueError(INVALID)
    info = reconcile.plan(db, saved, verified, archived)
    plan = dict(item=item, current=current, blockers=blockers, confirm=name, **info)
    return plan, _proof(plan, stamp, verified, archived), verified, archived, stamp


def preview(db, key, server=None):
    with _snapshot(key) as (saved, item):
        plan, proof, _, _, _ = _plan(db, saved, item, server)
        return plan, proof


def _no_journal(path):
    if any(os.path.lexists(str(path) + end) for end in ("-wal", "-shm", "-journal")):
        raise ValueError(_local_text('board_backup.no_journal'))


def _preserve_damaged(stamp):
    _directory(True)
    if _stamp(ledger.DB) != stamp:
        raise ValueError(STALE)
    with _staging(STORE) as temp:
        with os.fdopen(os.open(ledger.DB, os.O_RDONLY | os.O_NOFOLLOW), "rb") as source, temp.open("wb") as out:
            shutil.copyfileobj(source, out)
        checksum = _digest(temp, True)
        if checksum != _digest(ledger.DB):
            raise ValueError(STALE)
        os.link(temp, STORE / ("damaged-" + secrets.token_hex(6) + "-" + checksum + ".bin"))
        temp.unlink()
        _sync_folder(STORE)


def _install(temp):
    # The old database and the staging file are on one filesystem. No partial
    # target is ever exposed. A separate safety snapshot survives this rename.
    os.replace(temp, ledger.DB)
    _sync_folder(ledger.FOLDER)


class RestoreNotInstalled(OSError):
    """The original directory entry is still in place."""


class RestoreUnconfirmed(RuntimeError):
    def __init__(self, installed, safety):
        self.installed = installed
        self.safety = safety
        status = (_local_text('board_backup.init')
                  if installed else _local_text('board_backup.init_2'))
        super().__init__(status + " " + _local_text('board_backup.init_3'))


def restore(db, key, proof, confirm, server=None):
    """An absent db is allowed only by the separate offline rescue command."""
    restored = {}
    with ExitStack() as stack:
        try:
            result = _restore(db,key,proof,confirm,server,stack,restored)
        except RestoreUnconfirmed:
            # A committed index may already reference these files.
            for obj in restored.values():
                obj.claimed = True
            raise
        for obj in restored.values():
            obj.claimed = True
        return result


def _restore(db, key, proof, confirm, server, stack, restored):
    import reconcile

    def prepare(saved, item, temp):
        if db is not None:
            db.execute("BEGIN IMMEDIATE")
        plan, expected, verified, archived, stamp = _plan(db, saved, item, server)
        if plan["blockers"] or expected != proof or confirm != plan["confirm"]:
            raise ValueError(STALE)
        with _connect(temp) as dest:
            library_objects.capacity(item["bytes"])
            saved.backup(dest)
            library_backup.unpack(dest, stack, restored, db)
            with dest:
                result = reconcile.reconcile(db, dest, verified, archived)
                if any(result[k] != plan[k] for k in ("kept", "detached")):
                    raise ValueError(STALE)
                ledger.seal_lead(dest)
                ledger.event(dest, None, _local_text('board_backup.prepare'))
            _check(dest)
            if ledger.project_state(dest) != "paused":
                raise ValueError(INVALID)
        _no_journal(temp)
        _digest(temp, True)
        safety = None
        if db is not None:
            safety = create(db, "safety", fallback=restored)
            # Upgrade to an exclusive lock only for the swap. Reject a change
            # in the gap between the two transactions, including replacement.
            db.rollback()
            db.execute("BEGIN EXCLUSIVE")
            lifecycle._board(db)
        elif stamp:
            _preserve_damaged(stamp)
        return dict(safety=safety, **result), stamp

    staged = None
    try:
        with _snapshot(key) as (saved, item), _staging(ledger.FOLDER) as temp:
            result, stamp = prepare(saved, item, temp)
            _no_journal(ledger.DB)
            if (_stamp(ledger.DB) if os.path.lexists(ledger.DB) else None) != stamp:
                raise ValueError(STALE)
            for obj in restored.values():
                obj.verify()
            staged = _stamp(temp)[:2]
            _install(temp)
            if _stamp(ledger.DB)[:2] != staged:
                raise ValueError(STALE)
        return result
    except Exception as exc:
        if staged is None:
            if isinstance(exc, (OSError, sqlite3.Error)):
                raise RestoreNotInstalled(_local_text('board_backup.restore_2')) from exc
            raise
        # A rename can have taken effect even when the call failed. Compare
        # file identities, not timestamps or contents. Never swap back here.
        try:
            current = _stamp(ledger.DB)[:2]
        except FileNotFoundError:
            current = None
        except ERRORS:
            raise RestoreUnconfirmed(None, result["safety"]) from exc
        if current == (stamp[:2] if stamp else None):
            raise RestoreNotInstalled(_local_text('board_backup.restore')) from exc
        raise RestoreUnconfirmed(staged if current == staged else None, result["safety"]) from exc


class Manager:
    def __init__(self):
        self.tickets = {}

    def process(self, db, server, req, editor):
        server.lifecycle._admin(db, server, editor)
        op = req["op"]
        if op == "backup-list" and set(req) == {"op"}:
            return dict(**listing(current=db), current=_counts(db), state=ledger.project_state(db))
        if op == "backup-create" and set(req) == {"op"}:
            return create(db)
        now = time.monotonic()
        self.tickets = {k:v for k,v in list(self.tickets.items())[-15:] if v[0] > now}
        if op == "backup-preview" and set(req) == {"op", "id"}:
            plan, proof = preview(db, req["id"], server)
            if not plan["blockers"]:
                ticket = secrets.token_urlsafe(24)
                self.tickets[ticket] = (now + 180, req["id"], proof)
                plan["ticket"] = ticket
            return plan
        if op != "backup-apply" or set(req) != {"op","ticket","confirm"} or not isinstance(req["ticket"],str):
            raise ValueError(_local_text('board_backup.process'))
        data = self.tickets.pop(req["ticket"], None)
        if not data:
            raise ValueError(_local_text('board_backup.process_2'))
        result = restore(db, data[1], data[2], req["confirm"], server)
        return result
