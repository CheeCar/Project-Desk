"""Explicit worker reports and a separate, revocable Coordinator subscription."""
from contextlib import closing
import json
from pathlib import Path
import re
import secrets
import sqlite3
import time

from desk_catalog import native as _local_text
import lead_handoff
import ledger
import lifecycle
import operations
import relay
import thread_pair
import threads
import wake_binding as binding

KEY = "report-wake"
EPOCH = "report-wake-epoch"
SPENT = "report-wake-spent"
INVALID = _local_text("report.invalid")
FIELDS = {"owner", "tenure", "board", "epoch", "project", "after", "start", "worker", "revision"}
ERRORS = (ValueError, TypeError, KeyError, AttributeError, OSError, EOFError, sqlite3.Error, RecursionError)


def require(condition):
    if not condition:
        raise ValueError(INVALID)


def exists(db):
    return db is not None and db.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_reports'").fetchone() is not None


def prepare(db):
    # Notice text, recipient and acknowledgment have one source of truth.
    db.execute("""CREATE TABLE IF NOT EXISTS desk_reports(
        id INTEGER PRIMARY KEY REFERENCES desk_notices(id) ON DELETE CASCADE,
        ref TEXT NOT NULL, revision INTEGER NOT NULL, epoch TEXT, state TEXT NOT NULL,
        slot INTEGER, ticket TEXT, citation TEXT, prompt TEXT, turn TEXT, checks INTEGER DEFAULT 0)""")
    db.execute("CREATE INDEX IF NOT EXISTS desk_reports_feed ON desk_reports(state,epoch,id)")
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS desk_reports_slot ON desk_reports(slot) WHERE slot IS NOT NULL")


def revoke(db):
    if ledger.meta(db, KEY) is not None or ledger.meta(db, EPOCH) is not None:
        if exists(db):
            db.execute("""UPDATE desk_reports SET ticket=NULL,
                       state=CASE WHEN state='waiting' THEN 'canceled' ELSE 'unconfirmed' END
                       WHERE state IN ('attempted','started','queued','waiting','verifying')""")
        db.execute("DELETE FROM desk_meta WHERE name IN (?,?)", (KEY, SPENT))
        ledger.put(db, EPOCH, secrets.token_hex(16))


def restore(current, saved):
    # Carry forward only surviving notices, never their delivery authority.
    if exists(saved):
        saved.execute("DELETE FROM desk_reports")
    if not exists(current):
        return
    prepare(saved)
    for r in current.execute("SELECT id,ref,revision,state FROM desk_reports"):
        if saved.execute("SELECT 1 FROM desk_notices WHERE id=?", (r[0],)).fetchone():
            state = r[3] if r[3] in ("reported", "stored") else "unconfirmed" if r[3] != "waiting" else "canceled"
            saved.execute("INSERT INTO desk_reports(id,ref,revision,state) VALUES(?,?,?,?)", (*r[:3], state))


def _ref(db):
    return binding.digest(lifecycle._board(db), *[ledger.meta(db, name) for name in
        ("root", "coordinator", "coordinator-tenure", "project-revision", KEY, EPOCH)])


def _member(db, tid, rev):
    row = ledger._linked_worker(db, tid)
    require(type(rev) is int and row["revision"] == rev and not row["resolved"])
    ledger.check_handover(db, tid)


def grant(db):
    raw = ledger.meta(db, KEY)
    if raw:
        try:
            row = json.loads(raw, object_pairs_hook=thread_pair._unique)
            ledger.check_root(db)
            require(isinstance(row, dict) and binding.bound(db, KEY, row, FIELDS)
                    and row["owner"] == operations.identity(ledger.meta(db, "coordinator"))
                    and row["tenure"] == ledger.meta(db, "coordinator-tenure")
                    and row["epoch"] == ledger.meta(db, EPOCH) and re.fullmatch("[0-9a-f]{32}", row["epoch"])
                    and type(row["after"]) is int and 0 <= row["after"] < 2**63
                    and type(row["start"]) is int and row["start"] > 0 and exists(db))
            if row["worker"] is not None:
                _member(db, row["worker"], row["revision"])
            else:
                require(row["revision"] is None)
            return row
        except ERRORS:
            return None


def _paused(db):
    return ledger.project_state(db) != "active" or not ledger.dispatch_allowed(db) or bool(lead_handoff.pending(db))


def _current(db, row, claimed=None):
    if not row or _paused(db):
        return False
    if row["worker"] is None:
        return True
    return (row["start"] <= time.time() < row["start"] + 900
            and ledger.meta(db, SPENT) == (str(claimed) if claimed is not None else "0"))


def status(db):
    ledger.require_lead(db)
    row = grant(db)
    state = dict(ref=_ref(db), enabled=ledger.meta(db, KEY) is not None, active=False, always=False)
    if row:
        once = row["worker"] is not None
        state.update(active=_current(db, row), always=not once, thread=row["worker"],
                     suspended=_paused(db), until=row["start"] + 900 if once else 0,
                     spent=once and ledger.meta(db, SPENT) != "0")
    elif state["enabled"]:
        state.update(reconfirm=True)
    return state


def configure(db, server, req, editor):
    server.lifecycle._admin(db, server, editor)
    action = req.get("action")
    fields = {"op", "ref", "action"}
    if action == "once":
        fields.update(("thread", "revision"))
    require(action in ("once", "always", "stop") and set(req) == fields)
    verified = server.directory.read(force=True) if action != "stop" else None
    db.execute("BEGIN IMMEDIATE")
    server.lifecycle._admin(db, server, editor)
    require(_ref(db) == req["ref"])
    if action == "stop":
        require(ledger.meta(db, KEY) is not None)
        revoke(db)
    else:
        require(not _paused(db) and verified and server.owner in verified
                and ledger.meta(db, KEY) is None and server.lifecycle.board)
        tid, rev = req.get("thread"), req.get("revision")
        if action == "once":
            require(isinstance(tid, str) and tid in verified)
            _member(db, tid, rev)
        prepare(db)
        epoch = secrets.token_hex(16)
        config = dict(owner=operations.identity(server.owner), tenure=ledger.meta(db, "coordinator-tenure"),
                      epoch=epoch, project=thread_pair._project(verified), worker=tid, revision=rev,
                      after=operations.maximum(db, "desk_notices"), start=int(time.time()))
        ledger.put(db, EPOCH, epoch)
        ledger.put(db, SPENT, "0")
        ledger.put(db, KEY, json.dumps(binding.seal(db, KEY, config)))
        require(_current(db, grant(db)))
    return status(db)


def metadata(db, number):
    if exists(db):
        return db.execute("SELECT * FROM desk_reports WHERE id=?", (number,)).fetchone()


def record(db, number):
    import thread_mail
    prepare(db)
    notice = db.execute("SELECT * FROM desk_notices WHERE id=?", (number,)).fetchone()
    worker = ledger._linked_worker(db, notice["sender"])
    require(not worker["resolved"] and notice["recipient"] == ledger.meta(db, "coordinator"))
    row = grant(db)
    eligible = (_current(db, row) and number > row["after"]
                and row["worker"] in (None, notice["sender"]))
    db.execute("INSERT INTO desk_reports(id,ref,revision,epoch,state) VALUES(?,?,?,?,?)",
               (number, thread_mail._ref(notice), worker["revision"], row["epoch"] if eligible else None,
                "waiting" if eligible else "stored"))


def annotate(db, items):
    """Resolve a bounded page of receipts with at most one volume check."""
    if not items or not exists(db):
        return
    visible = {item["id"]:item for item in items}
    slots = ",".join("?" for _ in visible)
    rows = db.execute("SELECT id,ref,state,epoch,revision FROM desk_reports WHERE id IN ("+slots+")",
                      tuple(visible)).fetchall()
    row = grant(db) if any(r["state"] == "waiting" for r in rows) else None
    for record in rows:
        item = visible[record["id"]]
        if not item.get("kind"):
            item.update(kind="report", delivery=_delivery(db, row, record, item))


def _delivery(db, row, record, item):
    if record["ref"] != item["ref"]:
        return "unconfirmed"
    state = record["state"]
    if state == "waiting":
        try:
            _member(db, item["sender"], record["revision"])
            require(row and row["epoch"] == record["epoch"])
            if row["worker"] and (time.time() >= row["start"] + 900 or ledger.meta(db, SPENT) != "0"):
                state = "canceled"
            elif _paused(db):
                state = "paused"
        except ERRORS:
            state = "canceled"
    return state


def _source(db, row, number, verified=None, *, claimed=False):
    import thread_mail
    record = metadata(db, number)
    notice = db.execute("SELECT * FROM desk_notices WHERE id=?", (number,)).fetchone()
    owner = ledger.meta(db, "coordinator")
    require(_current(db, row, number if claimed else None) and record and notice
            and row["epoch"] == record["epoch"] and number > row["after"]
            and record["ref"] == thread_mail._ref(notice) and notice["recipient"] == owner
            and row["worker"] in (None, notice["sender"]) and notice["reply_to"] is None)
    _member(db, notice["sender"], record["revision"])
    if verified is not None:
        require(owner in verified and notice["sender"] in verified and thread_pair._project(verified) == row["project"])
    return record, notice


def candidates(db, server, row, verified=None):
    if (not _current(db, row) or row != grant(db) or server.chats.hub.active(server.owner)):
        return []
    server.lifecycle._admin(db, server, True)
    slots = operations.capacity(db, server.owner)
    if slots.full or slots.occupied(server.owner):
        return []
    result = []
    for (number,) in db.execute("""SELECT r.id FROM desk_reports r JOIN desk_notices n ON n.id=r.id
            JOIN workers w ON w.id=n.sender AND w.revision=r.revision AND w.resolved=0
            WHERE r.state='waiting' AND r.epoch=? AND r.id>? AND n.recipient=? ORDER BY r.id""",
            (row["epoch"], row["after"], server.owner)):
        try:
            record, notice = _source(db, row, number, verified)
        except ERRORS:
            continue
        result.append(("report", number, notice["sender"], record["ref"]))
        if len(result) == 32:
            break
    return result


def reserve(db, row, item, slot, verified):
    """Commit the claim and the shared capacity slot before any native write."""
    import direct
    _, number, sender, ref = item
    record, notice = _source(db, row, number, verified)
    require(record["ref"] == ref and notice["sender"] == sender)
    ticket = secrets.token_hex(32)
    # The short citation is only disclosed by the verified read, never in the prompt.
    citation = f"Report #{number} · {secrets.token_hex(5)}"
    command = direct._command() + " notify inspect-report " + str(number) + " --ref " + ticket
    text = _local_text("report.prompt").format(command="\n" + command + "\n")
    if row["worker"]:
        ledger.put(db, SPENT, str(number))
    require(db.execute("""UPDATE desk_reports SET state='attempted',slot=?,ticket=?,citation=?,prompt=?
        WHERE id=? AND state='waiting' AND epoch=? AND ref=?""",
        (slot, ticket, citation, operations.identity(text), number, row["epoch"], ref)).rowcount == 1)
    db.commit()
    db.execute("BEGIN IMMEDIATE")
    require(grant(db) == row)
    current, notice = _source(db, row, number, verified, claimed=True)
    require(current["ticket"] == ticket and current["state"] == "attempted" and current["slot"] == slot
            and current["ref"] == ref and notice["sender"] == sender)
    return text


def received(db, slot, state):
    require(db.execute("UPDATE desk_reports SET state=? WHERE slot=? AND state='attempted'",
                       (state, slot)).rowcount == 1)


def inspect(number, ticket):
    """Read just one immutable report under its still-active dispatch receipt."""
    import thread_mail
    path = ledger.DB
    require(not path.parent.is_symlink() and not path.is_symlink() and path.is_file() and path.stat().st_nlink == 1)
    relay.identifier(number)
    with closing(sqlite3.connect(path.absolute().as_uri()+"?mode=ro", uri=True, timeout=2)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        db.execute("BEGIN")
        ledger.check_root(db)
        ledger.require_lead(db)
        owner = ledger.actor()
        record, notice = _source(db, grant(db), number, claimed=True)
        require(record["state"] in ("queued", "started") and ticket == record["ticket"]
                and isinstance(ticket, str) and re.fullmatch("[0-9a-f]{64}", ticket))
        slots = [r for r in operations.active(db, owner) if r["worker"] == operations.identity(owner)]
        require(len(slots) == 1 and slots[0]["id"] == record["slot"] and slots[0]["source"] == "lead-wake"
                and slots[0]["scope"] == "report")
        slot = slots[0]
        require((slot["state"] == "queued" and slot["queueProof"])
                or (record["state"] == "started" and slot["state"] == "running" and slot["turn"]))
        member = ledger._linked_worker(db, notice["sender"])
        item = thread_mail._view(notice, {owner:"Coordinator", member["id"]:member["label"]})
        return dict(item, kind="report", citation=record["citation"], delivery=record["state"])


def started(db, slot, turn):
    if exists(db):
        db.execute("UPDATE desk_reports SET state='started',turn=? WHERE slot=? AND state='queued'",
                   (turn, slot))


def ended(db, slot, state, turn):
    if exists(db):
        result = "verifying" if state == "completed" and turn else "unconfirmed"
        db.execute("""UPDATE desk_reports SET
            state=CASE WHEN turn IS NULL OR turn=? THEN ? ELSE 'unconfirmed' END,turn=?,ticket=NULL
            WHERE slot=? AND state IN ('attempted','queued','started')""", (turn, result, turn, slot))


def _posted(send, owner, record):
    page = send("thread/items/list", dict(threadId=owner, turnId=record["turn"], limit=100,
                sortDirection="asc", deferOutput=dict(commandExecution=True, mcpToolCall=True)), 215)
    require(not page.get("nextCursor") and page.get("threadId", owner) == owner
            and page.get("turnId", record["turn"]) == record["turn"])
    items = []
    for entry in page["data"]:
        item = entry["item"]
        require(entry["turnId"] == record["turn"] and entry.get("threadId", owner) == owner
                and item.get("turnId", record["turn"]) == record["turn"] and item.get("threadId", owner) == owner)
        items.append(item)
    inputs = [x for x in items if x["type"] == "userMessage"]
    replies = [x for x in items if x["type"] == "agentMessage" and x.get("phase") in (None, "final_answer")]
    if len(inputs) != 1 or not replies:
        return False
    parts = inputs[0].get("content")
    text = replies[-1].get("text")
    return (isinstance(parts, list) and len(parts) == 1 and parts[0].get("type") == "text"
            and operations.identity(parts[0]["text"]) == record["prompt"]
            and isinstance(text, str) and record["citation"] in (line.strip() for line in text.splitlines())
            and text.replace(record["citation"], "").strip() != "")


def verify(server, scheduler):
    """Bounded native readback. Never retain an assistant response or reopen a turn."""
    gate = server.lifecycle
    if not gate.lock.acquire(blocking=False):
        return
    try:
        if not scheduler._current(gate):
            return
        with closing(ledger.connect()) as db:
            gate._admin(db, server, True)
            if not exists(db) or _paused(db):
                return
            record = db.execute("SELECT * FROM desk_reports WHERE state='verifying' ORDER BY id LIMIT 1").fetchone()
            if not record:
                return
            row = grant(db)
            record = dict(record)
    finally:
        gate.lock.release()
    posted = False
    if row and row["epoch"] == record["epoch"]:
        try:
            with threads.budget(4, cancel=scheduler.stop_event), threads.connection(experimental=True) as send:
                verified = threads._list(send, Path.cwd(), owner=server.owner)
                with closing(ledger.connect()) as db:
                    gate._admin(db, server, True)
                    _source(db, row, record["id"], verified, claimed=True)
                posted = _posted(send, server.owner, record)
        except ERRORS:
            pass
    with gate.lock:
        if not scheduler._current(gate):
            return
        with closing(ledger.connect()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            gate._admin(db, server, True)
            if _paused(db):
                return
            if not row or row != grant(db) or record["epoch"] != row["epoch"]:
                state = "unconfirmed"
            elif posted:
                _source(db, row, record["id"], verified, claimed=True)
                state = "reported"
            else:
                state = "verifying" if record["checks"] < 2 else "unconfirmed"
            db.execute("""UPDATE desk_reports SET state=?,checks=checks+1
                WHERE id=? AND state='verifying' AND turn=? AND ref=? AND slot=?""",
                (state, record["id"], record["turn"], record["ref"], record["slot"]))
