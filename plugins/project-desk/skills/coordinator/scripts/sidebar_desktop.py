"""Coordinator-only handoff between the service and the Codex desktop tools.

The host supplies a fresh projection of its directory, never a success flag.
No host call runs under a database transaction. A move is issued at most once
per check, and only a matching directory readback completes the receipt.
"""
import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import secrets
import sqlite3
import sys
import time

import away
from desk_catalog import native as _local_text
import ledger
import sidebar
import threads

TTL = 90
STALE = _local_text("sidebar.desktop_stale")
EVIDENCE = _local_text("sidebar.desktop_evidence")
GROUP = _local_text("sidebar.desktop_group")
SERVICE = _local_text("sidebar.desktop_service")


def require(ok, reason=EVIDENCE):
    if not ok:
        raise ValueError(reason)


def digest(*data):
    return hashlib.sha256(json.dumps(data, separators=(",", ":"), sort_keys=True).encode()).hexdigest()


def pending(db):
    ledger.check_root(db)
    ledger.require_lead(db)
    if not ledger.meta(db, sidebar.LINK):
        return []
    result = []
    for worker in ledger.members(db):
        state = sidebar._status(db, worker)
        if state in sidebar.OUTSTANDING:
            result.append(dict(thread=worker["id"], revision=worker["revision"],
                               resolved=bool(worker["resolved"]), sidebar=state))
    return result


def _id(value):
    require(isinstance(value, str) and 0 < len(value) <= 512 and value.strip() == value
            and value.isprintable())
    return value


def _obs(data, plan):
    """Check exact, bounded projections. Never compare a desktop ID to a CLI project ID."""
    require(isinstance(data, dict) and set(data) == {"projects", "history", "sections", "pinnedThreads"})
    require(all(isinstance(rows, list) for rows in data.values()))
    tid = plan["thread"]
    require(len(data["projects"]) == 1 and len(data["history"]) == 2)
    project, = data["projects"]
    require(set(project) == {"hostId", "id", "root", "local"} and project["local"] is True
            and project["root"] == str(Path.cwd()))
    host, pid = _id(project["hostId"]), _id(project["id"])
    require(host == "local")
    require({r["id"] for r in data["history"]} == {plan["owner"], tid})
    for row in data["history"]:
        require(set(row) == {"id", "source", "hostId", "projectId", "archived"}
                and row["hostId"] == host and row["source"] == "codex"
                and row["projectId"] == pid and row["archived"] is False)

    # The host checks all sections, then projects only matching sections and pins.
    # Absence from the page of recent conversations alone has no meaning.
    require(not data["pinnedThreads"], _local_text("sidebar.placement_2"))
    targets, seen, positions = [], set(), []
    for section in data["sections"]:
        require(set(section) == {"id", "name", "threadIds"}, GROUP)
        sid, name = _id(section["id"]), _id(section["name"])
        require(sid not in seen and sid.casefold() not in ("pinned", "threads", "chats", "projects", "agents"), GROUP)
        seen.add(sid)
        if name == plan["name"]:
            targets.append(sid)
        ids = section["threadIds"]
        require(ids in ([], [tid]), GROUP)
        if ids:
            positions.append(sid)
    require(len(targets) == 1, GROUP)
    target, = targets
    require(positions in ([], [target]), _local_text("sidebar.placement_2"))
    return host, target, digest(host, pid, target), bool(positions)


def _snapshot(db, tid, revision):
    sidebar._available(db, tid)
    row = ledger.worker(db, tid, {tid})
    require(type(revision) is int and row["revision"] == revision, STALE)
    state = sidebar._status(db, row)
    require(state in sidebar.DESKTOP, STALE)
    raw = ledger.meta(db, sidebar.LINK)
    require(raw, STALE)
    link = json.loads(raw)
    owner = ledger.actor()
    require(link["owner"] == owner, STALE)
    plan = dict(owner=owner, thread=tid, revision=revision, resolved=bool(row["resolved"]),
                sidebar=state, root=str(Path.cwd()), name=link["name"])
    scope = digest(away.scope(db, owner, True), raw, plan, ledger.meta(db, sidebar._key(tid)),
                   ledger.meta(db, "project-revision"), ledger.meta(db, sidebar.DESKTOP_LINK))
    return plan, link, scope


def _service(link, plan):
    with threads.connection(experimental=True) as rpc:
        require(sidebar._section(rpc, link["name"]) == link["id"], SERVICE)
        tid = plan["thread"]
        sidebar._idle(rpc, tid)
        placed, project = sidebar._placement(rpc, tid, link, 102)
        require(placed == plan["resolved"], SERVICE)
        return project


def _ref(scope, project, expires):
    return f"{expires}." + digest("desktop", scope, project, expires)


def check(db, tid, revision, *, ref=None, data=None, allow_move=False, retry=False):
    require(not db.in_transaction and isinstance(tid, str) and threads.THREAD_ID.fullmatch(tid), STALE)
    with sidebar._exclusive():
        with db:
            db.execute("BEGIN")
            plan, link, scope = _snapshot(db, tid, revision)
        if ref is not None:
            require(isinstance(ref, str) and re.fullmatch(r"[0-9]{1,12}\.[0-9a-f]{64}", ref), STALE)
            host, target, binding, placed = _obs(data, plan)
        project = _service(link, plan)
        with db:
            db.execute("BEGIN IMMEDIATE" if ref is not None else "BEGIN")
            require(_snapshot(db, tid, revision)[2] == scope, STALE)
            now = int(time.time())
            if ref is None:
                return dict(plan, ref=_ref(scope, project, now + TTL))
            until = int(ref.split(".")[0])
            require(now < until <= now + TTL and ref == _ref(scope, project, until), STALE)
            require(ledger.meta(db, sidebar.DESKTOP_LINK) in (None, binding), GROUP)
            key = sidebar._key(tid)
            if placed == plan["resolved"]:
                ledger.put(db, sidebar.DESKTOP_LINK, binding)
                proof = sidebar._stamp(db, ledger.worker(db, tid, {tid}))
                ledger.put(db, key, f"{revision}/verified/{proof}")
                return dict(plan, sidebar="verified")
            if not (allow_move or retry):
                return plan
            # A lost response never supplies a second move. A known, unsuccessful
            # attempt requires a fresh inspection and an explicit retry after expiry.
            require(retry == (plan["sidebar"] == "checking") and not (allow_move and retry), STALE)
            sidebar.guard_moves(db, tid)
            ledger.put(db, sidebar.DESKTOP_LINK, binding)
            expires = now + TTL
            ledger.put(db, key, f"{revision}/checking/{expires}/" + secrets.token_hex(16))
            updated = _snapshot(db, tid, revision)[2]
            return dict(plan, sidebar="checking", ref=_ref(updated, project, expires),
                        move=dict(threadId=tid, source="codex", hostId=host,
                                  sectionId=target if plan["resolved"] else None))


def _unique(pairs):
    data = dict(pairs)
    require(len(data) == len(pairs))
    return data


def main(argv):
    parser = argparse.ArgumentParser(prog="desk.py sidebar-desktop",
                                     description=_local_text("sidebar.desktop_help"), allow_abbrev=False)
    sub = parser.add_subparsers(dest="op", required=True)
    sub.add_parser("pending")
    for name in ("inspect", "check"):
        p = sub.add_parser(name, allow_abbrev=False)
        p.add_argument("thread")
        p.add_argument("--revision", type=int, required=True)
    p.add_argument("--ref", required=True)
    mode = p.add_mutually_exclusive_group()
    mode.add_argument("--allow-move", action="store_true")
    mode.add_argument("--retry-move", action="store_true")
    args = parser.parse_args(argv)
    try:
        with closing(ledger.connect()) as db:
            if args.op == "pending":
                with db:
                    db.execute("BEGIN")
                    result = pending(db)
            elif args.op == "inspect":
                result = check(db, args.thread, args.revision)
            else:
                data = sys.stdin.read(131073)
                require(0 < len(data) <= 131072)
                result = check(db, args.thread, args.revision, ref=args.ref,
                               data=json.loads(data, object_pairs_hook=_unique),
                               allow_move=args.allow_move, retry=args.retry_move)
    except ValueError as exc:
        parser.error(exc.args[0] if exc.args and hasattr(exc.args[0], "key") else EVIDENCE)
    except (OSError, EOFError, RuntimeError, sqlite3.Error, KeyError, TypeError, AttributeError):
        parser.error(EVIDENCE)
    print(json.dumps(result, ensure_ascii=False))
