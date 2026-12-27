"""Explicit project setup and intake. Only apply owns its transaction."""
from desk_catalog import native as _local_text
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import threading
import unicodedata

import ledger

SUFFIXES = {".md", ".txt", ".json", ".csv", ".tsv", ".rst"}
SENSITIVE = re.compile(
    'secret|credential|password|passwd|token|api[_. -]?key|private[_. -]?key|id_(?:rsa|ed25519|ecdsa)|service[_. -]?account|(?:^|[._ -])(?:auth|oauth|key|env|pem|p12|pfx|keystore|cookies?)(?:$|[._ -])|passphrase', re.I)
SECRET_TEXT = re.compile(
    r"-----BEGIN [^-\n]*PRIVATE KEY-----|(?:(?:api|private)[_. -]?key|secret|password|passwd|token|"
    r"secret key|passphrase)[\"']?\s*[:=]\s*\S|\bBearer\s+[\w.-]{12,}|\b(?:sk-|gh[pousr]_|github_pat_)[\w-]{16,}", re.I)


def sensitive_name(value):
    return bool(SENSITIVE.search(value))


def sensitive_text(value):
    return bool(SECRET_TEXT.search(value))


SETUP_LOCK = threading.Lock()


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _path(value):
    if (not isinstance(value, str) or not 0 < len(value) <= 512 or value.startswith("~")
            or any(c in value for c in "\\:*?[]")
            or any(unicodedata.category(c) in {"Cc", "Cs", "Cf"} for c in value)
            or any(not p or p.startswith(".") or p.strip() != p or sensitive_name(p)
                   for p in value.split("/"))):
        raise ValueError(_local_text('intake.path'))
    if Path(value).suffix.lower() not in SUFFIXES:
        raise ValueError(_local_text('intake.path_2'))
    return value


def _key(path):
    return unicodedata.normalize("NFC", path).casefold()


def _request(req):
    if not isinstance(req, dict) or req.get("mode") not in ("new", "takeover", "existing"):
        raise ValueError(_local_text('intake.request'))
    data = dict(mode=req["mode"], files=[])
    for key, limit in (("name", 120), ("goal", 2000), ("brief", 8000)):
        value = req.get(key, "")
        if (not isinstance(value, str) or len(value) > limit or "\0" in value
                or any(0xd800 <= ord(c) <= 0xdfff for c in value)):
            raise ValueError(_local_text('intake.request_4').format(key, limit))
        data[key] = value.strip()
    if data["mode"] != "existing" and not data["name"]:
        raise ValueError(_local_text('intake.request_2'))
    files = req.get("files", [])
    if not isinstance(files, list) or len(files) > 32:
        raise ValueError(_local_text('intake.request_3'))
    for f in files:
        if not isinstance(f, dict) or f.get("mode") not in ("reference", "copy"):
            raise ValueError(_local_text('intake.request_5'))
        data["files"].append(dict(path=_path(f.get("path")), mode=f["mode"]))
    return data


def _stamp(info):
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError(_local_text('intake.stamp'))
    if info.st_size > ledger.PREVIEW_LIMIT:
        raise ValueError(_local_text('intake.stamp_2'))
    return _hash([info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns])


def _source(path, content, expected=None):
    """Walk relative to opened directories. A swapped symlink cannot escape the root."""
    parts = _path(path).split("/")
    flags = os.O_RDONLY | os.O_NOFOLLOW
    try:
        folder = os.open(".", flags | os.O_DIRECTORY)
        try:
            for part in parts[:-1]:
                child = os.open(part, flags | os.O_DIRECTORY, dir_fd=folder)
                os.close(folder)
                folder = child
            info = os.stat(parts[-1], dir_fd=folder, follow_symlinks=False)
            stamp = _stamp(info)
            if expected is not None and stamp != expected:
                raise ValueError(_local_text('intake.source_4'))
            if not content:
                return info.st_size, stamp, None
            fd = os.open(parts[-1], flags | os.O_NONBLOCK, dir_fd=folder)
            with os.fdopen(fd, "rb") as stream:
                if _stamp(os.fstat(fd)) != stamp:
                    raise ValueError(_local_text('intake.source_5'))
                raw = stream.read(ledger.PREVIEW_LIMIT + 1)
                if len(raw) != info.st_size or _stamp(os.fstat(fd)) != stamp:
                    raise ValueError(_local_text('intake.source_5'))
        finally:
            os.close(folder)
        text = raw.decode("utf-8-sig")
    except UnicodeError:
        raise ValueError(_local_text('intake.source_2')) from None
    except OSError:
        raise ValueError(_local_text('intake.source_3')) from None
    if any(ord(c) < 32 and c not in "\t\n\r" for c in text) or sensitive_text(text):
        raise ValueError(_local_text('intake.source'))
    return info.st_size, stamp, text


def _latest(db):
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_intake'").fetchone():
        return db.execute("SELECT * FROM desk_intake ORDER BY id DESC LIMIT 1").fetchone()


def summary(db):
    ledger.check_root(db)
    latest = _latest(db)
    if latest is None:
        return {}
    files = ledger.rows(db, "SELECT path,mode,size,id FROM desk_materials ORDER BY id")
    return dict(goal=latest["goal"], brief=latest["brief"],
                version=ledger.meta(db, "intake-generation"), files=files)


def _reference(row, content):
    try:
        return _source(row["path"], content, row["stamp"])[2]
    except ValueError:
        raise ValueError(_local_text('intake.reference').format(row['path'])) from None


def read(db, id):
    ledger.check_root(db)
    if type(id) is not int or not 0 < id < 2**63 or not _latest(db):
        raise ValueError(_local_text('intake.read'))
    row = db.execute("SELECT * FROM desk_materials WHERE id=?", (id,)).fetchone()
    if not row:
        raise ValueError(_local_text('intake.read'))
    return {"preview": row["body"] if row["mode"] == "copy" else _reference(row, True)}


def verify(db, paths=None, *, content=False):
    """Check references using only metadata unless text validation was requested."""
    ledger.check_root(db)
    selected = None if paths is None else {_path(p) for p in paths}
    if _latest(db):
        for row in db.execute("SELECT path,mode,stamp FROM desk_materials"):
            if selected is not None:
                if row["path"] not in selected:
                    continue
                selected.remove(row["path"])
            if row["mode"] == "reference":
                _reference(row, content)
    if selected:
        raise ValueError(_local_text('intake.verify'))


def _exists():
    if ledger.FOLDER.is_symlink() or ledger.DB.is_symlink():
        raise ValueError(_local_text('intake.exists'))
    if ledger.FOLDER.exists() and not ledger.FOLDER.is_dir():
        raise ValueError(_local_text('intake.exists_2'))
    if ledger.DB.exists():
        if not ledger.DB.is_file() or ledger.DB.stat().st_nlink != 1:
            raise ValueError(_local_text('intake.exists_3'))
        return True
    for suffix in ("-journal", "-wal", "-shm"):
        if os.path.lexists(str(ledger.DB) + suffix):
            raise ValueError(_local_text('intake.exists_4'))
    return False


def _identity(data):
    root = Path.cwd()
    info = root.stat()
    return _hash([str(root), info.st_dev, info.st_ino, data])


def _inspect(data, db=None):
    if (data["mode"] == "existing") != (db is not None):
        raise ValueError(_local_text('intake.inspect'))
    previous, board = {}, None
    if db is not None:
        ledger.require_lead(db)
        name = db.execute("SELECT goal FROM project").fetchone()[0]
        if data["name"] and data["name"] != name:
            raise ValueError(_local_text('intake.inspect_2'))
        info = ledger.DB.stat()
        board = [info.st_dev, info.st_ino, name, ledger.meta(db, "coordinator"),
                 ledger.meta(db, "intake-generation")]
        previous = summary(db)
        if not data["files"] and all(not data[k] or data[k] == previous.get(k) for k in ("goal", "brief")):
            raise ValueError(_local_text('intake.inspect_3'))
    seen = {_key(item["path"]) for item in previous.get("files", [])}
    materials = []
    for item in data["files"]:
        key = _key(item["path"])
        if key in seen:
            raise ValueError(_local_text('intake.inspect_4'))
        seen.add(key)
        size, stamp, body = _source(item["path"], item["mode"] == "copy")
        materials.append(dict(**item, size=size, stamp=stamp, body=body))
    return _hash([_identity(data), board, materials]), materials


def preview(req):
    data = _request(req)
    if _exists():
        with closing(sqlite3.connect(ledger.DB.resolve().as_uri() + "?mode=ro", uri=True)) as db:
            db.row_factory = sqlite3.Row
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("BEGIN")
            ledger.check_root(db)
            fingerprint, materials = _inspect(data, db)
    else:
        fingerprint, materials = _inspect(data)
    warnings = []
    if any(f["mode"] == "reference" for f in materials):
        warnings.append(_local_text('intake.preview'))
    if any(f["mode"] == "copy" for f in materials):
        warnings.append(_local_text('intake.preview_2'))
    return dict(fingerprint=fingerprint, warnings=warnings, files=[
        dict(path=f["path"], mode=f["mode"], size=f["size"]) for f in materials])


def _record(db, data, fingerprint, materials):
    previous = summary(db)
    db.execute("""CREATE TABLE IF NOT EXISTS desk_intake(
        id INTEGER PRIMARY KEY AUTOINCREMENT, fingerprint TEXT NOT NULL UNIQUE,
        request TEXT NOT NULL, goal TEXT NOT NULL, brief TEXT NOT NULL)""")
    db.execute("""CREATE TABLE IF NOT EXISTS desk_materials(
        id INTEGER PRIMARY KEY AUTOINCREMENT, batch INTEGER NOT NULL REFERENCES desk_intake(id)
        ON DELETE CASCADE, path TEXT NOT NULL UNIQUE, mode TEXT NOT NULL, size INTEGER NOT NULL,
        stamp TEXT NOT NULL, body TEXT)""")
    batch = db.execute("""INSERT INTO desk_intake(fingerprint,request,goal,brief)
        VALUES (?,?,?,?)""", (fingerprint, _identity(data), data["goal"] or previous.get("goal", ""),
                               data["brief"] or previous.get("brief", ""))).lastrowid
    db.executemany("""INSERT INTO desk_materials(batch,path,mode,size,stamp,body)
        VALUES (:batch,:path,:mode,:size,:stamp,:body)""",
                   [dict(batch=batch, **f) for f in materials])
    ledger.put(db, "intake-generation", secrets.token_hex(16))
    return dict(**summary(db), created=data["mode"] != "existing", replayed=False)


def _confirm(data, fingerprint, db=None):
    current, materials = _inspect(data, db)
    if fingerprint != current:
        raise ValueError(_local_text('intake.confirm'))
    return materials


def _create(data, fingerprint):
    materials = _confirm(data, fingerprint)
    staged = ledger.FOLDER / (".intake-" + secrets.token_hex(16) + ".sqlite3")
    if os.path.lexists(staged):
        raise ValueError(_local_text('intake.create'))
    # A private, fully committed database is published only if the destination
    # still does not exist. Never unlink an existing board to recover an error.
    try:
        db = ledger.connect(create=True, staging=staged)
    except FileExistsError:
        raise ValueError(_local_text('intake.create')) from None
    except Exception:
        staged.unlink(missing_ok=True)
        raise
    try:
        with closing(db), db:
            db.execute("INSERT INTO project VALUES (?)", (data["name"],))
            ledger.lead_here(db)
            result = _record(db, data, fingerprint, materials)
        if _exists():
            raise ValueError(_local_text('intake.create_2'))
        os.link(staged, ledger.DB, follow_symlinks=False)
        return result
    finally:
        staged.unlink(missing_ok=True)


def apply(req, owner, verified):
    """Confirm exactly one preview. Repeating the latest successful request is safe."""
    if owner != ledger.actor() or not isinstance(verified, dict) or owner not in verified:
        raise ValueError(_local_text('intake.apply'))
    data = _request(req)
    fingerprint = req.get("fingerprint")
    if not isinstance(fingerprint, str) or not re.fullmatch("[0-9a-f]{64}", fingerprint):
        raise ValueError(_local_text('intake.apply_2'))
    with SETUP_LOCK:
        if not _exists():
            return _create(data, fingerprint)
        with closing(ledger.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            ledger.require_lead(db)
            latest = _latest(db)
            if latest and latest["fingerprint"] == fingerprint and latest["request"] == _identity(data):
                return dict(**summary(db), created=False, replayed=True)
            materials = _confirm(data, fingerprint, db)
            return _record(db, data, fingerprint, materials)


def undo(db, owner, version):
    """Only the latest version of intake can be undone. The caller commits."""
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    ledger.check_root(db)
    ledger.require_lead(db)
    if owner != ledger.actor():
        raise ValueError(_local_text('intake.undo'))
    latest = _latest(db)
    if not latest:
        raise ValueError(_local_text('intake.undo_2'))
    if not version or version != ledger.meta(db, "intake-generation"):
        raise ValueError(_local_text('intake.undo_3'))
    db.execute("DELETE FROM desk_materials WHERE batch=?", (latest["id"],))
    db.execute("DELETE FROM desk_intake WHERE id=?", (latest["id"],))
    ledger.put(db, "intake-generation", secrets.token_hex(16))
    return summary(db)
