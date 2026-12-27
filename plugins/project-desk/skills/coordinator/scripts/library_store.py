"""Virtual project files and immutable snapshots, in the board's own transaction."""
from desk_catalog import native as _local_text
from contextlib import contextmanager, ExitStack
from io import BytesIO
import unicodedata
import time

import intake
import ledger
import library_fs as fs
import library_objects as objects


def _integer(value, zero=False):
    if type(value) is not int or not (0 if zero else 1) <= value < 2**63:
        raise ValueError(_local_text('library_store.integer'))
    return value


def _name(name):
    if not isinstance(name, str) or not 1 <= len(name) <= 255:
        raise ValueError(_local_text('library_store.name'))
    fs._part(name)
    # Check compatibility forms too, including full-width separators and dots.
    key = unicodedata.normalize("NFKC", name).casefold()
    if (key.strip() != key or key.startswith((".", "~")) or key.endswith(".")
            or any(c in '/\\:*?"<>|' or unicodedata.category(c) in ("Cc", "Cs", "Cf") for c in key)
            or intake.sensitive_name(key)):
        raise ValueError(_local_text('library_store.name_2'))
    return key


@contextmanager
def _content(body):
    if isinstance(body, objects.File):
        yield body
    elif isinstance(body, bytes):
        with objects.stage(objects.chunks(BytesIO(body), len(body)), len(body)) as obj:
            yield obj
    else:
        raise ValueError(_local_text('library_store.content'))


def copy_local(stack, db, root, path, stamp):
    with fs.open_file(db, root, path, stamp) as (stream, size):
        obj = stack.enter_context(objects.stage(objects.chunks(stream, size), size))
    return obj


def _exists(db, table):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)).fetchone()


def _begin(db):
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    ledger.check_root(db)


def _ensure(db):
    # Never use executescript here: it would commit the caller's transaction.
    db.execute("""CREATE TABLE IF NOT EXISTS desk_library (
        id INTEGER PRIMARY KEY, parent INTEGER NOT NULL, name TEXT NOT NULL,
        normalized TEXT NOT NULL, folder INTEGER NOT NULL,
        size INTEGER NOT NULL, versions INTEGER NOT NULL,
        utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        revision INTEGER NOT NULL DEFAULT 0, trash INTEGER NOT NULL DEFAULT 0)""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS desk_library_names
                  ON desk_library(parent, normalized) WHERE trash=0""")
    db.execute("""CREATE TABLE IF NOT EXISTS desk_library_versions (
        item INTEGER NOT NULL REFERENCES desk_library(id),
        version INTEGER NOT NULL, utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
        content BLOB NOT NULL, PRIMARY KEY(item, version))""")


def usage(db):
    # Attribute each object once. A current copy takes precedence over an old
    # version, which takes precedence over a copy reachable only from Trash.
    current = db.execute("SELECT coalesce(sum(length(CAST(preview AS BLOB))),0) FROM attachments").fetchone()[0]
    history = trash = 0
    if _exists(db, "desk_attachment_versions"):
        history = db.execute("SELECT coalesce(sum(length(content)),0) FROM desk_attachment_versions").fetchone()[0]
    if _exists(db, "desk_library_versions"):
        for bucket, size in db.execute("""SELECT CASE WHEN l.trash!=0 THEN 2
                WHEN v.version=l.versions THEN 0 ELSE 1 END, sum(length(v.content))
                FROM desk_library_versions v JOIN desk_library l ON l.id=v.item GROUP BY 1"""):
            if bucket == 0:
                current += size
            elif bucket == 1:
                history += size
            else:
                trash += size
    if objects.present(db):
        totals = [current, history, trash]
        for bucket, size in db.execute("""SELECT bucket,sum(size) FROM (
            SELECT o.digest,o.size,min(CASE WHEN v.kind='attachment' THEN
                CASE WHEN v.version=(SELECT max(a.version) FROM desk_file_versions a
                    WHERE a.kind=v.kind AND a.item=v.item) THEN 0 ELSE 1 END
                WHEN l.trash!=0 THEN 2 WHEN l.versions=v.version THEN 0 ELSE 1 END) AS bucket
            FROM desk_objects o JOIN desk_file_versions v ON v.digest=o.digest
            LEFT JOIN desk_library l ON v.kind='stored' AND l.id=v.item GROUP BY o.digest)
            GROUP BY bucket"""):
            totals[bucket] += size
        current, history, trash = totals
    return dict(current=current, history=history, trash=trash)


def _public(row):
    return dict(id=row["id"], parent=row["parent"], name=row["name"], folder=bool(row["folder"]),
                size=row["size"], utc=row["utc"], revision=row["revision"], versions=row["versions"],
                trashed=bool(row["trash"]), trashedRoot=row["trash"] == row["id"])


def summary(db):
    ledger.check_root(db)
    items = []
    if _exists(db, "desk_library"):
        # Project only display fields. Avoid decoding the normalized search key
        # and repeatedly resolving column names across the entire library.
        items = [dict(id=i, parent=p, name=n, folder=bool(f), size=s, utc=u,
                      revision=r, versions=v, trashed=bool(t), trashedRoot=t==i)
                 for i,p,n,f,s,u,r,v,t in db.execute(
                     "SELECT id,parent,name,folder,size,utc,revision,versions,trash FROM desk_library ORDER BY id")]
    counts = usage(db)
    return dict(items=items, bytes=sum(counts.values()), usage=counts)


def _item(db, number):
    _integer(number)
    if _exists(db, "desk_library"):
        row = db.execute("SELECT * FROM desk_library WHERE id=?", (number,)).fetchone()
        if row:
            return row
    raise ValueError(_local_text('library_store.item'))


def _edit(db, number, revision):
    _begin(db)
    row = _item(db, number)
    if _integer(revision, True) != row["revision"]:
        raise ValueError(_local_text('library_store.edit'))
    return row


def _destination(db, parent, normalized, exclude=0):
    current = _integer(parent, True)
    visited = {exclude}
    while current:
        if current in visited:
            raise ValueError(_local_text('library_store.destination_2'))
        visited.add(current)
        folder = _item(db, current)
        if not folder["folder"] or folder["trash"]:
            raise ValueError(_local_text('library_store.destination_3'))
        current = folder["parent"]
    if db.execute("""SELECT 1 FROM desk_library
                  WHERE parent=? AND normalized=? AND trash=0 AND id<>?""",
                  (parent, normalized, exclude)).fetchone():
        raise ValueError(_local_text('library_store.destination'))


def _append(db, number, obj):
    item = _item(db, number)
    objects.record(db, obj, "stored", number, item["versions"], item["utc"])
    return _public(item)


def create(db, parent, name, content=None):
    _begin(db)
    key = _name(name)
    _ensure(db)
    _destination(db, parent, key)
    if content is None:
        number = db.execute("""INSERT INTO desk_library(parent,name,normalized,folder,size,versions)
                            VALUES(?,?,?,1,0,0)""", (parent, name, key)).lastrowid
        return _public(_item(db, number))
    with _content(content) as obj, objects.atomic(db):
        number = db.execute("""INSERT INTO desk_library(parent,name,normalized,folder,size,versions)
                            VALUES(?,?,?,0,?,1)""", (parent, name, key, obj.size)).lastrowid
        return _append(db, number, obj)


def replace(db, id, revision, content):
    row = _edit(db, id, revision)
    if row["trash"] or row["folder"]:
        raise ValueError(_local_text('library_store.replace'))
    with _content(content) as obj, objects.atomic(db):
        db.execute("""UPDATE desk_library SET size=?, versions=versions+1, revision=revision+1,
                   utc=CURRENT_TIMESTAMP WHERE id=?""", (obj.size, id))
        return _append(db, id, obj)


def update(db, id, revision, *, name=None, parent=None, trashed=None):
    row = _edit(db, id, revision)
    if name is None and parent is None and trashed is None:
        raise ValueError(_local_text('library_store.update'))
    if trashed is not None and type(trashed) is not bool:
        raise ValueError(_local_text('library_store.update_2'))
    if trashed is True:
        if row["trash"] or name is not None or parent is not None:
            raise ValueError(_local_text('library_store.update_3'))
        # Skip previously trashed branches. They retain their own restore point.
        db.execute("""WITH RECURSIVE branch(id) AS (
            SELECT ? UNION SELECT c.id FROM desk_library c JOIN branch p ON c.parent=p.id
            WHERE c.trash=0)
            UPDATE desk_library SET trash=?, revision=revision+1, utc=CURRENT_TIMESTAMP
            WHERE id IN (SELECT id FROM branch)""", (id, id))
    else:
        if row["trash"] and (trashed is not False or row["trash"] != id):
            raise ValueError(_local_text('library_store.update_4'))
        if not row["trash"] and trashed is False:
            raise ValueError(_local_text('library_store.update_5'))
        name = row["name"] if name is None else name
        parent = row["parent"] if parent is None else parent
        key = _name(name)
        _destination(db, parent, key, id)
        # Restoring can also choose an alternate name or destination after a collision.
        db.execute("""UPDATE desk_library SET name=?, normalized=?, parent=?, trash=0,
                   revision=revision+1, utc=CURRENT_TIMESTAMP WHERE id=?""", (name, key, parent, id))
        if row["trash"]:
            db.execute("""UPDATE desk_library SET trash=0, revision=revision+1,
                       utc=CURRENT_TIMESTAMP WHERE trash=?""", (id,))
    return _public(_item(db, id))


def attach(db, task, path, stamp):
    """Retain legacy snapshots in place until the corresponding path is updated."""
    _begin(db)
    if any(intake.sensitive_name(unicodedata.normalize("NFKC", p)) for p in path.parts):
        raise ValueError(_local_text('library_store.preserve_attachment'))
    with ExitStack() as stack, objects.atomic(db):
        obj = copy_local(stack, db, 0, str(path), stamp)
        _ensure(db)
        current = db.execute("SELECT id,preview IS NOT NULL FROM attachments WHERE task=? AND path=?",
                             (task, str(path))).fetchone()
        if current and current[1]:
            db.execute("""CREATE TABLE IF NOT EXISTS desk_attachment_versions (
                attachment INTEGER NOT NULL REFERENCES attachments(id) ON DELETE CASCADE,
                version INTEGER NOT NULL, utc TEXT, content BLOB NOT NULL,
                PRIMARY KEY(attachment, version))""")
            db.execute("""INSERT INTO desk_attachment_versions(attachment,version,utc,content)
                SELECT a.id,1+(SELECT coalesce(max(version),0) FROM desk_attachment_versions
                    WHERE attachment=a.id),a.utc,CAST(a.preview AS BLOB) FROM attachments a WHERE a.id=?""",
                       (current[0],))
        db.execute("""INSERT INTO attachments(task,path,preview) VALUES (?,?,NULL)
                      ON CONFLICT(task,path) DO UPDATE SET preview=NULL,utc=CURRENT_TIMESTAMP""",
                   (task, str(path)))
        number, utc = db.execute("SELECT id,utc FROM attachments WHERE task=? AND path=?",
                                 (task, str(path))).fetchone()
        history = versions(db, number, attachment=True)
        version = history[0]["version"] + 1 if history else 1
        objects.record(db, obj, "attachment", number, version, utc)
        ledger.put(db, "library-generation", str(time.time_ns()))


def versions(db, id, *, attachment=False):
    ledger.check_root(db)
    _integer(id)
    history = []
    if attachment:
        current = db.execute("SELECT utc,length(CAST(preview AS BLOB)) FROM attachments WHERE id=?", (id,)).fetchone()
        if not current:
            raise ValueError(_local_text('library_store.attachment'))
        if _exists(db, "desk_attachment_versions"):
            history = ledger.rows(db, """SELECT version,utc,length(content) AS size
                                  FROM desk_attachment_versions WHERE attachment=? ORDER BY version DESC""", (id,))
        if current[1] is not None:
            history.insert(0, dict(version=1 + (history[0]["version"] if history else 0),
                                   utc=current[0], size=current[1]))
    else:
        row = _item(db, id)
        if row["folder"]:
            return []
        history = ledger.rows(db, """SELECT version,utc,length(content) AS size
                           FROM desk_library_versions WHERE item=? ORDER BY version DESC""", (id,))
    if objects.present(db):
        kind = "attachment" if attachment else "stored"
        history = ledger.rows(db, """SELECT v.version,v.utc,o.size FROM desk_file_versions v
            JOIN desk_objects o ON o.digest=v.digest WHERE v.kind=? AND v.item=? ORDER BY v.version DESC""",
            (kind, id)) + history
    return history


@contextmanager
def open_version(db, id, version=None, *, attachment=False):
    ledger.check_root(db)
    _integer(id)
    if version is not None:
        _integer(version)
    kind = "attachment" if attachment else "stored"
    if attachment:
        old = db.execute("SELECT preview IS NOT NULL FROM attachments WHERE id=?", (id,)).fetchone()
        if not old:
            raise ValueError(_local_text('library_store.attachment'))
    else:
        item = _item(db, id)
        if item["folder"]:
            raise ValueError(_local_text('library_store.read_3'))
        version = version or item["versions"]
    if objects.present(db):
        obj = db.execute("""SELECT o.name,o.digest,o.size,o.text FROM desk_file_versions v
            JOIN desk_objects o ON o.digest=v.digest WHERE v.kind=? AND v.item=?
            AND (? IS NULL OR v.version=?) ORDER BY v.version DESC LIMIT 1""",
            (kind, id, version, version)).fetchone()
        if obj:
            with objects.opened(*obj[:3]) as stream:
                yield stream, obj[2], bool(obj[3])
            return
    if attachment:
        if old[0] and (version is None or version == versions(db, id, attachment=True)[0]["version"]):
            row = db.execute("SELECT CAST(preview AS BLOB) FROM attachments WHERE id=?", (id,)).fetchone()
        elif version is None:
            raise ValueError(_local_text('library_store.read_4'))
        elif _exists(db, "desk_attachment_versions"):
            row = db.execute("SELECT content FROM desk_attachment_versions WHERE attachment=? AND version=?",
                             (id, version)).fetchone()
        else:
            row = None
    else:
        row = db.execute("SELECT content FROM desk_library_versions WHERE item=? AND version=?",
                         (id, version)).fetchone()
    if not row:
        raise ValueError(_local_text('library_store.read'))
    # Only legacy payloads used the bounded inline format.
    yield BytesIO(row[0]), len(row[0]), None


def read(db, id, version=None, *, attachment=False):
    """Small-body compatibility helper. Use open_version for streaming."""
    with open_version(db, id, version, attachment=attachment) as (stream, size, _):
        if size > objects.IMAGE_PREVIEW:
            raise ValueError(_local_text("storage.full_read"))
        return stream.read(size)
