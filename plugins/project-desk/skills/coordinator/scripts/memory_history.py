"""Private, metadata-only receipts for the current incarnation of a memory note."""
from desk_catalog import native as _local_text
import hashlib
import json

import ledger


_FIELDS = ("note","revision","action","proposal","base","suggested","author","role","utc",
           "changed","prior","result")
_COLUMNS = ",".join(_FIELDS)+",checksum"
_LIMIT = 40
_STALE = _local_text('memory_history.labels')


def _hash(value):
    return hashlib.sha256(value.encode()).hexdigest()


def _digest(value):
    return _hash(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(",",":")))


def _exists(db):
    return db is not None and db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_memory_history'").fetchone()


def _prepare(db):
    db.execute("""CREATE TABLE IF NOT EXISTS desk_memory_history(
        note INTEGER NOT NULL REFERENCES desk_memory_notes(id) ON DELETE CASCADE,
        revision INTEGER NOT NULL,action TEXT NOT NULL,proposal INTEGER,base INTEGER,suggested TEXT,
        author TEXT NOT NULL,role TEXT NOT NULL,utc TEXT NOT NULL,changed TEXT NOT NULL,
        prior TEXT NOT NULL,result TEXT NOT NULL,checksum TEXT NOT NULL,PRIMARY KEY(note,revision))""")


def forget(db, number):
    if _exists(db):
        db.execute("DELETE FROM desk_memory_history WHERE note=?",(number,))


def record(db, before, note, revision, proposal=None, captured=False):
    # Called inside desk_memory's secure savepoint. Do not take provenance
    # from the editable source label or from any client-supplied identifiers.
    if not db.in_transaction:
        raise ValueError(_STALE)
    ledger.require_lead(db)
    number=note["id"]
    if not number and not note["text"].strip():
        forget(db,number)
        return
    _prepare(db)
    old=before if before and before["utc"] and (number or before["text"].strip()) else None
    fields=[k for k in ("name","text","source","active") if old and old[k]!=note[k]]
    who=_hash(ledger.actor())
    if proposal is not None:
        action=proposal["action"]
        author=proposal["member"]
        suggestion,base,issued=proposal["id"],proposal["base"],proposal["utc"]
    else:
        author=who
        suggestion=base=issued=None
        action="decision" if captured else "edit" if old else "manual"
    values=(number,revision,action,suggestion,base,issued,author,"lead" if author==who else "worker",
            note["utc"],",".join(fields),_digest(old) if old else "",_digest(note))
    db.execute("INSERT INTO desk_memory_history("+_COLUMNS+") VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
               (*values,_digest(values)))


def restore(current, saved):
    # Memory contents come from the live board. Never resurrect an older
    # attribution from the backup, even if a note number coincides.
    if _exists(saved):
        saved.execute("DELETE FROM desk_memory_history")
    if _exists(current):
        _prepare(saved)
        saved.executemany("INSERT INTO desk_memory_history("+_COLUMNS+") VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                          (tuple(r) for r in current.execute("SELECT "+_COLUMNS+" FROM desk_memory_history")))


def _read(db, number, revision):
    import desk_memory
    memory=desk_memory.summary(db)
    if memory["revision"]!=revision or not memory["enabled"]:
        raise ValueError(_STALE)
    note=next((n for n in memory["notes"] if n["id"]==number and n["active"] and n["text"].strip()),None)
    if not note:
        raise ValueError(_STALE)
    return note


def history(db, note, revision, verified, before=None):
    """Verify from the present note to the requested page, retaining only one page."""
    ledger.require_lead(db)
    owner=ledger.meta(db,"coordinator")
    people={_hash(w["id"]):w["id"] for w in ledger.members(db)
            if verified and owner in verified and w["id"] in verified}
    items=[]
    expected=_digest(note)
    if _exists(db):
        rows=db.execute("SELECT "+_COLUMNS+" FROM desk_memory_history WHERE note=? ORDER BY revision DESC",
                        (note["id"],))
        for row in rows:
            if (not expected or row["result"]!=expected or
                    _digest(tuple(row[k] for k in _FIELDS))!=row["checksum"] or
                    not 0<row["revision"]<=revision):
                break
            if before is not None:
                if row["revision"]==before:
                    before=None
                expected=row["prior"]
                continue
            if len(items)==_LIMIT:
                return dict(id=note["id"],revision=revision,items=items,complete=False,earlier=items[-1]["revision"])
            tid=people.get(row["author"]) if row["role"]=="worker" else None
            items.append(dict(revision=row["revision"],action=row["action"],utc=row["utc"],
                              proposal=row["proposal"],base=row["base"],suggested=row["suggested"],
                              role=row["role"],thread=tid,changed=row["changed"].split(",") if row["changed"] else []))
            expected=row["prior"]
    if before is not None:
        raise ValueError(_STALE)
    return dict(id=note["id"],revision=revision,items=items,complete=not expected)


def process(db,server,req,editor):
    if (editor is not True or set(req) not in ({"op","id","revision"},{"op","id","revision","before"})
            or any(type(req[k]) is not int or not 0<=req[k]<2**53 for k in ("id","revision"))
            or "before" in req and (type(req["before"]) is not int or not 0<req["before"]<=req["revision"])):
        raise ValueError(_STALE)
    server.lifecycle._admin(db,server,editor)
    number,revision=req["id"],req["revision"]
    before=_read(db,number,revision)
    verified=server.directory.read(force=True)
    db.execute("BEGIN")
    server.lifecycle._admin(db,server,editor)
    note=_read(db,number,revision)
    if note!=before or not verified or server.owner not in verified:
        raise ValueError(_STALE)
    return history(db,note,revision,verified,req.get("before"))
