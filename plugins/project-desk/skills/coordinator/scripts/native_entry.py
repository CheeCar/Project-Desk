"""Connect one explicitly requested local desktop thread to its original board.

The host owns creation. A reservation grants one opportunity to ask the host,
never a second send. This module makes only read calls to the native service.
"""
import argparse
from contextlib import closing
import json
from pathlib import Path
import re
import secrets
import sqlite3
import time

import away
import contextdesk
from desk_catalog import native as text
import lead_handoff
import ledger
import live
import manual_launch
import model_defaults
import native_compaction
import operations
import settings
import threads


class Refused(ValueError):
    """Only fixed, user-facing diagnostics leave this boundary."""


def require(ok, reason="native_entry.changed"):
    if not ok:
        raise Refused(text(reason))


def digest(*parts):
    return operations.identity(json.dumps(parts, sort_keys=True, separators=(",", ":")))


def _exists(db):
    return db is not None and settings._exists(db, "desk_native_entries")


def _prepare(db):
    # No credentials, conversation text, paths or host project IDs. The public
    # reference in the first message is a correlation value, never authority.
    db.execute("""CREATE TABLE IF NOT EXISTS desk_native_entries(
        nonce TEXT PRIMARY KEY NOT NULL, ref TEXT UNIQUE NOT NULL,
        scope TEXT, target TEXT, plan TEXT, created INTEGER, state TEXT NOT NULL,
        worker TEXT, first_turn TEXT)""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS desk_one_native_entry
                  ON desk_native_entries(state) WHERE state='pending'""")


def reconcile(current, saved):
    """Keep spent keys from both boards. Never revive a host call or a pending grant."""
    if not _exists(saved) and not _exists(current):
        return
    _prepare(saved)
    saved.execute("""UPDATE desk_native_entries SET state='closed',scope=NULL,target=NULL,
                     plan=NULL,worker=NULL,first_turn=NULL""")
    if _exists(current):
        for nonce, ref in current.execute("SELECT nonce,ref FROM desk_native_entries"):
            saved.execute("""INSERT INTO desk_native_entries(nonce,ref,state) VALUES(?,?,'closed')
                             ON CONFLICT(nonce) DO NOTHING""", (nonce, ref))


def _find(db, nonce):
    if not _exists(db):
        return None
    if nonce is None:
        return db.execute("SELECT * FROM desk_native_entries WHERE state='pending'").fetchone()
    return db.execute("SELECT * FROM desk_native_entries WHERE nonce=?", (nonce,)).fetchone()


def _result(state, **fields):
    return dict(state=state, canCreate=False, workDispatched=False, **fields)


def _status(db, row, scope):
    if row is None:
        return _result("absent")
    state = row["state"]
    require(state in ("pending", "registered", "closed"))
    if state != "closed" and row["scope"] != scope:
        state = "stale"
    elif state == "registered" and not any(not w["resolved"] and digest(w["id"]) == row["worker"]
                                           for w in ledger.members(db)):
        state = "inactive"
    return _result(state, ref=row["ref"], idRecorded=bool(row["worker"]), localOnly=True)


def _authority(db, owner, *, read=False):
    # No manual panel session, worker claim or account label grants this role.
    ledger.check_root(db)
    require(ledger.actor() == owner == ledger.meta(db, "coordinator"), "native_entry.lead")
    if not read:
        ledger.require_dispatch(db)
        require(not lead_handoff.pending(db), "native_entry.handoff")
    return away.scope(db, owner, True)


def _options(db):
    policy = contextdesk._policy(db)
    worker = contextdesk.effective(policy, "worker")
    contextdesk._validate(worker)
    return dict(defaults=model_defaults.read(db), context=contextdesk.start_config(db),
                contextRevision=policy["revision"], revision=settings._revision(db),
                projectRevision=ledger.meta(db, "project-revision"), execution=operations.policy(db))


def _capacity(db, owner):
    require(not operations.capacity(db, owner).full, "native_entry.capacity")
    if manual_launch._exists(db):
        require(not db.execute("SELECT 1 FROM desk_manual_launches WHERE stage IN " +
                               manual_launch.OPEN).fetchone(), "native_entry.unsettled")


def _eligible(db, tid, row):
    ledger._check_worker_id(db, tid)
    require(not ledger.was_deleted(db, tid) and not ledger.former_coordinator(db, tid))
    ledger.check_handover(db, tid)
    existing = db.execute("SELECT id,resolved FROM workers WHERE id=? COLLATE NOCASE", (tid,)).fetchone()
    if row["state"] == "registered":
        require(row["worker"] == digest(tid) and existing and not existing["resolved"]
                and tid in ledger.member_ids(db), "native_entry.inactive")
    else:
        # A removed or legacy worker can still have a workers row. Never
        # reactivate it and never reset an existing member's preferences.
        require(row["state"] == "pending" and existing is None, "native_entry.inactive")
        require(row["worker"] in (None, digest(tid)))
        ledger.check_unsettled(db, tid)


def _binding(info, tid, project):
    require(isinstance(info, dict) and "projectId" in info and info["projectId"] == project)
    require(project is None or isinstance(project, str) and project.strip() == project and project)
    require(info.get("source") in ("cli", "vscode", "appServer") and info.get("ephemeral") is False
            and info.get("archived", False) is False and not info.get("forkedFromId")
            and not info.get("forkedFrom") and threads.independent(info))
    live.check_identity(info, tid, project)
    environments = info.get("environments")
    if environments is not None:
        require(isinstance(environments, list) and len(environments) == 1)
        environment = environments[0]
        require(environment["environmentId"] == "local" and
                Path(environment["cwd"]).is_absolute() and Path(environment["cwd"]).resolve() == Path.cwd())


def _lookup(send, tid, archived=False):
    result = send("thread/list", dict(cwd=str(Path.cwd()), limit=1, modelProviders=[],
                  sourceKinds=["cli", "vscode", "appServer"], includedThreadIds=[tid],
                  currentAccountOnly=True, archived=archived, useStateDbOnly=True), 721+int(archived))
    rows = result["data"]
    require(result.get("threadId", tid) == tid and isinstance(rows, list) and len(rows) <= 1
            and not result.get("nextCursor"))
    if not rows:
        return None
    require(rows[0]["id"] == tid)
    return rows[0]


def _read(send, tid, listed, project):
    _binding(listed, tid, project)
    response = send("thread/read", dict(threadId=tid, includeTurns=False), 723)
    require(response.get("threadId", tid) == tid)
    info = response["thread"]
    _binding(info, tid, project)
    for field in ("createdAt", "source", "sessionId"):
        require(listed.get(field) == info.get(field))
    return info


def _owner(send, owner):
    listed = _lookup(send, owner)
    require(listed is not None, "native_entry.lead")
    project = listed["projectId"]
    _read(send, owner, listed, project)
    return project


def _settings(send, options):
    choice, context = options["defaults"]["worker"], options["context"]
    request = {}
    if choice:
        provider = model_defaults.worker_provider(send)
        require(provider == choice["provider"], "native_entry.settings")
        model_defaults._check_choice(choice, [provider], [model_defaults._catalog(send, provider)])
        request["model"] = choice["model"]
        if choice["effort"]:
            require(choice["effort"] in ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra"),
                    "native_entry.settings")
            request["thinking"] = choice["effort"]
    if context:
        # The desktop creation tool has no per-thread compaction argument.
        # A matching effective project setting still does not prove first-turn use.
        config = send("config/read", dict(cwd=str(Path.cwd()), includeLayers=False), 724)["config"]
        require(native_compaction._values(config) == context, "native_entry.settings")
    return request


def _prompt(ref):
    return text("native_entry.prompt").format(ref)


def _proof(scope, nonce, target, options, generation, expires):
    return str(expires) + "." + digest(scope, nonce, target, options, generation, expires)


def _generation(db):
    if not _exists(db):
        return 0
    return db.execute("SELECT coalesce(max(rowid),0) FROM desk_native_entries").fetchone()[0]


def _start(db, args, owner, nonce):
    creating = args.command == "reserve"
    with db:
        db.execute("BEGIN")
        scope = _authority(db, owner)
        prior = _find(db, nonce)
        if prior:
            return _status(db, prior, scope)
        require(_find(db, None) is None, "native_entry.unsettled")
        _capacity(db, owner)
        options = _options(db)
        generation = _generation(db)
    with threads.connection(experimental=True) as send:
        project = _owner(send, owner)
        request = _settings(send, options)
    target = digest(args.project, project)
    with db:
        db.execute("BEGIN IMMEDIATE" if creating else "BEGIN")
        require(scope == _authority(db, owner))
        prior = _find(db, nonce)
        if prior:
            return _status(db, prior, scope)
        require(_find(db, None) is None and _generation(db) == generation and _options(db) == options)
        _capacity(db, owner)
        now = int(time.time())
        if not creating:
            return _result("ready", proof=_proof(scope, nonce, target, options, generation, now+300),
                           workerDefault=options["defaults"]["worker"], workerContext=options["context"],
                           startsTurn=True, requiresDesktopProjectCheck=True)
        require(args.confirm_create and re.fullmatch(r"[0-9]{1,12}\.[0-9a-f]{64}", args.proof))
        expires = int(args.proof.split(".")[0])
        require(now <= expires <= now+300 and
                args.proof == _proof(scope, nonce, target, options, generation, expires))
        ref = secrets.token_hex(16)
        _prepare(db)
        db.execute("""INSERT INTO desk_native_entries(nonce,ref,scope,target,plan,created,state)
                      VALUES(?,?,?,?,?,?,'pending')""", (nonce, ref, scope, target, digest(options), now))
    # Emit the request only after a successful commit, only for the writer.
    request.update(prompt=_prompt(ref), target=dict(type="project", projectId=args.project,
                                                   environment=dict(type="local")))
    return dict(state="reserved", canCreate=True, ref=ref, request=request, workDispatched=False)


def _connection_input(items, info, owner, ref):
    """Compare the native summary literally. Never interpret delegated text."""
    first = items[0]
    prompt = _prompt(ref)
    if first.get("isSteer", False) is not False:
        return False
    if first.get("type") == "userMessage":
        content = first.get("content")
        return ("output" not in first and first.get("kind") != "delegation"
                and isinstance(content, list) and len(content) == 1 and isinstance(content[0], dict)
                and content[0].get("type") == "text" and content[0].get("text") == prompt
                and not any(item.get("type") in ("userMessage", "functionCallOutput")
                            or item.get("isSteer") for item in items[1:]))
    if (info.get("source") != "vscode" or info.get("threadSource") != "agent_created_thread"
            or info.get("originator") != "Codex Desktop" or len(items) != 2
            or items[1].get("type") != "agentMessage" or items[1].get("isSteer")
            or first.get("type") != "functionCallOutput" or "content" in first
            or first.get("kind") != "delegation"
            or first.get("namespace") != "codex_app" or first.get("name") != "create_thread"):
        return False
    expected = (f"<codex_delegation>\n  <source_thread_id>{owner}</source_thread_id>\n"
                f"  <input>{prompt}</input>\n</codex_delegation>")
    return first.get("output") == expected


def _receipt(send, tid, info, row, choice, expected_turn, *, owner):
    """Read a bounded first turn. Do not treat a title, preview or reply as proof."""
    require(type(info.get("createdAt")) is int and row["created"] <= info["createdAt"] <= int(time.time()))
    if info["status"]["type"] == "active" or info.get("canAcceptDirectInput") is False:
        return None
    if choice:
        require(info.get("modelProvider") == choice["provider"] and info.get("model") == choice["model"]
                and (not choice["effort"] or info.get("reasoningEffort") == choice["effort"]),
                "native_entry.settings")
    require(info["status"]["type"] in ("idle", "notLoaded"))
    page = send("thread/turns/list", dict(threadId=tid, sortDirection="asc", itemsView="summary", limit=1), 725)
    require(page.get("threadId", tid) == tid and isinstance(page.get("data"), list) and not page.get("nextCursor"))
    if not page["data"]:
        return None
    turn, = page["data"]
    turn_id = turn["id"]
    require(isinstance(turn_id, str) and turn_id.strip() and turn.get("threadId", tid) == tid
            and turn.get("turnId", turn_id) == turn_id and expected_turn in (None, turn_id))
    require(row["first_turn"] in (None, digest(turn_id)))
    if turn.get("status") == "inProgress":
        return None
    require(turn.get("status") == "completed" and not turn.get("error") and
            type(turn.get("completedAt")) is int and info["createdAt"] <= turn["completedAt"] <= int(time.time()))
    if turn.get("startedAt") is not None:
        require(type(turn["startedAt"]) is int and info["createdAt"] <= turn["startedAt"] <= turn["completedAt"])
    items = turn["items"]
    require(isinstance(items, list) and all(isinstance(i, dict) and isinstance(i.get("type"), str)
            and i["type"] and i.get("threadId", tid) == tid and i.get("turnId", turn_id) == turn_id
            for i in items))
    if not items:
        return None
    require(_connection_input(items, info, owner, row["ref"]), "native_entry.receipt")
    queue = send("thread/queue/list", dict(threadId=tid, limit=1), 726)
    require(queue.get("threadId", tid) == tid and isinstance(queue["data"], list))
    if queue["data"] or queue.get("nextCursor"):
        return None
    return digest(turn_id)


def _confirm(db, args, owner, nonce):
    tid = args.thread
    require(threads.THREAD_ID.fullmatch(tid) and tid == tid.lower())
    require(args.turn is None or 0 < len(args.turn) <= 128 and args.turn.strip() == args.turn)
    with db:
        db.execute("BEGIN")
        scope = _authority(db, owner)
        row = _find(db, nonce)
        require(row and row["ref"] == args.ref and row["scope"] == scope)
        _eligible(db, tid, row)
        options = _options(db)
        registered = row["state"] == "registered"
        if not registered:
            require(row["plan"] == digest(options), "native_entry.settings")
        if args.turn and row["first_turn"]:
            require(row["first_turn"] == digest(args.turn))
    reason, proof = None, None
    with threads.connection(experimental=True) as send:
        project = _owner(send, owner)
        require(row["target"] == digest(args.project, project))
        listed = _lookup(send, tid)
        require(_lookup(send, tid, archived=True) is None, "native_entry.inactive")
        if listed is None:
            reason = "directory"
        else:
            info = _read(send, tid, listed, project)
            if not registered:
                _settings(send, options)
                proof = _receipt(send, tid, info, row, options["defaults"]["worker"], args.turn, owner=owner)
                if not proof:
                    reason = "turn"
            # A native archive, reassignment or account switch during the read
            # invalidates the evidence. No host calls under the write lock.
            latest = _lookup(send, tid)
            _binding(latest, tid, project)
            require(latest.get("createdAt") == info.get("createdAt") and
                    latest.get("sessionId") == info.get("sessionId") and latest["source"] == info["source"])
            if not registered and (latest.get("updatedAt") != info.get("updatedAt")
                    or latest["status"]["type"] not in ("idle", "notLoaded")
                    or latest.get("canAcceptDirectInput") is False):
                reason = "turn"
        require(_owner(send, owner) == project)
    with db:
        db.execute("BEGIN IMMEDIATE")
        require(_authority(db, owner) == scope)
        current = _find(db, nonce)
        require(current and all(current[k] == row[k] for k in ("ref","scope","target","plan","created")))
        _eligible(db, tid, current)
        if current["first_turn"]:
            require(not args.turn or current["first_turn"] == digest(args.turn))
            require(not proof or current["first_turn"] == proof)
        if current["state"] == "registered":
            if reason:
                return _result("waiting", reason=reason, ref=args.ref)
        else:
            require(_options(db) == options)
            if reason:
                db.execute("""UPDATE desk_native_entries SET worker=?,first_turn=coalesce(first_turn,?)
                              WHERE nonce=?""", (digest(tid), digest(args.turn) if args.turn else None, nonce))
                return _result("waiting", reason=reason, ref=args.ref)
            require(proof)
            label = (latest.get("name") or "").strip()[:160] or "Project Desk · " + tid[-6:]
            ledger.register(db, tid, label, {tid:label})
            db.execute("""UPDATE desk_native_entries SET state='registered',worker=?,first_turn=?
                          WHERE nonce=?""", (digest(tid), proof, nonce))
    return _result("registered", thread=tid, ref=args.ref, firstTurnVerified=True,
                   contextDeliveryConfirmed=False, next="overview")


def run(db, args):
    owner = ledger.actor()
    if args.command in ("status", "abandon") and args.key is None:
        nonce = None
    else:
        require(re.fullmatch("[a-zA-Z0-9_-]{8,90}", args.key))
        nonce = digest(args.key)
    if args.command in ("status", "abandon"):
        with db:
            db.execute("BEGIN IMMEDIATE" if args.command == "abandon" else "BEGIN")
            scope = _authority(db, owner, read=args.command == "status")
            row = _find(db, nonce)
            if args.command == "status":
                return _status(db, row, scope)
            require(args.confirm_abandon and row and row["ref"] == args.ref and row["state"] == "pending")
            db.execute("""UPDATE desk_native_entries SET state='closed',worker=NULL,first_turn=NULL
                          WHERE nonce=?""", (row["nonce"],))
            return _result("closed")
    require(model_defaults._label(args.project) and re.fullmatch("[a-zA-Z0-9_:.=+-]+", args.project),
            "native_entry.project")
    if args.command == "attach":
        return _confirm(db, args, owner, nonce)
    return _start(db, args, owner, nonce)


def main(argv):
    parser = argparse.ArgumentParser(prog="desk.py native", description=text("native_entry.help"), allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("preview", "reserve", "status", "attach", "abandon"):
        p = commands.add_parser(name, allow_abbrev=False)
        p.add_argument("--key", required=name not in ("status","abandon"))
        if name in ("preview", "reserve", "attach"):
            p.add_argument("--project", required=True)
        if name == "reserve":
            p.add_argument("--proof", required=True)
            p.add_argument("--confirm-create", action="store_true", required=True)
        if name in ("attach", "abandon"):
            p.add_argument("--ref", required=True)
        if name == "attach":
            p.add_argument("--thread", required=True)
            p.add_argument("--turn")
        if name == "abandon":
            p.add_argument("--confirm-abandon", action="store_true", required=True)
    args = parser.parse_args(argv)
    try:
        with closing(ledger.connect()) as db:
            result = run(db, args)
    except Refused as exc:
        parser.error(str(exc))
    except (ValueError, OSError, RuntimeError, EOFError, KeyError, IndexError, TypeError,
            AttributeError, sqlite3.Error):
        parser.error(text("native_entry.unverified"))
    print(json.dumps(result, ensure_ascii=False))
