"""Read-only local Context folders. Only link changes write to the caller's ledger."""
from desk_catalog import native as _local_text
from contextlib import contextmanager
import ctypes
from datetime import datetime, timezone
from functools import lru_cache
import hashlib
import json
import math
import os
from pathlib import Path
import stat
import struct
import sys
import time
from typing import NamedTuple
import unicodedata

import intake
import ledger

MAX_BYTES = 4 * 1024 * 1024
MAX_ITEMS, MAX_SCAN, MAX_DEPTH, MAX_SECONDS = 500, 5000, 8, 1.0
_DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_SKIP = {"node_modules", "__pycache__", "bower_components", "vendor", "venv", "site-packages",
         "pods", "deriveddata", "authorized_keys", "known_hosts", "keychains", "keystores",
         "$recycle.bin", "system volume information", "lost+found"}
_PRIVATE = (".kdb", ".kdbx", ".keychain", ".keychain-db", ".jks", ".gpg", ".pgp", ".ovpn")
_SYSTEM = {"applications", "bin", "boot", "cores", "dev", "etc", "library", "network", "opt",
           "private", "proc", "root", "run", "sbin", "sys", "system", "usr", "var"}
_UNAVAILABLE = _local_text('library_fs.labels')


class _Root(NamedTuple):
    id: int
    path: Path
    external: bool
    identity: str


def _key(s):
    return unicodedata.normalize("NFC", s).casefold()


def _part(name):
    key = unicodedata.normalize("NFKC", name).casefold()
    if (not key or key != key.strip() or key.startswith((".", "~"))
            or any(c in key for c in "/\\:") or key in _SKIP or key.endswith(_PRIVATE)
            or any(unicodedata.category(c) in {"Cc", "Cs", "Cf"} for c in key)
            or intake.sensitive_name(key)):
        raise ValueError(_local_text('library_fs.part'))


def _parts(path):
    if not isinstance(path, str) or not 0 < len(path) <= 4096:
        raise ValueError(_local_text('library_fs.parts'))
    parts = path.split("/")
    for part in parts:
        _part(part)
    return parts


def _location(path, picked):
    if not isinstance(path, str) or not path or len(path) > 4096 or type(picked) is not bool:
        raise ValueError(_local_text('library_fs.location'))
    here = Path.cwd()
    absolute = path.startswith("/")
    parts = path.removesuffix("/").removeprefix("/").split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ValueError(_local_text('library_fs.location_2'))
    target = (Path("/") if absolute else here).joinpath(*parts)
    outside = not target.is_relative_to(here)
    if outside and not picked:
        raise ValueError(_local_text('library_fs.location_3'))
    if len(str(target)) > 4096:
        raise ValueError(_local_text('library_fs.location_4'))
    anchor = os.path.commonpath([here, target])
    for part in target.relative_to(anchor).parts:
        _part(part)
    home = Path.home()
    parents = {_key(str(p)) for p in (here, *here.parents, home, *home.parents)}
    if (_key(str(target)) in parents or any(_key(p.name) == "chat" and
            (_key(p.parent.name) == "codex" or _key(str(p.parent)) == _key(str(here.parent)))
            for p in (target, *target.parents))):
        raise ValueError(_local_text('library_fs.location_5'))
    head = _key(target.parts[1])
    if outside and (len(target.parts) <= 2 or head in _SYSTEM or
                    (head in {"users", "home", "volumes"} and len(target.parts) <= 3) or
                    (head in {"users", "home"} and _key(target.parts[3]) == "library") or
                    _key(str(home / "Library")) in {_key(str(p)) for p in (target, *target.parents)}):
        raise ValueError(_local_text('library_fs.location_6'))
    return target, outside


def _uid(info):
    return f"{info.st_dev}/{info.st_ino}/{getattr(info, 'st_birthtime', '')}"


@lru_cache(maxsize=1)
def _volume_reader():
    read = ctypes.CDLL(None).fgetattrlist
    read.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_size_t, ctypes.c_ulong]
    read.restype = ctypes.c_int
    return read


def _volume_uuid(fd):
    """Read ATTR_VOL_UUID from the open directory. Never resolve a display path."""
    if sys.platform != "darwin":
        return None
    # attrlist, ATTR_CMN_RETURNED_ATTRS and ATTR_VOL_INFO | ATTR_VOL_UUID.
    query = struct.pack("=HHIIIII", 5, 0, 0x80000000, 0x80040000, 0, 0, 0)
    result = ctypes.create_string_buffer(40)
    try:
        if _volume_reader()(fd, query, result, len(result), 0):
            return None
    except (OSError, AttributeError):
        return None
    size, common, volume, *rest = struct.unpack_from("=6I", result)
    raw = result.raw[24:]
    if (size != 40 or common != 0x80000000 or volume not in (0x40000, 0x80040000)
            or any(rest) or not any(raw)):
        return None
    return raw.hex()


def _identity(fd, root):
    """Retain the legacy identity unless a local, same-volume link is verifiable."""
    info = os.fstat(fd)
    uid = _uid(info)
    birth = getattr(info, "st_birthtime", None)
    if root.external or not root.id or not info.st_ino or not birth or not math.isfinite(birth) or birth <= 0:
        return uid
    volume = _volume_uuid(fd)
    if (not isinstance(volume, str) or len(volume) != 32
            or any(c not in "0123456789abcdef" for c in volume) or not int(volume, 16)):
        return uid
    # Bind the proof to the original absolute path as well as the volume.
    path = hashlib.sha256(os.fsencode(root.path)).hexdigest()
    return f"{uid}/v1/{volume}/{path}"


def _matches(fd, root, info):
    if root.identity.count("/") == 2:
        return root.identity == _uid(info)
    if root.external or not root.id:
        return False
    device, _, stable = root.identity.partition("/")
    current = _identity(fd, root)
    return (device.isascii() and device.isdecimal() and len(device) <= 20 and device == str(int(device))
            and current.count("/") == 5 and stable == current.partition("/")[2])


def _visible(info):
    if getattr(info, "st_flags", 0) & getattr(stat, "UF_HIDDEN", 0):
        raise ValueError(_local_text('library_fs.visible'))


def _folder(fd):
    info = os.fstat(fd)
    _visible(info)
    try:
        os.stat(ledger.FOLDER.name, dir_fd=fd, follow_symlinks=False)
    except FileNotFoundError:
        return info
    raise ValueError(_local_text('library_fs.folder'))


@contextmanager
def _errors():
    try:
        yield
    except (OSError, OverflowError, UnicodeError):
        raise ValueError(_UNAVAILABLE) from None


@contextmanager
def _walk(root, parts):
    """Start at the actual working directory. Never resolve user-supplied symlinks."""
    here = Path.cwd()
    anchor = Path(os.path.commonpath([here, root.path]))
    fd = os.open(".", _DIR)
    try:
        device = os.fstat(fd).st_dev
        for part in [".."] * len(here.relative_to(anchor).parts) + list(root.path.relative_to(anchor).parts):
            child = os.open(part, _DIR, dir_fd=fd)
            os.close(fd)
            fd = child
            if part != "..":
                entry = _folder(fd)
                if not root.external and entry.st_dev != device:
                    raise ValueError(_local_text('library_fs.walk_2'))
        top = os.fstat(fd)
        if root.identity and not _matches(fd, root, top):
            raise ValueError(_local_text('library_fs.walk'))
        for part in parts:
            child = os.open(part, _DIR, dir_fd=fd)
            os.close(fd)
            fd = child
            if _folder(fd).st_dev != top.st_dev:
                raise ValueError(_local_text('library_fs.walk_2'))
        yield fd
    finally:
        os.close(fd)


@contextmanager
def _directory(root, parts=()):
    # A descriptor pins an inode during traversal. Check its current location
    # again before releasing any results in case an ancestor was moved.
    with _errors(), _walk(root, parts) as fd:
        identity = _uid(os.fstat(fd))
        yield fd
        with _walk(root, parts) as current:
            if _uid(os.fstat(current)) != identity:
                raise ValueError(_local_text('library_fs.directory'))


def _table(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_library_roots'").fetchone()


def _stored(row):
    path = Path(row["path"])
    identity = row["identity"] if str(path) == row["path"] else ""
    return _Root(row["id"], path, bool(row["external"]), identity)


def _unique(db, root):
    """A remount must not make two links claim the same location or directory."""
    parts = root.identity.split("/")
    name = _key(str(root.path))
    for path, uid in db.execute("SELECT path,identity FROM desk_library_roots WHERE id<>?", (root.id,)):
        if not isinstance(path, str) or not isinstance(uid, str) or name == _key(path):
            return False
        other = uid.split("/")
        if parts[:3] == other[:3] or (len(parts) == len(other) == 6 and parts[1:5] == other[1:5]):
            return False
    return True


def _lookup(db, number):
    ledger.check_root(db)
    if type(number) is not int or not 0 <= number < 2**63:
        raise ValueError(_local_text('library_fs.lookup_2'))
    if number == 0:
        return _Root(0, Path.cwd(), False, _uid(os.stat(".")))
    if _table(db):
        row = db.execute("SELECT * FROM desk_library_roots WHERE id=?", (number,)).fetchone()
        if row:
            return _stored(row)
    raise ValueError(_local_text('library_fs.lookup'))


def _validate(root, db):
    if root.id:
        path, outside = _location(str(root.path), root.external)
        if root.path != path or outside != root.external or not isinstance(root.identity, str) or not root.identity:
            raise ValueError(_local_text('library_fs.validate'))
        if not _unique(db, root):
            raise ValueError(_local_text('library_fs.validate'))


def _public(root):
    return dict(id=root.id, name=root.path.name, path=str(root.path), external=root.external, online=True)


@contextmanager
def recovery(db, number):
    """Pin the original location. Only a changed device number can be repaired."""
    old = _lookup(db, number)
    if not old.id:
        raise ValueError(_UNAVAILABLE)
    _validate(old, db)
    if old.external:
        base, parts = old._replace(identity=""), []
    else:
        base = _lookup(db, 0)
        parts = _parts(str(old.path.relative_to(base.path)))
    with _directory(base, parts) as fd:
        info = os.fstat(fd)
        uid = _identity(fd, old)
        birth = getattr(info, "st_birthtime", None)
        if not isinstance(old.identity, str):
            raise ValueError(_UNAVAILABLE)
        device, sep, suffix = old.identity.partition("/")
        if (not sep or not device.isascii() or not device.isdecimal() or int(device) == info.st_dev
                or not info.st_ino or not birth or not math.isfinite(birth) or birth <= 0
                or suffix != _uid(info).partition("/")[2]):
            raise ValueError(_UNAVAILABLE)
        if not _unique(db, old._replace(identity=uid)):
            raise ValueError(_UNAVAILABLE)
        yield old, uid, info.st_ctime_ns, "/".join(parts)
        if _identity(fd, old) != uid or os.fstat(fd).st_ctime_ns != info.st_ctime_ns:
            raise ValueError(_UNAVAILABLE)


@contextmanager
def via_project(db, req):
    if "via" not in req:
        yield
        return
    with recovery(db, req["via"]) as (old, _, _, relative):
        path = req.get("path")
        if (old.external or req.get("root") != 0 or req.get("kind") != "local" or
                not isinstance(path, str) or not (path == relative or path.startswith(relative + "/"))):
            raise ValueError(_UNAVAILABLE)
        yield


def roots(db):
    result = [_public(_lookup(db, 0))]
    if _table(db):
        for row in db.execute("SELECT * FROM desk_library_roots ORDER BY id"):
            root = _stored(row)
            entry = _public(root)
            try:
                _validate(root, db)
                with _directory(root):
                    pass
            except ValueError:
                entry["online"] = False
                if not root.external:
                    try:
                        with recovery(db, root.id) as (_, _, _, relative):
                            entry["relative"] = relative
                    except ValueError:
                        entry.pop("relative", None)
            result.append(entry)
    return result


def link(db, path, *, picked=False):
    ledger.check_root(db)
    target, external = _location(path, picked)
    root = _Root(-1, target, external, "")
    with _directory(root) as fd:
        uid = _identity(fd, root)
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    db.execute("""CREATE TABLE IF NOT EXISTS desk_library_roots(
        id INTEGER PRIMARY KEY AUTOINCREMENT, path TEXT NOT NULL UNIQUE,
        identity TEXT NOT NULL UNIQUE, external INTEGER NOT NULL CHECK(external IN (0,1)))""")
    if not _unique(db, root._replace(identity=uid)):
        raise ValueError(_local_text('library_fs.link'))
    number = db.execute("INSERT INTO desk_library_roots(path,identity,external) VALUES (?,?,?)",
                        (str(target), uid, int(external))).lastrowid
    return _public(_Root(number, target, external, uid))


def establish_volumes(db, owner):
    """Upgrade exact legacy matches only at an authorized, active server startup."""
    if (sys.platform != "darwin" or not owner or os.getenv("CODEX_THREAD_ID") != owner
            or not _table(db) or ledger.project_state(db) != "active"):
        return
    if not db.execute("""SELECT 1 FROM desk_library_roots WHERE external=0
                        AND identity NOT LIKE '%/v1/%' LIMIT 1""").fetchone():
        return
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    ledger.check_root(db)
    ledger.require_lead(db)
    if ledger.project_state(db) != "active":
        return
    changed = False
    for row in db.execute("SELECT * FROM desk_library_roots WHERE external=0").fetchall():
        root = _stored(row)
        if not isinstance(root.identity, str) or root.identity.count("/") != 2:
            continue
        try:
            _validate(root, db)
            with _directory(root) as fd:
                enriched = _identity(fd, root)
            if enriched != root.identity and _unique(db, root._replace(identity=enriched)):
                changed |= bool(db.execute("""UPDATE desk_library_roots SET identity=?
                    WHERE id=? AND path=? AND identity=? AND external=0""",
                    (enriched, root.id, str(root.path), root.identity)).rowcount)
        except ValueError:
            # Offline originals must remain available for a manual check.
            continue
    if changed:
        ledger.put(db, "library-generation", str(time.time_ns()))


def unlink(db, id):
    root = _lookup(db, id)
    if not root.id:
        raise ValueError(_local_text('library_fs.unlink'))
    db.execute("DELETE FROM desk_library_roots WHERE id=?", (root.id,))


def _stamp(root, path, info):
    _visible(info)
    if not stat.S_ISDIR(info.st_mode) and (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
        raise ValueError(_local_text('library_fs.stamp'))
    fields = [root.id, root.identity, path, _uid(info), info.st_size, info.st_mtime_ns, info.st_ctime_ns]
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()


def _item(root, fd, path):
    name = path.rsplit("/", 1)[-1]
    _part(name)
    info = os.stat(name, dir_fd=fd, follow_symlinks=False)
    stamp = _stamp(root, path, info)
    folder = stat.S_ISDIR(info.st_mode)
    if info.st_dev != os.fstat(fd).st_dev:
        raise ValueError(_local_text('library_fs.item'))
    if folder:
        child = os.open(name, _DIR, dir_fd=fd)
        try:
            if _uid(_folder(child)) != _uid(info):
                raise ValueError(_local_text('library_fs.item_2'))
        finally:
            os.close(child)
    return dict(path=path, name=name, folder=folder, size=0 if folder else info.st_size, stamp=stamp,
                utc=datetime.fromtimestamp(info.st_mtime, timezone.utc).strftime("%Y-%m-%d %H:%M:%S"))


def stat_entry(db, root, path):
    selected = _lookup(db, root)
    _validate(selected, db)
    parts = _parts(path)
    with _directory(selected, parts[:-1]) as fd:
        return _item(selected, fd, path)


@contextmanager
def open_file(db, root, path, stamp):
    selected = _lookup(db, root)
    _validate(selected, db)
    parts = _parts(path)
    with _directory(selected, parts[:-1]) as fd:
        item = _item(selected, fd, path)
        if item["folder"] or stamp != item["stamp"]:
            raise ValueError(_local_text('library_fs.read'))
        target = os.open(parts[-1], os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=fd)
        with os.fdopen(target, "rb") as stream:
            if _stamp(selected, path, os.fstat(target)) != stamp:
                raise ValueError(_local_text('library_fs.read_3'))
            yield stream, item["size"]
            if (_stamp(selected, path, os.fstat(target)) != stamp
                    or _item(selected, fd, path)["stamp"] != stamp):
                raise ValueError(_local_text('library_fs.read_3'))


def read(db, root, path, stamp):
    """Bounded compatibility reader for instructions and model-facing callers."""
    with open_file(db, root, path, stamp) as (stream, size):
        if size > MAX_BYTES:
            raise ValueError(_local_text('library_fs.read_2'))
        payload = stream.read(size + 1)
        if len(payload) != size:
            raise ValueError(_local_text('library_fs.read_3'))
        return payload


def browse(db, root, path="", *, query=""):
    selected = _lookup(db, root)
    _validate(selected, db)
    start = [] if path == "" else _parts(path)
    if not isinstance(query, str) or len(query) > 256:
        raise ValueError(_local_text('library_fs.browse'))
    needle = _key(query.strip())
    deadline = time.monotonic() + MAX_SECONDS
    items = []
    scanned = skipped = 0
    truncated = False

    def scan(parts, depth):
        nonlocal scanned, skipped, truncated
        with _directory(selected, parts) as fd, os.scandir(fd) as entries:
            for entry in entries:
                if scanned >= MAX_SCAN or len(items) >= MAX_ITEMS or time.monotonic() >= deadline:
                    truncated = True
                    return
                scanned += 1
                relative = "/".join(parts + [entry.name])
                position = len(items)
                try:
                    if len(relative) > 4096:
                        raise ValueError(_local_text('library_fs.scan'))
                    item = _item(selected, fd, relative)
                    if not needle or needle in _key(entry.name):
                        items.append(item)
                    if needle and item["folder"]:
                        if depth >= MAX_DEPTH:
                            truncated = True
                        else:
                            scan(parts + [entry.name], depth + 1)
                except (OSError, ValueError, OverflowError):
                    del items[position:]
                    skipped += 1

    scan(start, 1)
    items.sort(key=lambda item: (not item["folder"], _key(item["path"]), item["path"]))
    return dict(items=items, skipped=skipped, truncated=truncated)
