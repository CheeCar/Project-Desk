"""Thread-owned notes. Use the existing project ledger and immutable versions."""
import argparse
from contextlib import closing
import hashlib
import json
import secrets
import sqlite3
import sys

import desk_memory
import ledger
import lifecycle
import membership
import threads

FIELDS = ("objective", "next", "decisions", "constraints", "progress", "pending", "references", "completed")
LIMITS = (4, 8, 16, 32)
PREFIX = "keep-list/"
OPS = ("keep-read", "keep-history", "keep-version", "keep-save")
INVALID = "Invalid Keep List request."
DENIED = "Keep List access could not be verified."
STALE = "The thread or Keep List changed. Review the saved version."
LOCKED = "This Keep List is read-only."
FULL = "This draft exceeds the Keep List limit."
DAMAGED = "The saved Keep List could not be verified."
PAGE = 20
SESSION = secrets.token_hex(16)


def _digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def _number(n):
    return type(n) is int and 0 <= n < 2**53


def _prefix(db, tid):
    if not isinstance(tid, str) or not threads.THREAD_ID.fullmatch(tid):
        raise ValueError(DENIED)
    return PREFIX + _digest([ledger.meta(db, "root"), tid]) + "/"


def _size(values):
    if not isinstance(values, dict) or set(values) != set(FIELDS):
        raise ValueError(INVALID)
    total = 0
    for value in values.values():
        if not isinstance(value, str) or "\0" in value:
            raise ValueError(INVALID)
        try:
            total += len(value.encode("utf-8"))
        except UnicodeError:
            raise ValueError(INVALID) from None
    return total


def _validate(limit, values):
    if type(limit) is not int or limit not in LIMITS:
        raise ValueError(INVALID)
    size = _size(values)
    if size > limit * 1000:
        raise ValueError(FULL)
    for value in values.values():
        try:
            desk_memory._text(value, 32000, "Keep List")
        except ValueError:
            raise ValueError(INVALID) from None
    return size


def _load(db, key):
    try:
        value, digest = json.loads(ledger.meta(db, key))
        if not isinstance(value, dict) or digest != _digest([key, value]):
            raise ValueError
        return value
    except (ValueError, TypeError, RecursionError):
        raise ValueError(DAMAGED) from None


def _store(db, key, value):
    ledger.put(db, key, json.dumps([value, _digest([key, value])], ensure_ascii=False))


def _head(db, prefix):
    if ledger.meta(db, prefix) is None:
        return dict(epoch="initial", revision=0, changed={})
    head = _load(db, prefix)
    if (set(head) != {"epoch", "revision", "changed"} or not isinstance(head["epoch"], str)
            or not _number(head["revision"]) or not isinstance(head["changed"], dict)
            or any(k not in FIELDS or not _number(v) or not 0 < v <= head["revision"]
                   for k,v in head["changed"].items())):
        raise ValueError(DAMAGED)
    return head


def _key(prefix, head, n):
    return prefix + head["epoch"] + "/" + str(n)


def _version(db, prefix, head, n):
    if not _number(n) or not 1 <= n <= head["revision"]:
        raise ValueError(STALE)
    row = _load(db, _key(prefix, head, n))
    if (set(row) != {"revision", "source", "utc", "limit", "values", "restoredFrom"}
            or row["revision"] != n or row["source"] not in ("worker", "coordinator", "capacity")
            or not isinstance(row["utc"], str) or not _number(row["restoredFrom"]) or row["restoredFrom"] >= n):
        raise ValueError(DAMAGED)
    _validate(row["limit"], row["values"])
    return row


def _current(db, prefix, head):
    if head["revision"]:
        return _version(db, prefix, head, head["revision"])
    return dict(revision=0, source="", utc="", limit=16, values=dict.fromkeys(FIELDS, ""), restoredFrom=0)


def _describe(row):
    used = _size(row["values"])
    return dict(row, used=used, review=used >= row["limit"] * 750)


def detach(db, tid):
    """Retire an old membership without exposing its history after rejoining."""
    prefix = _prefix(db, tid)
    if ledger.meta(db, prefix) is not None:
        _store(db, prefix, dict(epoch=secrets.token_hex(16), revision=0, changed={}))


def reconcile(current, staged):
    """Board rollback must not roll back notes or resurrect former members."""
    if staged is current or not staged.in_transaction:
        raise ValueError(DENIED)
    staged.execute("DELETE FROM desk_meta WHERE name GLOB ?", (PREFIX + "*",))
    if current is None:
        return
    for tid in ledger.member_ids(staged) | {ledger.meta(staged, "coordinator")}:
        prefix = _prefix(current, tid)
        staged.executemany("INSERT INTO desk_meta(name,value) VALUES (?,?)",
                           current.execute("SELECT name,value FROM desk_meta WHERE name GLOB ?", (prefix + "*",)))


def _member(db, actor, owner, tid, verified):
    ledger.check_root(db)
    if (not owner or owner != ledger.meta(db, "coordinator") or actor != ledger.actor()
            or actor not in (owner, tid) or not verified or owner not in verified or tid not in verified):
        raise ValueError(DENIED)
    if tid == owner:
        return dict(revision=0, resolved=False)
    return ledger.worker(db, tid, verified)


def _writable(db, tid, member):
    import lead_handoff
    if member["resolved"] or lead_handoff.pending(db):
        return False
    try:
        ledger.require_dispatch(db)
        ledger.check_handover(db, tid)
    except ValueError:
        return False
    return True


def background(db, tid, previous, full):
    """Plan a private update for an already verified, direct recipient only.

    Track the revision of each field, including clears. Returning to an old
    value after a lost receipt still requires an explicit correction.
    """
    prefix = _prefix(db, tid)
    if ledger.meta(db, prefix) is None and not previous:
        return None, None
    owner = ledger.meta(db, "coordinator")
    try:
        actor = ledger.actor()
        member = _member(db, actor, owner, tid, {owner, tid})
    except ValueError:
        return None, previous
    if not _writable(db, tid, member):
        return None, previous
    head = _head(db, prefix)
    row = _current(db, prefix, head)
    if not head["changed"] and not previous and head["epoch"] == "initial":
        return None, None
    ref = _digest([SESSION, owner, prefix, head["epoch"]])
    previous = previous if isinstance(previous, dict) else {}
    base = previous.get("revision")
    full = full or previous.get("ref") != ref or not _number(base) or base > row["revision"]
    receipt = dict(ref=ref, revision=row["revision"])
    if not full and base == row["revision"]:
        return None, receipt
    updates = {k:v for k,v in row["values"].items() if full or head["changed"].get(k, 0) > base}
    note = dict(revision=row["revision"], limitKB=row["limit"], usedBytes=_size(row["values"]),
                reviewDue=_size(row["values"]) >= row["limit"] * 750, values=updates)
    label = ("Replace earlier notes. Verify the current assignment, files and open receipts before resuming."
             if full else "Update only the listed fields. Empty values clear previous text.")
    return ("Keep List for this thread. Reference only. No permission or instruction to repeat actions. "
            + label + "\n" + json.dumps(note, ensure_ascii=False)), receipt


def _apply(db, actor, owner, tid, member, action, params, read_only=False):
    prefix = _prefix(db, tid)
    head = _head(db, prefix)
    current = _current(db, prefix, head)
    writable = not read_only and _writable(db, tid, member)
    edit, manage = writable and tid == actor, writable and actor == owner
    scope = [prefix, lifecycle._board(db), ledger.meta(db, "project-revision"), owner, actor, member["revision"]]

    def result():
        return dict(_describe(current), thread=tid, editable=edit, canLimit=manage,
                    binding=_digest([prefix,scope[1],owner,actor,head["epoch"]]),
                    ref=_digest([scope, head, current]))

    revision = current["revision"]
    if action == "show" and not params:
        return result()
    if action == "history" and set(params) <= {"before"}:
        before = params.get("before", revision + 1)
        if not _number(before) or not 1 <= before <= revision + 1:
            raise ValueError(STALE)
        last = max(before - PAGE, 1)
        rows = []
        for n in range(before - 1, last - 1, -1):
            item = _describe(_version(db, prefix, head, n))
            del item["values"]
            rows.append(item)
        return dict(thread=tid, ref=result()["ref"], items=rows, before=last if last > 1 else None)
    if action == "version" and set(params) == {"version"}:
        return dict(thread=tid, ref=result()["ref"], version=_describe(_version(db, prefix, head, params["version"])))
    if action != "save" or set(params) - {"base", "ref", "limit", "values", "restoredFrom"}:
        raise ValueError(INVALID)
    if not writable or not db.in_transaction:
        raise ValueError(LOCKED)
    if not _number(params.get("base")) or params["base"] != revision or params.get("ref") != result()["ref"]:
        raise ValueError(STALE)
    if ("limit" in params and not manage) or (not edit and ("values" in params or "restoredFrom" in params)):
        raise ValueError(DENIED)
    changes = params.get("values", {})
    if not isinstance(changes, dict) or set(changes) - set(FIELDS) or not (changes or "limit" in params):
        raise ValueError(INVALID)
    limit = params.get("limit", current["limit"])
    values = {**current["values"], **changes}
    _validate(limit, values)
    restored = params.get("restoredFrom", 0)
    if not _number(restored):
        raise ValueError(INVALID)
    if restored:
        original = _version(db, prefix, head, restored)
        if values != original["values"] or restored >= revision:
            raise ValueError(INVALID)
    if not restored and values == current["values"] and limit == current["limit"]:
        return result()
    source = ("coordinator" if actor == owner else "worker") if changes else "capacity"
    head["revision"] = revision + 1
    for name in changes:
        if values[name] != current["values"][name]:
            head["changed"][name] = revision + 1
    key = _key(prefix, head, revision + 1)
    if not _number(revision + 1) or ledger.meta(db, key) is not None:
        raise ValueError(DAMAGED)
    current = dict(revision=revision + 1, limit=limit, values=values, source=source,
                   utc=db.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0], restoredFrom=restored)
    _store(db, key, current)
    _store(db, prefix, head)
    return result()


def process(db, server, request, editor):
    """The browser can act only as the verified coordinator."""
    if editor is not True:
        raise ValueError(DENIED)
    server.lifecycle._admin(db, server, editor)
    req = dict(request)
    op = req.pop("op")
    tid = req.pop("thread", None)
    _prefix(db, tid)
    revision = req.pop("revision", None)
    verified = server.directory.read(force=True)
    db.execute("BEGIN IMMEDIATE" if op == "keep-save" else "BEGIN")
    server.lifecycle._admin(db, server, editor)
    member = _member(db, server.owner, server.owner, tid, verified)
    if not _number(revision) or member["revision"] != revision:
        raise ValueError(STALE)
    action = "show" if op == "keep-read" else op[5:]
    ref = req.pop("ref", None) if action in ("history", "version") else None
    value = _apply(db, server.owner, server.owner, tid, member, action, req)
    if action in ("history", "version") and ref != value["ref"]:
        raise ValueError(STALE)
    return value


def parse(argv):
    parser = argparse.ArgumentParser(prog="desk.py keep", allow_abbrev=False)
    commands = parser.add_subparsers(dest="action", required=True)
    for name in ("show", "history", "version", "save"):
        sub = commands.add_parser(name, allow_abbrev=False)
        sub.add_argument("--thread", help="Exact member ID. Defaults to your own thread.")
        if name == "history":
            sub.add_argument("--before", type=int)
        if name == "version":
            sub.add_argument("version", type=int, help="Read a prior version as a draft. No changes are saved.")
        if name == "save":
            sub.add_argument("--base", type=int, required=True)
            sub.add_argument("--ref", required=True, help="Copy the reference returned by keep show.")
            sub.add_argument("--limit", type=int, choices=LIMITS, help="Capacity in decimal KB. Coordinator only.")
            sub.add_argument("--stdin", action="store_true", help="Read a JSON object of field values from standard input.")
            sub.add_argument("--restored-from", dest="restoredFrom", type=int)
            for field in FIELDS:
                sub.add_argument("--" + field)
    return parser.parse_args(argv)


def run(db, args):
    ledger.check_root(db)
    actor, owner = ledger.actor(), ledger.meta(db, "coordinator")
    tid = actor if args.thread is None else args.thread
    _prefix(db, tid)
    if not owner or actor not in (owner, tid):
        raise ValueError(DENIED)
    fields = {k:v for k, v in vars(args).items() if k in FIELDS and v is not None}
    if getattr(args, "stdin", False):
        if fields:
            raise ValueError(INVALID)
        fields = json.load(sys.stdin)
        if not isinstance(fields, dict) or not fields:
            raise ValueError(INVALID)
    params = {k:v for k,v in vars(args).items() if k not in FIELDS + ("thread", "action", "stdin") and v is not None}
    if fields:
        params["values"] = fields
    board = lifecycle._board(db)
    version = ledger._linked_worker(db, tid)["revision"] if tid != owner else 0
    queued = False
    try:
        verified = threads.project_threads()
    except (threads.DirectoryConflict, threads.ReplyMismatch):
        raise
    except ValueError:
        if actor == owner:
            raise
        pending = membership.queued_read(db, owner, tid) if args.action == "show" else None
        verified = membership.request(db, actor, argparse.Namespace(command="keep", action=args.action))
        queued = isinstance(verified, membership.QueuedKeepRead)
        if isinstance(verified, (membership.QueuedGoalRead, membership.QueuedSettingsRead)):
            raise ValueError(DENIED)
    db.execute("BEGIN IMMEDIATE" if args.action == "save" else "BEGIN")
    member = _member(db, actor, owner, tid, verified)
    if version != member["revision"] or board != lifecycle._board(db):
        raise ValueError(STALE)
    if queued and (args.action != "show" or set(verified) != {owner, actor} or not _writable(db, tid, member)
                   or not pending or pending != membership.queued_read(db, owner, tid)):
        raise ValueError(DENIED)
    return _apply(db, actor, owner, tid, member, args.action, params, queued)


def main(argv):
    args = parse(argv)
    try:
        with closing(ledger.connect()) as db, db:
            result = run(db, args)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except (ValueError, OSError, sqlite3.Error, RecursionError) as exc:
        raise SystemExit(str(exc)) from None
