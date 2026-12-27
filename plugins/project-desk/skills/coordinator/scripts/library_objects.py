"""Immutable local content with one reference per saved version.

Files get private random names, never user names. Publish the index only after
the bytes are durable. An unconfirmed commit cannot authorize deletion.
"""
from contextlib import contextmanager
import codecs
import errno
import hashlib
import os
from collections import OrderedDict
import threading
import re
import secrets
import shutil
import sqlite3
import stat

from desk_catalog import native as message

BLOCK = 256 * 1024
IMAGE_PREVIEW = 4 * 1024 * 1024
INVALID = message("storage.invalid")
SPACE = message("storage.space")
_DIR = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
_KEY = re.compile("[a-f0-9]{64}")
_checked = OrderedDict()
_lock = threading.Lock()


def reserve(disk):
    return min(64 * 1024 * 1024, disk.total // 100)


def capacity(size):
    """Reserve working room for SQLite and the OS. Recheck during long writes."""
    import ledger
    disk = shutil.disk_usage(ledger.FOLDER)
    if size < 0 or disk.free - reserve(disk) < size:
        raise ValueError(SPACE)


def error(exc):
    if (isinstance(exc, OSError) and exc.errno in (errno.ENOSPC, errno.EDQUOT)
            or isinstance(exc, sqlite3.Error) and "disk is full" in str(exc).lower()):
        return ValueError(SPACE)
    return ValueError(INVALID)


def _identity(info):
    return info.st_dev, info.st_ino


def _stamp(info):
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
            or info.st_mode & 0o077):
        raise ValueError(INVALID)
    return (*_identity(info), info.st_size, info.st_mtime_ns, info.st_ctime_ns)


@contextmanager
def directory(create=False):
    import ledger
    base = os.open(ledger.FOLDER, _DIR)
    try:
        if create:
            try:
                os.mkdir("storage", 0o700, dir_fd=base)
                os.fsync(base)
            except FileExistsError:
                pass
        fd = os.open("storage", _DIR, dir_fd=base)
        try:
            info = os.fstat(fd)
            if (info.st_uid != os.getuid() or info.st_mode & 0o077 or
                    info.st_dev != os.fstat(base).st_dev):
                raise ValueError(INVALID)
            yield fd
            if (_identity(os.fstat(base)) != _identity(ledger.FOLDER.lstat()) or
                    _identity(info) != _identity(os.stat("storage", dir_fd=base, follow_symlinks=False))):
                raise ValueError(INVALID)
        finally:
            os.close(fd)
    finally:
        os.close(base)


def chunks(stream, size):
    while size:
        part = stream.read(min(BLOCK, size))
        if not part or len(part) > min(size, BLOCK):
            raise ValueError(message("library_batch.receive"))
        yield part
        size -= len(part)


class Scan:
    """Check the entire stream, including boundaries and non-previewable data."""
    def __init__(self):
        self.decoder = codecs.getincrementaldecoder("utf-8-sig")()
        self.screen = codecs.getincrementaldecoder("utf-8")("replace")
        self.tail = ""

    def add(self, part):
        import intake
        if self.decoder:
            try:
                text = self.decoder.decode(part, final=not part)
                if re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", text):
                    self.decoder = None
            except UnicodeDecodeError:
                self.decoder = None
        # Binary data can still contain readable credentials. Collapse long
        # whitespace runs so an assignment spanning many blocks is checked.
        # Also inspect readable labels in NUL-padded and UTF-16 data.
        sample = self.tail + self.screen.decode(part, final=not part).replace("\0", "")
        if any(k in sample for k in ("=", ":", "-", "_", " ", "\n", "\t", "\r")) or not sample.isascii():
            if intake.sensitive_text(sample):
                raise ValueError(message("library.document_3"))
        # Preserve an unfinished header and long assignment whitespace
        # without retaining an entire line of an arbitrary file.
        self.tail = re.sub(r"\s+", " ", sample)[-256:]
        if re.search(r"-----BEGIN [^-\n]*\Z", sample, re.I) and "-----BEGIN " not in self.tail.upper():
            self.tail = "-----BEGIN " + self.tail


def _stat(fd, name):
    return _stamp(os.stat(name, dir_fd=fd, follow_symlinks=False))


class File:
    def __init__(self, owner, name, *, existing=False):
        self.owner = owner
        self.name = name
        self.stamp = None
        self.existing = existing
        self.claimed = existing

    def verify(self):
        with directory() as fd:
            if _identity(os.fstat(fd)) != self.owner or _stat(fd, self.name) != self.stamp:
                raise ValueError(INVALID)

    def discard(self):
        if self.existing:
            # A rolled-back reference never owns the preexisting file.
            return
        try:
            with directory() as fd:
                if (_identity(os.fstat(fd)) == self.owner and
                        _stat(fd, self.name)[:2] == self.stamp[:2]):
                    os.unlink(self.name, dir_fd=fd)
        except (OSError, ValueError):
            # A moved or replaced entry is not ours to remove.
            pass


@contextmanager
def stage(parts, size, *, expected=None):
    """Copy once. A failed upload owns no database row and no published name."""
    if type(size) is not int or not 0 <= size < 2**63:
        raise ValueError(INVALID)
    obj = None
    try:
        try:
            capacity(size)
            with directory(True) as folder:
                name = secrets.token_hex(32)
                flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
                handle = os.open(name, flags, 0o600, dir_fd=folder)
                obj = File(_identity(os.fstat(folder)), name)
                obj.stamp = _stamp(os.fstat(handle))
                digest, scan, remaining = hashlib.sha256(), Scan(), size
                with os.fdopen(handle, "wb") as output:
                    for part in parts:
                        if not part or len(part) > min(BLOCK, remaining):
                            raise ValueError(INVALID)
                        if (size - remaining) % (8 * 1024 * 1024) == 0:
                            capacity(remaining)
                        digest.update(part)
                        if expected is None:
                            scan.add(part)
                        if output.write(part) != len(part):
                            raise ValueError(INVALID)
                        remaining -= len(part)
                    obj.digest = digest.hexdigest()
                    if remaining or expected is not None and expected != obj.digest:
                        raise ValueError(INVALID)
                    if expected is None:
                        scan.add(b"")
                    obj.text = scan.decoder is not None
                    obj.size = size
                    output.flush()
                    os.fsync(handle)
                    obj.stamp = _stamp(os.fstat(handle))
                    if obj.stamp[2] != size or _stat(folder, name) != obj.stamp:
                        raise ValueError(INVALID)
                os.fsync(folder)
        except OSError as exc:
            raise error(exc) from None
        yield obj
    finally:
        if obj and obj.stamp and not obj.claimed:
            obj.discard()


def _valid(name, digest, size):
    if (not isinstance(name, str) or not _KEY.fullmatch(name) or not isinstance(digest, str)
            or not _KEY.fullmatch(digest) or type(size) is not int or size < 0):
        raise ValueError(INVALID)


def inspect(name, digest, size):
    """Return an existing verified object, or None only for proven data loss.

    An inaccessible directory, link, identity change, or I/O failure is not
    evidence that an otherwise healthy board needs emergency recovery.
    """
    _valid(name, digest, size)
    try:
        with directory() as folder:
            before = _stat(folder, name)
            if before[2] != size:
                return None
            handle = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
            with os.fdopen(handle, "rb") as stream:
                if _stamp(os.fstat(handle)) != before:
                    raise ValueError(INVALID)
                h = hashlib.sha256()
                for part in chunks(stream, size):
                    h.update(part)
                if _stamp(os.fstat(handle)) != before or _stat(folder, name) != before:
                    raise ValueError(INVALID)
                if h.hexdigest() != digest:
                    return None
            result = File(_identity(os.fstat(folder)), name, existing=True)
            result.stamp = before
            return result
    except FileNotFoundError:
        return None


@contextmanager
def opened(name, digest, size, *, fresh=False):
    """Validate bytes before returning them, including during backup and reuse."""
    _valid(name, digest, size)
    try:
        with directory() as folder:
            stamp = _stat(folder, name)
            if stamp[2] != size:
                raise ValueError(INVALID)
            fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder)
            with os.fdopen(fd, "rb") as stream:
                if _stamp(os.fstat(fd)) != stamp:
                    raise ValueError(INVALID)
                key = (_identity(os.fstat(folder)), name, digest, stamp)
                with _lock:
                    known = not fresh and key in _checked
                if not known:
                    h = hashlib.sha256()
                    for part in chunks(stream, size):
                        h.update(part)
                    if h.hexdigest() != digest or stream.read(1) or _stamp(os.fstat(fd)) != stamp:
                        raise ValueError(INVALID)
                    stream.seek(0)
                    # Cache identities only. Replacing or editing a file invalidates the entry.
                    with _lock:
                        _checked[key] = True
                        if len(_checked)>128:
                            _checked.popitem(last=False)
                yield stream
                if _stamp(os.fstat(fd)) != stamp or _stat(folder, name) != stamp:
                    raise ValueError(INVALID)
    except OSError as exc:
        raise error(exc) from None


class Connection(sqlite3.Connection):
    """The caller still owns the SQLite transaction, including explicit rollback."""
    pending_files = None

    def _finish(self, discard):
        pending, self.pending_files = self.pending_files, None
        if discard:
            for obj in pending or ():
                obj.discard()

    def commit(self):
        if self.pending_files:
            try:
                for obj in self.pending_files:
                    obj.verify()
            except Exception:
                self.rollback()
                raise
        try:
            super().commit()
        except sqlite3.Error:
            if self.in_transaction:
                self.rollback()
            else:
                self._finish(False)
            raise
        self._finish(False)

    def rollback(self):
        active = self.in_transaction
        super().rollback()
        self._finish(active)

    def close(self):
        if self.pending_files:
            self.rollback()
        super().close()

    def __exit__(self, exc, value, traceback):
        if not self.pending_files:
            return super().__exit__(exc, value, traceback)
        if exc is None:
            self.commit()
        else:
            self.rollback()


def present(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_objects'").fetchone()


def has_retained(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_retained_objects'").fetchone()


def footprint(db):
    """Measure file lengths on demand. Never open unknown files or traverse links."""
    indexed, held = present(db), has_retained(db)
    expected = db.execute("SELECT count(*) FROM desk_objects").fetchone()[0] if indexed else 0
    total = retained = other = matched = unindexed = 0
    partial = False
    folder = None
    try:
        with directory() as folder, os.scandir(folder) as entries:
            before = os.fstat(folder)
            for entry in entries:
                try:
                    info = entry.stat(follow_symlinks=False)
                except OSError:
                    partial = True
                    continue
                if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1
                        or info.st_dev != before.st_dev):
                    partial = True
                    continue
                total += info.st_size
                if _KEY.fullmatch(entry.name) and info.st_uid == os.getuid() and not info.st_mode & 0o077:
                    key = (entry.name, info.st_size)
                    if indexed and db.execute("SELECT 1 FROM desk_objects WHERE name=? AND size=?", key).fetchone():
                        matched += 1
                        continue
                    if held and db.execute("SELECT 1 FROM desk_retained_objects WHERE name=? AND size=?", key).fetchone():
                        retained += info.st_size
                        continue
                other += info.st_size
                unindexed += 1
            after = os.fstat(folder)
            partial |= (before.st_mtime_ns, before.st_ctime_ns) != (after.st_mtime_ns, after.st_ctime_ns)
    except FileNotFoundError:
        if folder is not None:
            raise ValueError(INVALID) from None
    return dict(storageBytes=total, retainedBytes=retained, unindexedBytes=other, unindexedCount=unindexed,
                storageIncomplete=partial, indexMismatch=matched != expected)


def _reuse(db, obj):
    """Recheck a local restore candidate only after a new import has passed its own checks."""
    if has_retained(db):
        row = db.execute("SELECT name FROM desk_retained_objects WHERE digest=? AND size=?",
                         (obj.digest, obj.size)).fetchone()
        if row:
            saved = inspect(row[0], obj.digest, obj.size)
            db.execute("DELETE FROM desk_retained_objects WHERE digest=?", (obj.digest,))
            if saved:
                return saved
    return obj


@contextmanager
def atomic(db):
    """Keep version metadata atomic even if a caller handles an error and commits."""
    if not db.in_transaction or not isinstance(db, Connection):
        raise ValueError(INVALID)
    start = len(db.pending_files or ())
    db.execute("SAVEPOINT desk_content")
    try:
        yield
        db.execute("RELEASE desk_content")
    except BaseException:
        if db.in_transaction:
            db.execute("ROLLBACK TO desk_content")
            db.execute("RELEASE desk_content")
            if db.pending_files:
                for obj in db.pending_files[start:]:
                    obj.discard()
                del db.pending_files[start:]
        raise


def ensure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS desk_objects(
        digest TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, size INTEGER NOT NULL, text INTEGER NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS desk_file_versions(
        kind TEXT NOT NULL CHECK(kind IN ('stored','attachment')), item INTEGER NOT NULL,
        version INTEGER NOT NULL, utc TEXT NOT NULL, digest TEXT NOT NULL REFERENCES desk_objects(digest),
        PRIMARY KEY(kind,item,version))""")
    db.execute("CREATE INDEX IF NOT EXISTS desk_file_digest ON desk_file_versions(digest)")


def record(db, obj, kind, item, version, utc):
    if not db.in_transaction or not isinstance(db, Connection) or obj.claimed:
        raise ValueError(INVALID)
    obj.verify()
    ensure(db)
    old = db.execute("SELECT name,size FROM desk_objects WHERE digest=?", (obj.digest,)).fetchone()
    if old:
        if old[1] != obj.size:
            raise ValueError(INVALID)
        with opened(old[0], obj.digest, obj.size, fresh=True):
            pass
    else:
        selected = _reuse(db, obj)
        db.execute("INSERT INTO desk_objects VALUES(?,?,?,?)", (obj.digest, selected.name, obj.size, int(obj.text)))
        if db.pending_files is None:
            db.pending_files = []
        db.pending_files.append(selected)
        selected.claimed = True
    db.execute("INSERT INTO desk_file_versions VALUES(?,?,?,?,?)", (kind, item, version, utc, obj.digest))
