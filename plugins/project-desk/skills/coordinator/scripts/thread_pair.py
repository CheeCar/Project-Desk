"""One explicitly selected worker pair. Never a grant for tasks or general notices."""
from desk_catalog import native as _local_text
import hashlib
import json
import math
import os
import re
import secrets
import stat

import ledger
import library_fs
import lifecycle
import operations
import threads

KEY = "worker-question-pair"
EPOCH = "worker-question-epoch"
STALE = _local_text("thread_pair.stale")
_LEGACY = {"board", "owner", "project", "epoch", "threads", "revisions", "after"}


def _project(verified):
    project=getattr(verified,"account_project",...)
    if project is not None and (not isinstance(project,str) or not project.strip()):
        raise ValueError(STALE)
    return operations.identity(json.dumps(project))


def _version(db):
    binding=[lifecycle._board(db),ledger.meta(db,"root"),ledger.meta(db,"coordinator"),
             ledger.meta(db,"project-revision"),ledger.meta(db,EPOCH),ledger.meta(db,KEY)]
    return hashlib.sha256(json.dumps(binding,ensure_ascii=True).encode()).hexdigest()


def revoke(db,tid=None):
    raw=ledger.meta(db,KEY)
    if raw is not None and (tid is None or tid in raw):
        db.execute("DELETE FROM desk_meta WHERE name=?",(KEY,))
        ledger.put(db,EPOCH,secrets.token_hex(16))


def _workers(db,ids,revisions,verified):
    if (not isinstance(ids,list) or len(ids)!=2 or not isinstance(revisions,list) or len(revisions)!=2
            or not all(isinstance(t,str) and threads.THREAD_ID.fullmatch(t) for t in ids)
            or ids[0].lower()==ids[1].lower() or not all(type(n) is int for n in revisions)):
        raise ValueError(STALE)
    for tid,rev in zip(ids,revisions):
        row=ledger.worker(db,tid,verified)
        if row["revision"]!=rev or row["resolved"]:
            raise ValueError(STALE)
        ledger.check_handover(db,tid)


def _unique(items):
    row = dict(items)
    if len(items) != len(row):
        raise ValueError(STALE)
    return row


def _birth(entry):
    value = getattr(entry, "st_birthtime", None)
    if type(value) in (float, int) and math.isfinite(value) and value > 0:
        return float(value).hex()


def _proof(db, row, current):
    return board_proof(db, current, {key: row[key] for key in _LEGACY if key != "board"})


def board_proof(db, current, binding):
    """Pin the original directory. Opening and closing SQLite's file can drop process locks."""
    if current[0] != current[2]:
        return None
    fd = os.open(ledger.FOLDER, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        folder = os.fstat(fd)
        entry = os.stat(ledger.DB.name, dir_fd=fd, follow_symlinks=False)
        root = os.stat(".")
        if ((folder.st_dev, folder.st_ino, entry.st_dev, entry.st_ino) != current
                or not stat.S_ISDIR(folder.st_mode) or not stat.S_ISREG(entry.st_mode)
                or entry.st_nlink != 1 or lifecycle._board(db) != current):
            raise ValueError(STALE)
        volume = library_fs._volume_uuid(fd)
        files = [(item.st_ino, _birth(item)) for item in (root, folder, entry)]
        if (root.st_dev != folder.st_dev or not all(ino and birth for ino, birth in files)
                or not isinstance(volume, str) or not re.fullmatch("[0-9a-f]{32}", volume)
                or not int(volume, 16)):
            return None
        # Only the device number can vary. Keep the original grant and message
        # boundary intact across remounts, without caching a volume by device.
        evidence = [1, str(ledger.DB.absolute()), volume, files, binding]
        if lifecycle._board(db) != current:
            raise ValueError(STALE)
        return operations.identity(json.dumps(evidence, sort_keys=True))
    finally:
        os.close(fd)


def _bound(db, raw):
    try:
        row = json.loads(raw, object_pairs_hook=_unique)
        old = row["board"]
        current = lifecycle._board(db)
        if (not isinstance(old, list) or len(old) != 4 or any(type(n) is not int for n in old)
                or not re.fullmatch("[0-9a-f]{32}", row["epoch"])
                or not re.fullmatch("[0-9a-f]{64}", row["project"])):
            return None
        if row.keys() == _LEGACY:
            return row if tuple(old) == current else None
        if (row.keys() == _LEGACY | {"format", "proof"} and type(row["format"]) is int
                and row["format"] == 1 and isinstance(row["proof"], str)
                and old[0] == old[2] and tuple(old[1::2]) == current[1::2]
                and row["proof"] == _proof(db, row, current)):
            return row
    except (ValueError, KeyError, TypeError, OSError, RecursionError):
        return None


def grant(db,verified=None):
    """Recheck ownership, the board incarnation and both identities at use time."""
    raw=ledger.meta(db,KEY)
    if not raw:
        return None
    try:
        import lead_handoff
        ledger.check_root(db)
        owner=ledger.meta(db,"coordinator")
        row=_bound(db,raw)
        if (not row
                or not owner or row["owner"]!=owner or owner in row["threads"]
                or not isinstance(row["epoch"],str) or not row["epoch"] or row["epoch"]!=ledger.meta(db,EPOCH)
                or type(row["after"]) is not int or not 0<=row["after"]<2**63 or lead_handoff.pending(db)):
            return None
        if verified is not None and (owner not in verified or _project(verified)!=row["project"]):
            return None
        _workers(db,row["threads"],row["revisions"],verified if verified is not None else row["threads"])
        return row
    except (ValueError,KeyError,TypeError,OSError,RecursionError):
        return None


def active(db,verified=None):
    owner=ledger.meta(db,"coordinator")
    if (not owner or os.getenv("CODEX_THREAD_ID")!=owner or ledger.project_state(db)!="active"
            or not ledger.dispatch_allowed(db)):
        return None
    return grant(db,verified)


def establish_identity(db, server):
    """Enrich a still-valid exact grant at coordinator startup, never at first use."""
    if not ledger.meta(db, KEY) or not server.owner or os.getenv("CODEX_THREAD_ID") != server.owner:
        return
    row = active(db)
    if not row or "format" in row or row["owner"] != server.owner:
        return
    board = tuple(row["board"])
    try:
        proof = _proof(db, row, board)
    except OSError:
        return
    if not proof:
        return
    verified = server.directory.read(force=True)
    if not verified:
        return
    db.execute("BEGIN IMMEDIATE")
    server.lifecycle.check_board(db)
    ledger.require_lead(db)
    if active(db, verified) != row:
        return
    try:
        if _proof(db, row, board) != proof:
            return
    except OSError:
        return
    ledger.put(db, KEY, json.dumps(dict(row, format=1, proof=proof)))


def summary(db,workers,verified,wake=None):
    ledger.require_lead(db)
    raw=ledger.meta(db,KEY)
    enabled=raw is not None
    row=grant(db) if enabled else None
    available={w["id"] for w in workers if not any(w.get(k) for k in
        ("resolved","unavailable","nativeArchived","archived","transferring"))}
    ids=row["threads"] if row else []
    visible=[tid for tid in ids if tid in available]
    live=bool(row and len(visible)==2 and verified and active(db,verified))
    state=dict(ref=_version(db),enabled=enabled,active=live,threads=visible,
               reconfirm=enabled and not row and not _bound(db,raw),
               after=row["after"] if row else None)
    if live and getattr(wake,"pair_wait",None):
        with wake.lock:
            state["waiting"]={str(n):reason for (epoch,n),reason in wake.pair_wait.items()
                              if epoch==row["epoch"]}
    return state


def configure(db,server,req,editor):
    import lead_handoff
    server.lifecycle._admin(db,server,editor)
    action=req.get("action")
    fields={"op","ref","action"}
    if action=="enable":
        fields.update(("threads","revisions"))
    if action not in ("enable","stop") or set(req)!=fields:
        raise ValueError(STALE)
    verified=server.directory.read(force=True) if action=="enable" else None
    db.execute("BEGIN IMMEDIATE")
    server.lifecycle._admin(db,server,editor)
    if _version(db)!=req["ref"]:
        raise ValueError(STALE)
    if action=="stop":
        revoke(db)
    else:
        ledger.require_dispatch(db)
        if (ledger.meta(db,KEY) is not None or not verified or server.owner not in verified
                or lead_handoff.pending(db) or not server.lifecycle.board):
            raise ValueError(STALE)
        ids,revs=req["threads"],req["revisions"]
        _workers(db,ids,revs,verified)
        project=_project(verified)
        epoch=secrets.token_hex(16)
        # Serialize the boundary with notice creation. A late reply to an
        # earlier question must never inherit this authorization.
        row=dict(board=list(lifecycle._board(db)),owner=server.owner,project=project,
                 epoch=epoch,threads=ids,revisions=revs,after=operations.maximum(db,"desk_notices"))
        proof=_proof(db,row,tuple(row["board"]))
        if proof:
            row.update(format=1,proof=proof)
        ledger.put(db,EPOCH,epoch)
        ledger.put(db,KEY,json.dumps(row))
    return dict(enabled=action=="enable",ref=_version(db))


def eligible(db,row):
    """Only direct questions for this exact pair, or their original return path."""
    if not row:
        return
    import direct
    if not direct.exists(db):
        return
    a,b=row["threads"]
    return db.execute("""SELECT d.id,d.ref,d.kind,n.sender,n.recipient,w.revision
        FROM desk_direct d JOIN desk_notices n ON n.id=d.id JOIN workers w ON w.id=n.recipient
        WHERE d.id>? AND d.wake IS NULL AND ((n.sender=? AND n.recipient=?) OR
        (n.sender=? AND n.recipient=?)) AND w.resolved=0 AND
        ((d.kind='ask' AND d.parent IS NULL AND NOT EXISTS(SELECT 1 FROM desk_direct r WHERE r.parent=d.id))
        OR (d.kind='answer' AND d.parent>? AND n.reply_to=d.parent))
        ORDER BY d.id LIMIT 32""",(row["after"],a,b,b,a,row["after"]))


def pending(db):
    if not ledger.meta(db,KEY):
        return False
    rows=eligible(db,active(db))
    return rows is not None and rows.fetchone() is not None


def validate(db,row,verified,item):
    if active(db,verified)!=row or {item["sender"],item["recipient"]}!=set(row["threads"]):
        raise ValueError(STALE)
    source=item if item.get("kind")=="ask" else item.get("original",{})
    if (source.get("kind")!="ask" or source["id"]<=row["after"] or
            item["kind"] not in ("ask","answer") or item["id"]<=row["after"]):
        raise ValueError(STALE)


def check_turn(db,actor,args,people,verified=None):
    """An active direct turn only owns its exact message, even with directory access."""
    import pair_queue
    import thread_mail
    owner=ledger.meta(db,"coordinator")
    blocked=_local_text("thread_pair.blocked")
    if isinstance(verified,pair_queue.BoundMail) or getattr(args,"paired",False):
        slots=[row for row in operations.active(db,owner) if row["worker"]==operations.identity(actor)]
        if (not isinstance(verified,pair_queue.BoundMail) or len(slots)!=1 or slots[0]["id"]!=verified.slot
                or args.command not in ("show","reply")
                or pair_queue.parse(slots[0])[:2]!=(args.id,getattr(args,"ref",None))):
            raise ValueError(blocked)
        pair_queue.authorize(db,slots[0],actor,verified,verified.turn,args.command=="reply")
        return
    if actor==owner:
        return
    turns=[r["turn"] for r in operations.active(db,owner)
           if r["source"]=="direct" and r["worker"]==operations.identity(actor)]
    if not turns:
        return
    if (len(turns)!=1 or not turns[0] or args.command not in ("show","reply")
            or not getattr(args,"ref",None)):
        raise ValueError(blocked)
    import direct
    item=thread_mail._item(db,actor,args.id,people)
    if (item["recipient"]!=actor or item["ref"]!=args.ref or item.get("delivery")!="sent"
            or item.get("wakeTurn")!=turns[0] or args.command=="reply" and item["kind"]!="ask"):
        raise ValueError(blocked)
    extra=json.loads(direct._meta(db,args.id)["extra"])
    if "pairEpoch" in extra:
        row=grant(db)
        if not row or row["epoch"]!=extra["pairEpoch"] or not ledger.dispatch_allowed(db):
            raise ValueError(blocked)
