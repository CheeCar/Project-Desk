"""Portable, self-contained backup payloads. The active board has no chunk table."""
from contextlib import ExitStack
import hashlib

import library_objects as objects


def _has(db, table):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()


def manifest(db):
    """Derive the inventory from references. Refuse an incomplete storage index."""
    if not objects.present(db):
        if _has(db, "desk_file_versions"):
            raise ValueError(objects.INVALID)
        return []
    if (not _has(db, "desk_file_versions") or db.execute("""SELECT 1 FROM desk_file_versions v
            LEFT JOIN desk_objects o ON o.digest=v.digest
            LEFT JOIN desk_library l ON v.kind='stored' AND v.item=l.id
            LEFT JOIN attachments a ON v.kind='attachment' AND v.item=a.id
            WHERE o.digest IS NULL OR v.version<1 OR v.kind NOT IN ('stored','attachment')
            OR (v.kind='stored' AND (l.id IS NULL OR l.folder!=0 OR l.versions<v.version
                OR (v.version=l.versions AND l.size!=o.size)))
            OR (v.kind='attachment' AND a.id IS NULL) LIMIT 1""").fetchone()
            or db.execute("""SELECT 1 FROM desk_library l WHERE l.folder=0 AND
            (SELECT count(*) FROM desk_library_versions s WHERE s.item=l.id)
            +(SELECT count(*) FROM desk_file_versions v WHERE v.item=l.id AND v.kind='stored')
            !=l.versions LIMIT 1""").fetchone()):
        raise ValueError(objects.INVALID)
    rows = db.execute("""SELECT o.name,o.digest,o.size,count(v.item) FROM desk_objects o
        LEFT JOIN desk_file_versions v ON o.digest=v.digest GROUP BY o.digest""")
    result = []
    for name, digest, size, count in rows:
        objects._valid(name, digest, size)
        if not count:
            raise ValueError(objects.INVALID)
        result.append((name, digest, size))
    return result


def pack(db, fallback=None):
    """Keep the catalog and unique bytes in the same verified snapshot."""
    entries = manifest(db)
    if _has(db, "desk_backup_chunks"):
        raise ValueError(objects.INVALID)
    if objects.has_retained(db):
        # These local hints have no corresponding versions in this snapshot.
        db.execute("PRAGMA secure_delete=ON")
        db.execute("DROP TABLE desk_retained_objects")
    if not entries:
        return
    objects.capacity(sum(size for _, _, size in entries))
    with db:
        db.execute("BEGIN")
        db.execute("""CREATE TABLE desk_backup_chunks(digest TEXT,part INTEGER,body BLOB NOT NULL,
                      PRIMARY KEY(digest,part)) WITHOUT ROWID""")
        for name, digest, size in entries:
            with ExitStack() as stack:
                try:
                    stream = stack.enter_context(objects.opened(name, digest, size, fresh=True))
                except ValueError:
                    # A verified target can supply exactly the missing bytes of
                    # the pre-restore safety copy. Never substitute a different version.
                    if not fallback or digest not in fallback:
                        raise
                    stream = stack.enter_context(objects.opened(fallback[digest].name, digest, size))
                check = hashlib.sha256()
                for n, part in enumerate(objects.chunks(stream, size)):
                    check.update(part)
                    db.execute("INSERT INTO desk_backup_chunks VALUES(?,?,?)", (digest, n, part))
                if check.hexdigest() != digest:
                    raise ValueError(objects.INVALID)


def _parts(db, digest, size):
    remaining = size
    rows = db.execute("""SELECT part,length(body),substr(body,1,?) FROM desk_backup_chunks
                       WHERE digest=? ORDER BY part""", (objects.BLOCK, digest))
    for number, (index, length, part) in enumerate(rows):
        if (index != number or not isinstance(part, bytes) or length != len(part)
                or not 0 < length <= min(remaining, objects.BLOCK)):
            raise ValueError(objects.INVALID)
        remaining -= length
        yield part
    if remaining:
        raise ValueError(objects.INVALID)


def verify(db):
    if objects.has_retained(db):
        raise ValueError(objects.INVALID)
    entries = manifest(db)
    if not entries:
        if _has(db, "desk_backup_chunks"):
            raise ValueError(objects.INVALID)
        return
    if (not _has(db, "desk_backup_chunks") or db.execute("""SELECT 1 FROM desk_backup_chunks c
            LEFT JOIN desk_objects o ON o.digest=c.digest WHERE o.digest IS NULL LIMIT 1""").fetchone()):
        raise ValueError(objects.INVALID)
    for _, digest, size in entries:
        h = hashlib.sha256()
        for part in _parts(db, digest, size):
            h.update(part)
        if h.hexdigest() != digest:
            raise ValueError(objects.INVALID)


def missing(db, saved=None):
    """Can a complete safety backup be made, even with a verified fallback?"""
    if not objects.present(db):
        return False
    recoverable = {digest for _, digest, _ in manifest(saved)} if saved is not None else set()
    return any(digest not in recoverable and objects.inspect(name, digest, size) is None
               for name, digest, size in manifest(db))


def _local_files(current):
    if objects.present(current):
        yield from current.execute("SELECT name,digest,size FROM desk_objects")
    if objects.has_retained(current):
        yield from current.execute("SELECT name,digest,size FROM desk_retained_objects")


def _reuse(db, current, entries, restored):
    """Carry local candidates across swaps, even when restoring an inline-only board.

    Only the current project can supply locators. A directory entry or a name
    in a portable backup alone cannot authorize opening a local file.
    """
    if current is None:
        return
    wanted = {digest: size for _, digest, size in entries}
    created = False
    with db:
        for name, digest, size in _local_files(current):
            objects._valid(name, digest, size)
            if digest in wanted:
                if size != wanted[digest]:
                    raise ValueError(objects.INVALID)
                existing = objects.inspect(name, digest, size)
                if existing:
                    restored[digest] = existing
                continue
            if not created:
                db.execute("""CREATE TABLE desk_retained_objects(
                    digest TEXT PRIMARY KEY, name TEXT UNIQUE NOT NULL, size INTEGER NOT NULL)""")
                created = True
            db.execute("INSERT INTO desk_retained_objects VALUES(?,?,?)", (digest, name, size))


def unpack(db, stack, restored, current):
    """Stage new private files before publishing any metadata. Never repair in place."""
    entries = manifest(db)
    _reuse(db, current, entries, restored)
    if not entries:
        return
    objects.capacity(sum(size for _, digest, size in entries if digest not in restored))
    db.execute("PRAGMA secure_delete=OFF")
    with db:
        for _, digest, size in entries:
            obj = restored.get(digest)
            if obj is None:
                obj = stack.enter_context(objects.stage(_parts(db, digest, size), size, expected=digest))
            restored[digest] = obj
            db.execute("UPDATE desk_objects SET name=? WHERE digest=?", (obj.name, digest))
        db.execute("DROP TABLE desk_backup_chunks")
    # Return only the index to the live database, even after a large recovery.
    db.execute("VACUUM")
