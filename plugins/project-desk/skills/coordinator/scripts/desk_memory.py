"""Opt-in, project-local memory. No transcript import, event copies or disk files."""
from desk_catalog import native as _local_text
from contextlib import contextmanager
import unicodedata

import intake
import ledger
import memory_history


INDEX = "MEMORY.md"
MAX_TOPICS = 64
MAX_TEXT = 128_000


def _text(value, limit, field):
    if (not isinstance(value, str) or len(value) > limit
            or any(unicodedata.category(c) in ("Cc", "Cs") and c not in "\t\n\r" for c in value)):
        raise ValueError(_local_text('desk_memory.text').format(field, limit))
    normalized = unicodedata.normalize("NFKC", value)
    if intake.sensitive_text(normalized):
        raise ValueError(_local_text('desk_memory.text_2').format(field))
    return value


def _initial_goal(db):
    try:
        return _text(intake.summary(db).get("goal", ""), 8000, _local_text('desk_memory.initial_goal'))
    except ValueError:
        return ""


def _key(value):
    return unicodedata.normalize("NFKC", value).casefold()


def _exists(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_memory'").fetchone()


def summary(db):
    """Explicit memory request only. Reading an old board never migrates it."""
    ledger.check_root(db)
    notes = []
    if _exists(db):
        settings = db.execute("SELECT enabled,goal,revision FROM desk_memory WHERE id=1").fetchone()
        enabled, goal, revision = settings
        notes = ledger.rows(db, """SELECT id,name,text,active,source,utc FROM desk_memory_notes
                                 ORDER BY id=0 DESC, id DESC""")
        for note in notes:
            note["active"] = bool(note["active"])
    else:
        enabled, goal, revision = False, _initial_goal(db), 0
    if not notes or notes[0]["id"] != 0:
        notes.insert(0, dict(id=0, name=INDEX, text="", active=True, source="", utc=""))
    return dict(enabled=bool(enabled), goal=goal, revision=revision, notes=notes)


def _ensure(db, goal):
    db.execute("""CREATE TABLE IF NOT EXISTS desk_memory(
        id INTEGER PRIMARY KEY CHECK(id=1), enabled INTEGER NOT NULL DEFAULT 0,
        goal TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0)""")
    db.execute("""CREATE TABLE IF NOT EXISTS desk_memory_notes(
        id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT NOT NULL, text TEXT NOT NULL,
        active INTEGER NOT NULL, source TEXT NOT NULL, utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
    db.execute("INSERT OR IGNORE INTO desk_memory(id,goal) VALUES(1,?)", (goal,))


@contextmanager
def _write(db):
    if not db.in_transaction:
        raise ValueError(_local_text('desk_memory.write'))
    ledger.check_root(db)
    ledger.require_lead(db)
    # Capture shares the transaction that recorded a decision. Roll back only
    # the memory change on failure, even on the very first schema creation.
    secure = db.execute("PRAGMA main.secure_delete").fetchone()[0]
    db.execute("SAVEPOINT edit_desk_memory")
    try:
        if secure != 1:
            db.execute("PRAGMA main.secure_delete=ON")
        yield
    except Exception:
        db.execute("ROLLBACK TO edit_desk_memory")
        raise
    finally:
        db.execute("RELEASE edit_desk_memory")
        if secure != 1:
            db.execute("PRAGMA main.secure_delete=FAST" if secure == 2 else "PRAGMA main.secure_delete=OFF")


def fields(request, notes, number):
    """Validate the same limits before proposing and again when publishing."""
    if number is None and len(notes) - 1 >= MAX_TOPICS:
        raise ValueError(_local_text('desk_memory.fields_3').format(MAX_TOPICS))
    name = _text(request.get("name", INDEX if number == 0 else ""), 120, _local_text('desk_memory.fields_8')).strip()
    if (not name or any(c in name for c in "\n\r\t")
            or (number == 0 and name != INDEX)
            or any(n["id"] != number and _key(n["name"]) == _key(name) for n in notes)):
        raise ValueError(_local_text('desk_memory.fields_4'))
    active = request.get("active")
    if type(active) is not bool:
        raise ValueError(_local_text('desk_memory.fields_5'))
    text = _text(request.get("text"), 8000 if number == 0 else 16000, _local_text('desk_memory.fields'))
    if number != 0 and not text.strip():
        raise ValueError(_local_text('desk_memory.fields_6'))
    if len(text) + sum(len(n["text"]) for n in notes if n["id"] != number) > MAX_TEXT:
        raise ValueError(_local_text('desk_memory.fields_7').format(MAX_TEXT))
    previous = next((n["source"] for n in notes if n["id"] == number), "")
    source = _text(request.get("source", previous), 200, _local_text('desk_memory.fields_9')).strip() or _local_text('desk_memory.fields_2')
    return name, text, active, source


def _save(db, request, notes, number):
    name, text, active, source = fields(request, notes, number)
    saved = db.execute("""INSERT INTO desk_memory_notes(id,name,text,active,source) VALUES(?,?,?,?,?)
               ON CONFLICT(id) DO UPDATE SET name=excluded.name,text=excluded.text,
               active=excluded.active,source=excluded.source,utc=CURRENT_TIMESTAMP""",
               (number, name, text, active, source))
    return saved.lastrowid if number is None else number


def _clear_pending(db, number, seen):
    """Erase obsolete drafts, but never discard another request that arrived mid-review."""
    if number is None or not db.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_memory_proposals'").fetchone():
        return
    latest = db.execute("SELECT max(id) FROM desk_memory_proposals WHERE target=?", (number,)).fetchone()[0]
    if latest is None:
        return
    if not db.execute("SELECT enabled FROM desk_memory WHERE id=1").fetchone()[0]:
        raise ValueError(_local_text('desk_memory.clear_pending'))
    issued = db.execute("SELECT seq FROM sqlite_sequence WHERE name='desk_memory_proposals'").fetchone()
    if type(seen) is not int or not issued or not latest <= seen <= issued[0]:
        raise ValueError(_local_text('desk_memory.clear_pending_2'))
    db.execute("DELETE FROM desk_memory_proposals WHERE target=?", (number,))


def process(db, request, *, proposal=None, captured=False):
    with _write(db):
        current = summary(db)
        if not isinstance(request, dict) or request.get("op") != "settings-memory":
            raise ValueError(_local_text('desk_memory.process'))
        revision = request.get("revision")
        if type(revision) is not int or revision != current["revision"]:
            raise ValueError(_local_text('desk_memory.process_2'))
        _ensure(db, current["goal"])
        action = request.get("action")
        if action == "configure":
            enabled = request.get("enabled")
            if type(enabled) is not bool:
                raise ValueError(_local_text('desk_memory.process_4'))
            goal = _text(request.get("goal"), 8000, _local_text('desk_memory.process_3'))
            db.execute("UPDATE desk_memory SET enabled=?,goal=? WHERE id=1", (enabled, goal))
        elif action in ("save", "forget"):
            number = request.get("id")
            if not (action == "save" and "id" in request and number is None):
                if type(number) is not int or not any(n["id"] == number for n in current["notes"]):
                    raise ValueError(_local_text('desk_memory.process_6'))
            _clear_pending(db, number, request.get("proposalRevision"))
            if action == "save":
                old = next((n for n in current["notes"] if n["id"] == number), None)
                number = _save(db, request, current["notes"], number)
                note = dict(db.execute("""SELECT id,name,text,active,source,utc
                                      FROM desk_memory_notes WHERE id=?""",(number,)).fetchone())
                note["active"] = bool(note["active"])
                memory_history.record(db,old,note,revision+1,proposal,captured)
            else:
                memory_history.forget(db,number)
                db.execute("DELETE FROM desk_memory_notes WHERE id=?", (number,))
        else:
            raise ValueError(_local_text('desk_memory.process_5'))
        db.execute("UPDATE desk_memory SET revision=revision+1 WHERE id=1")
        return summary(db)


def capture(db, text):
    """Only called for an explicit Coordinator decision. Never approve captured text."""
    try:
        if not db.in_transaction:
            return False
        ledger.check_root(db)
        ledger.require_lead(db)
        if not _exists(db):
            return False
        enabled, revision = db.execute("SELECT enabled,revision FROM desk_memory WHERE id=1").fetchone()
        if not enabled:
            return False
        names = {_key(row[0]) for row in db.execute("SELECT name FROM desk_memory_notes")}
        sequence = revision + 1
        while _key(_local_text('desk_memory.capture').format(sequence)) in names:
            sequence += 1
        process(db, dict(op="settings-memory", action="save", revision=revision,
                         id=None, name=_local_text('desk_memory.capture').format(sequence), text=text,
                         source=_local_text('desk_memory.capture_2'), active=False),captured=True)
        return True
    except Exception:
        # Capture is optional. Do not fail the decision or log rejected material.
        return False
