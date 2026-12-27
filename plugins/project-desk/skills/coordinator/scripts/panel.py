"""Project-local Overview with user-approved batches and bounded background delivery."""
from contextlib import closing
import argparse
import gzip
import hashlib
import json
import os
import re
import socket
import settings
import desk_memory
import memory_history
import model_defaults
import sqlite3
import stdio_transport
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.dont_write_bytecode = True
from desk_catalog import error_text, native as _local_text, presentation
import ledger
import launcher
import threads
import conversation
import thread_actions
import thread_goal
import keep_list
import thread_mail
import direct
import thread_pair
import thread_suggestions
import thread_lifecycle
import auto_resolve
import plugin_scope
import relay
import workflow
import wake
import lead_wake
import lead_reports
import reviews
import recent_results
import snapshot_history
import batch
import intake
import takeover
import library
import library_batch
import channel
import operations
import meter
import lifecycle
import gitdesk
import gitflow
import environment
import successor
import contextdesk
import sidebar
import sidechat
import lead_handoff
import attention
import away
import overview_view
import system_events
import failures
import board_backup
import manual_launch
import local_inputs

ASSETS = Path(__file__).resolve().parent.parent / "assets"
# Ship all required modules together so a partially loaded page cannot start polling.
STATIC = {launcher.address()[1]: (("index.html",), "text/html"),
          "/panel.css": (("panel.css","chat.css","collab.css","start.css","runs.css","document.css","library.css","settings.css","activity.css","timetable.css","usage.css","lifecycle.css","pulls.css","timeline.css","environment.css","context-window.css","composer.css","sidechat.css","attention.css","failure.css","results.css","keep-list.css"), "text/css"),
          "/panel.js": (("language.js","panel.js","chat.js","actions.js","collab.js","start.js","runs.js","document.js","library.js","settings.js","activity.js","timetable.js","usage.js","backups.js","lifecycle.js","pulls.js","timeline.js","environment.js","context-window.js","composer.js","sidechat.js","lead-handoff.js","attention.js","failure.js","suggestions.js","thread-lifecycle.js","away.js","results.js","keep-list.js","continuity.js","system-alerts.js","service-health.js"), "text/javascript")}


def field(obj, key, limit=2000):
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(_local_text('panel.field'))
    return value.strip()


def _entry(db, request, server, editor):
    """Resolve one save under the same write lock as its event and optional memory."""
    ledger.require_active(db)
    op = request["op"]
    add = op == "add"
    check = "check" in request
    keyed = check or "key" in request or "scope" in request
    # A check deliberately has no top-level form fields. Even a client
    # reaching an older service cannot turn a lookup into a new record.
    body = request["check"] if check else request
    fields = {"title", "acceptance"} if add else {"decision"}
    if keyed:
        key = request.get("key")
        scope = request.get("scope")
        if (not isinstance(key, str) or not re.fullmatch("[0-9a-f]{32}", key)
                or scope != away.scope(db, server.owner, editor)
                or set(request) != {"op", "key", "scope"} | ({"check"} if check else fields)
                or check and (not isinstance(body, dict) or set(body) != fields)):
            raise ValueError(_local_text("panel.entry_conflict"))
    if add:
        title, acceptance = field(body, "title", 120), field(body, "acceptance")
    else:
        decision = field(body, "decision")
    if keyed:
        content = [scope, op, *[body[name] for name in sorted(fields)]]
        digest = hashlib.sha256(json.dumps(content, separators=(",", ":")).encode()).hexdigest()
        if settings._exists(db, "desk_entry_receipts"):
            row = db.execute("SELECT digest,task FROM desk_entry_receipts WHERE key=?", (key,)).fetchone()
            if row is not None:
                if row[0] != digest or add != (row[1] is not None):
                    raise ValueError(_local_text("panel.entry_conflict"))
                return dict(id=row[1], found=True) if add else dict(ok=True, found=True)
        if check:
            return dict(found=False)
    if add:
        result = dict(id=ledger.add(db, title, acceptance))
    else:
        ledger.event(db, None, decision)
        if editor and os.getenv("CODEX_THREAD_ID") == server.owner:
            desk_memory.capture(db, body["decision"])
        result = dict(ok=True)
    if keyed:
        db.execute("""CREATE TABLE IF NOT EXISTS desk_entry_receipts(
            key TEXT PRIMARY KEY NOT NULL, digest TEXT NOT NULL, task INTEGER)""")
        db.execute("INSERT INTO desk_entry_receipts(key,digest,task) VALUES(?,?,?)",
                   (key, digest, result.get("id")))
        result["found"] = True
    return result


def _message_text(obj):
    # Reject blank or oversized input, but preserve whitespace and line breaks.
    field(obj, "text", 4000)
    return obj["text"]


class Directory:
    """Cache native membership briefly. Archived rows have no navigation target."""
    def __init__(self):
        self.lock = threading.RLock()
        self.expires = 0
        self.entries = None
        self.issue = None
        self.archived = None
        self.checked_ids = set()

    def invalidate(self):
        with self.lock:
            self.expires = 0
            self.archived = None
            self.checked_ids.clear()

    def read(self, force=False):
        with self.lock:
            if force or time.monotonic() >= self.expires:
                self.archived = None
                entries = issue = None
                try:
                    entries = threads.project_threads()
                except (threads.DirectoryConflict, threads.ReplyMismatch):
                    issue = "conflict"
                except ValueError:
                    issue = "unavailable"
                # Publish only the finished read. A concurrent pair summary
                # must not see a spurious revocation while a refresh runs.
                self.entries, self.issue = entries, issue
                self.expires = time.monotonic() + (1 if issue else 8)
            return self.entries

    def validate(self, data, force):
        """Filter the snapshot in place. Never reuse a newer lookup for the pair summary."""
        bound = [t for t in data["tasks"] if t["thread"]]
        ids = {w["id"] for w in data["workers"]}
        data["archivedWorkers"] = []
        if not ids and not bound and not force:
            return data
        with self.lock:
            entries = self.read(force or bool(ids - self.checked_ids))
            self.checked_ids = ids
            missing = ids - set(entries or {})
            issue = self.issue
            if entries is not None and data["coordinator"] not in entries:
                issue = "conflict"
            if missing and not issue and entries is not None and self.archived is None:
                try:
                    archived = threads.project_threads(archived=True)
                    if getattr(archived,"account_project",...) != getattr(entries,"account_project",...):
                        issue = "conflict"
                    else:
                        self.archived = archived
                except (threads.DirectoryConflict, threads.ReplyMismatch):
                    issue = "conflict"
                except ValueError:
                    issue = "archive"
            if issue:
                # Only a fixed reason code, never the native error or member IDs.
                data["directoryIssue"] = issue
            if issue == "conflict":
                self.entries = entries = None
                self.archived = None
                self.issue = issue
            archived = self.archived or {}
            data["unverified"] = entries is None or bool(missing and self.archived is None)

        if not entries or data["coordinator"] not in entries:
            data["unverified"] = True
            entries, archived = {}, {}
        valid = ids.intersection(entries) - {data["coordinator"]}
        workers = []
        for worker in data["workers"]:
            tid = worker["id"]
            if tid in valid:
                worker.update(label=entries[tid] or worker["label"],ref=thread_actions.handle(tid))
                workers.append(worker)
            elif tid in archived and tid != data["coordinator"]:
                data["archivedWorkers"].append(dict(worker,id=thread_actions.handle(tid),
                    tail=tid[-6:],label=archived[tid] or worker["label"],archived=True))
        data["workers"] = workers
        data["missingWorkers"] = len(ids) - len(workers) - len(data["archivedWorkers"])
        for task in bound:
            tid = task["thread"]
            if tid in valid:
                task["label"] = entries[tid] or task["label"]
            else:
                hidden = tid in ids and tid in archived and tid != data["coordinator"]
                task.update(nativeArchived=hidden,thread=None,label=None,unavailable=True,
                            archiveRef=thread_actions.handle(tid) if hidden else None)
        data["counts"] = ledger.counts(data["tasks"], workers)
        if isinstance(data, snapshot_history.Snapshot):
            # Like the pre-encoded history, this read-only evidence is local
            # to one response. It must never enter the public JSON fields.
            data._members = entries
        return data


# New operations require a Coordinator by default. The browser receives the
# same list for presentation only, never as a source of authority.
BASIC_ACTIONS = frozenset((
    "snapshot", "overview-view", "settings-read", "preview", "intake-read", "library-list", "library-preview",
    "conversation", "watch", "composer-models", "send", "enqueue", "steer", "interrupt", "withdraw",
    "add", "resolve", "reopen", "archive", "restore",
))
COORDINATOR_ONLY = _local_text('panel.labels')


def _tab_receipt(server, access, previous=None):
    with server.lifecycle.admission("tab-return"), closing(ledger.connect()) as db:
        server.lifecycle._admin(db,server,True)
        if access is not server.access:
            return None
        return access.reload_receipt(away.scope(db,server.owner,True),previous)


def _check_session(server, editor):
    # A basic session may use a manually started service with no thread ID.
    # A stale Coordinator key may not silently turn into a basic session.
    actor = os.getenv("CODEX_THREAD_ID")
    if (type(editor) is not bool or (actor and actor != server.owner)
            or (editor and (not actor or ledger.actor() != server.owner))):
        raise ValueError(_local_text('panel.check_session'))
    if hasattr(server, "lifecycle") and server.lifecycle.retired:
        raise ValueError(server.lifecycle.retire_reason)


def _basic_steer(db, owner, tid, turn):
    # A steer inherits the running turn's authority, including any scheduled
    # reservation and automatic retries. Only ordinary, identified turns qualify.
    if not isinstance(tid, str) or not isinstance(turn, str) or not turn:
        return False
    worker = operations.identity(tid)
    runs = [r for r in operations.active(db, owner) if r["worker"] == worker]
    if len(runs) != 1:
        return False
    row = runs[0]
    return (row["turn"] == turn and row["state"] == "running"
            and row["source"] in ("chat", "thread") and row["automatic"] == 0
            and row["job"] is None and row["reservation"] is None)


def _chat_view(db, owner, tid, response, editor):
    # Keep the pending count and ordinary thread controls. Approval keys,
    # command arguments and the request payload are for the Coordinator.
    if editor:
        return response
    view = response if "cards" in response else response.get("live")
    if not view:
        return response
    allowed = bool(view.get("active") and _basic_steer(db, owner, tid, view.get("turn")))
    safe = dict(view, cards=[], canSteer=allowed)
    return safe if view is response else dict(response, live=safe)


def dispatch(req,server,*,editor=False,access=None):
    if not isinstance(req.get("op"),str):
        raise ValueError(_local_text('panel.dispatch'))
    if not hasattr(server,"lifecycle"):
        return _dispatch(req,server,editor=editor)
    with server.lifecycle.admission(req["op"]):
        if access is not None and access is not server.access:
            raise ValueError(_local_text('panel.dispatch_2'))
        result = _dispatch(req,server,editor=editor)
        # A read admitted before the swap can finish on the replacement board.
        if req["op"] != "backup-apply" and access is not None and access is not server.access:
            raise ValueError(_local_text('panel.dispatch_2'))
        if req["op"] in lifecycle.READ:
            _check_session(server, editor)
        return result


def _dispatch(req,server,*,editor=False):
    """Pre-initialization only exposes setup. Never re-create a missing board."""
    op=req.get("op")
    if op in ("intake-preview","intake-apply") or server.setup:
        if "reviewer" in req:
            raise ValueError(_local_text('panel.dispatch_3'))
        with server.setup_lock:
            _check_session(server, editor)
            if server.setup and op=="snapshot":
                return dict(setup=True,root=str(Path.cwd()),goal=Path.cwd().name,coordinator=server.owner,
                            canIntake=editor,basicActions=sorted(BASIC_ACTIONS),
                            counts=dict(threads=0,tasks=0,pending=0,archived=0),files=[],tasks=[],workers=[],
                            archivedWorkers=[],messages=[],events=[],decisions=[],batches=[],intake={})
            if op in ("intake-preview","intake-apply"):
                if not editor:
                    raise ValueError(COORDINATOR_ONLY)
                if not server.setup:
                    with closing(ledger.connect()) as db:
                        ledger.require_lead(db)
                        if hasattr(server,"lifecycle"):
                            server.lifecycle.check_board(db)
                        ledger.require_active(db)
                if op=="intake-preview":
                    return intake.preview(req)
                verified=server.directory.read(force=True)
                if not verified or server.owner not in verified:
                    raise ValueError(_local_text('panel.dispatch_5'))
                result=intake.apply(req,server.owner,verified)
                server.setup=False
                if hasattr(server,"lifecycle"):
                    with closing(ledger.connect()) as db:
                        server.lifecycle.board=lifecycle._board(db)
                return result
            if server.setup:
                raise ValueError(_local_text('panel.dispatch_4'))
    with closing(ledger.connect()) as db, db:
        return process(db,req,server,editor=editor)


def process(db, request, server, *, editor=False):
    op = request.get("op")
    if not isinstance(op, str):
        raise ValueError(_local_text('panel.process'))
    _check_session(server, editor)
    if ledger.meta(db, "coordinator") != server.owner:
        raise ValueError(_local_text('panel.process_2'))
    ledger.check_root(db)
    if hasattr(server,"lifecycle"):
        server.lifecycle.check_board(db)
    if "reviewer" in request:
        if not editor:
            raise ValueError(COORDINATOR_ONLY)
        if op != "send" or request["reviewer"] not in ("user", "auto_review"):
            raise ValueError(_local_text('panel.process_7'))
    if "renewTicket" in request and op!="conversation":
        raise ValueError(_local_text("conversation.check_upload"))
    if not editor and op not in BASIC_ACTIONS:
        if not lifecycle.permitted(request):
            ledger.require_active(db)
        raise ValueError(COORDINATOR_ONLY)
    if op=="service-control":
        guard=getattr(server,"guard",None)
        if not guard or set(request)!={"op","action","generation"} or request["generation"]!=guard.summary["generation"]:
            raise ValueError(_local_text('panel.process_8'))
        guard.request(server,request["action"])
        return dict(accepted=True)
    if op=="system-events":
        return system_events.poll(db,server,request)
    if op=="overview-view":
        return server.reload_keys.process(db,server,editor,request)
    if op in ("plugin-scope-read", "plugin-scope-save"):
        return plugin_scope.process(db,request,server,editor)
    if op in keep_list.OPS:
        return keep_list.process(db,server,request,editor)
    if op in thread_goal.OPS:
        return thread_goal.process(db,server,request,editor)
    if op in thread_mail.OPS:
        return thread_mail.process(db,server,request,editor)
    if op=="decision-page":
        return direct.decision_page(db,server,request,editor)
    if op=="decision-choose":
        return direct.process(db,server,request,editor)
    if op=="thread-exchanges":
        return direct.read_history(db,server,request,editor)
    if op=="pair-wake":
        environment.guard(db,request)
        return thread_pair.configure(db,server,request,editor)
    if op=="report-wake":
        environment.guard(db,request)
        return lead_reports.configure(db,server,request,editor)
    if op=="lead-wake":
        environment.guard(db,request)
        return server.lead_wake.configure(db,server,request)
    if isinstance(op,str) and op.startswith("lead-"):
        return server.lead_handoff.process(db,server,request,editor)
    if isinstance(op,str) and op.startswith("sidechat-"):
        return server.sidechat.process(db,server,request,editor)
    if isinstance(op,str) and op.startswith("context-"):
        return server.contextdesk.process(db,server,request,editor)
    if isinstance(op,str) and op.startswith("successor-"):
        return server.successor.process(db,server,request,editor)
    if isinstance(op,str) and op.startswith("environment-"):
        return server.environment.process(db,server,request,editor)
    environment.guard(db,request)
    if isinstance(op,str) and op.startswith("git-"):
        return server.git.process(db,server,request,editor)
    if op == "backup-apply":
        return _apply_backup(db, server, request, editor)
    if op.startswith("backup-"):
        return server.backups.process(db, server, request, editor)
    if op in lifecycle.SPECIAL:
        return server.lifecycle.process(db,server,request,editor)
    if not lifecycle.permitted(request):
        ledger.require_active(db)
    if op in ("failure-check","failure-review"):
        return server.failures.process(db,server,request,editor)
    if op in ("model-defaults-read","model-defaults-save"):
        return model_defaults.process(db,request,server,editor)
    if op=="memory-history":
        return memory_history.process(db,server,request,editor)
    if op=="result-preview":
        return recent_results.preview(db,server,request,editor)
    if op=="thread-lifecycle":
        return thread_lifecycle.configure(db,server,request)
    if op in ("thread-auto-check","thread-auto-apply"):
        return auto_resolve.process(db,server,request)
    if op=="thread-suggestions":
        return thread_suggestions.check(db,server,request)
    if op=="composer-models":
        if set(request) != {"op", "thread", "revision"}:
            raise ValueError(_local_text('panel.process_9'))
        return server.chats.models(db, server.owner, field(request,"thread",36), request["revision"])
    if op in ("schedule-edit","schedule-preview","quota-control","usage-report","alert-read"):
        return operations.api(db,request,server,editor)
    if isinstance(op, str) and op.startswith("settings-"):
        verified = server.directory.read(force=True) if editor and op != "settings-read" else None
        return settings.process(db, request, server.owner, editor=editor, verified=verified)
    if op in ("library-reconnect-preview", "library-reconnect"):
        return library.reconnect(db, request, server)
    if isinstance(op, str) and op.startswith("library-"):
        return library.process(db, request, server.owner)
    if op=="review-decision":
        return reviews.process(db,server,request)
    if op=="wake":
        return server.wake.configure(db,server,request)
    if isinstance(op, str) and op.startswith("takeover-"):
        return server.takeover.process(db,server,request,editor)
    if op=="adopt":
        # v0.9.8 can only link the original. Apply the same editor, project and live checks.
        if set(request)!={"op","thread","title","acceptance"}:
            raise ValueError(_local_text('panel.process_10'))
        plan=server.takeover.process(db,server,dict(request,op="takeover-preview",
            mode="link",archive=False),editor)
        result=server.takeover.process(db,server,dict(op="takeover-apply",ticket=plan["ticket"]),editor)
        return {"id":result["id"]}
    if op in ("batch-preview","batch-create","batch-control","intake-read","intake-undo"):
        if op in ("batch-create","batch-control"):
            directory=server.directory.read(force=True)
            if not directory or server.owner not in directory:
                raise ValueError(_local_text('panel.process_17'))
        db.execute("BEGIN" if op in ("batch-preview","intake-read") else "BEGIN IMMEDIATE")
        ledger.check_root(db)
        if ledger.meta(db,"coordinator")!=server.owner:
            raise ValueError(_local_text('panel.process_11'))
        if op=="intake-read":
            return intake.read(db,relay.identifier(request.get("id")))
        if op=="intake-undo":
            return intake.undo(db,server.owner,request.get("version"))
        if op=="batch-preview":
            return batch.preview(db,request)
        if op=="batch-create":
            return batch.create(db,request,server.owner)
        return batch.control(db,request,server.owner)
    if op in ("thread-plan", "thread-apply"):
        return server.changes.process(db,server,request,editor=editor)
    if op=="coordinate":
        verified=server.directory.read(force=True)
        db.execute("BEGIN IMMEDIATE")
        if ledger.meta(db,"coordinator")!=server.owner:
            raise ValueError(_local_text('panel.process_12'))
        return relay.process(db,server.owner,verified,request)
    if op=="remind":
        return remind(db,server,request)
    if op in ("watch","interrupt","steer","decide-request"):
        tid=request.get("thread")
        if op=="steer" and not editor and not _basic_steer(db,server.owner,tid,request.get("turn")):
            raise ValueError(COORDINATOR_ONLY)
        if op=="steer" and not editor:
            response=server.chats.control(db,server.owner,request,basic_session=True)
        else:
            response=server.chats.control(db,server.owner,request)
        return _chat_view(db,server.owner,tid,response,editor)
    if op=="withdraw":
        return server.chats.withdraw(db,server.owner,field(request,"thread",36),
                                     request.get("revision"),field(request,"key",80))
    if op in ("conversation","enqueue","send"):
        extra = dict(composer_data=request["composer"]) if op=="send" and "composer" in request else {}
        if op=="conversation" and "historyKey" in request:
            extra["history_key"]=request["historyKey"]
        if op=="conversation" and "renewTicket" in request:
            extra["renew"]=request["renewTicket"]
        if "reviewer" in request:
            extra["reviewer"] = request["reviewer"]
        if not editor and op != "conversation":
            extra["allow_auto"]=False
            extra["basic_session"]=True
        response=server.chats.request(db, server.owner, field(request,"thread",36),
            request.get("revision"), request.get("limit",8),
            _message_text(request) if op!="conversation" else None, request.get("ticket"),op=="send", **extra)
        return _chat_view(db,server.owner,request["thread"],response,editor)
    if op in sidebar.OPS:
        return sidebar.change(db, field(request, "thread", 36), op, request.get("revision"),
                              editor=editor, server=server)
    if op in ("candidates", "bind"):
        verified = server.directory.read(force=True)
        if not verified or server.owner not in verified:
            raise ValueError(_local_text('panel.process_13'))
        if op == "candidates":
            review=lead_handoff.pending(db)
            return {k:v for k,v in verified.items() if k!=server.owner and not ledger.was_deleted(db,k)
                    and not ledger.former_coordinator(db,k) and (not review or review["target"]!=k)}
    history = getattr(server, "event_history", None) if op == "snapshot" else None
    version = history.version() if history else None
    db.execute("BEGIN" if op in ("snapshot", "preview") else "BEGIN IMMEDIATE")
    ledger.check_root(db)
    if ledger.meta(db, "coordinator") != server.owner:
        raise ValueError(_local_text('panel.process_3'))
    if op == "snapshot":
        return _snapshot(db, request, server, editor, history, version)
    if op == "preview":
        # Legacy clients use the same content checks as the full file viewer.
        doc = library.preview(db, {"kind": "attachment", "id": int(request["id"])})
        # Preserve the original bounded text interface for legacy callers.
        text = doc.get("text")
        if (doc.get("size") or 0)>ledger.PREVIEW_LIMIT or Path(doc["name"]).suffix.lower() not in {
                ".md",".txt",".csv",".json",".log",".tsv"}:
            text = None
        return {"preview": text}
    if op in ("add", "decide"):
        return _entry(db, request, server, editor)
    if op in ("new-thread","launch-reviewed","launch-seen"):
        if not editor or os.getenv("CODEX_THREAD_ID") != server.owner:
            raise ValueError(_local_text('panel.process_14'))
        if op == "launch-reviewed":
            return manual_launch.review(db,server,request)
        if op == "launch-seen":
            return manual_launch.seen(db,request)
        if set(request) - {"op","text","title","key","workerDefault","runner"}:
            raise ValueError(_local_text('panel.process_15'))
        title=request.get("title","")
        if (not isinstance(title,str) or len(title)>120 or len(title.splitlines())>1
                or any(ord(c)<32 for c in title)):
            raise ValueError(_local_text('panel.process_16'))
        return manual_launch.start(db,server,request,None,title.strip(),_message_text(request))
    if op not in ("reopen", "resolve", "archive", "restore", "bind", "unbind","launch"):
        raise ValueError(_local_text('panel.process_4'))
    number = int(request["id"])
    task = ledger.get_task(db, number, include_archived=True)
    ledger.check_handover(db,task["thread"],number)
    if op=="bind":
        ledger.check_handover(db,field(request,"thread",36))
    if task["revision"] != request.get("revision") or task["state"] != request.get("expected"):
        raise ValueError(_local_text('panel.process_5'))
    if op=="launch":
        return manual_launch.start(db,server,request,task,task["title"],_message_text(request))
    if op == "bind":
        if "workerRevision" in request:
            row=ledger.worker(db, request["thread"], verified)
            if type(request["workerRevision"]) is not int or row["revision"] != request["workerRevision"]:
                raise ValueError(_local_text('panel.process_18'))
        ledger.bind(db, number, field(request, "thread", 36), _local_text('panel.process_6'), verified)
    elif op == "unbind":
        if server.chats.hub.active(task["thread"]):
            raise ValueError(_local_text('panel.process_19'))
        ledger.unbind(db, number)
    elif op in ("archive", "restore"):
        ledger.archive(db, number, restore=op == "restore")
    elif op == "reopen" and task["state"] == "done":
        ledger.update(db, number, "queued", _local_text('panel.process_20'))
    elif op == "resolve" and task["state"] in ("review", "queued", "waiting"):
        ledger.update(db, number, "done", task["note"] or _local_text('panel.process_22'))
    else:
        raise ValueError(_local_text('panel.process_21'))
    return {"ok": True}


def _snapshot(db, request, server, editor, history, version):
    """First read transaction. Commit before directory and subscription locks."""
    known = request.get("eventsKey")
    if history is None:  # Embedded panels without a service session stay unconditional.
        data = snapshot_history.Snapshot(ledger.snapshot(db, history=True))
    else:
        data, plan = history.read(db, version, server.access.session, editor, known)
    sidebar.decorate(db, data)
    data["setup"]=False
    if hasattr(server,"overview_build"):
        data["overviewBuild"]=server.overview_build
    data["lifecycle"]=lifecycle.summary(db,server.owner)
    if editor:
        data["lifecycle"]["backupDue"]=board_backup.backup_due(db)
    if editor and getattr(server,"guard",None):
        data["lifecycle"]["guard"]=server.guard.summary
    data["canIntake"]=editor
    data["basicActions"]=sorted(BASIC_ACTIONS)
    data["instructions"]=Path("AGENTS.md").is_file() and not Path("AGENTS.md").is_symlink()
    data["repository"]=Path(".git").exists() and not Path(".git").is_symlink()
    data["intake"]=intake.summary(db)
    data["library"]=library.summary(db)
    data["settings"]=settings.panel_summary(db, editor and os.getenv("CODEX_THREAD_ID")==server.owner)
    data["workerDefault"]=model_defaults.read(db)["worker"]
    data["environment"]=environment.summary(db,data["settings"]["canEdit"])
    data["github"]=gitdesk.summary(db,data["settings"]["canEdit"])
    for worker in data["workers"]:
        worker["rules"]=settings.applied(db,worker["id"])
    data["batches"]=batch.summary(db,server.owner)
    messages = relay.history(db)
    data["workflow"] = workflow.summary(db)
    db.commit()  # Never block writes while asking Codex for project metadata.
    for entry in data.get("events", ()):
        if entry["detail"].startswith("bind "):
            entry["detail"] = "bind " + entry["detail"].split(" ", 2)[-1]
    finished = history.project(data, plan, known) if history else None
    data=server.directory.validate(data, request.get("verify") is True)
    # Do not retain a SQLite read transaction while waiting for the
    # subscription lock: the writer commits its claim under that lock.
    if data["settings"]["canEdit"] and hasattr(server,"lead_wake"):
        data["leadWake"]=server.lead_wake.status(db)
        data["reportWake"]=lead_reports.status(db)
    return _snapshot_details(db, server, data, messages, finished)


def _snapshot_details(db, server, data, messages, finished):
    db.execute("BEGIN")
    operations.check(db,server.owner)
    if hasattr(server, "lifecycle"):
        server.lifecycle.check_board(db)
    can_edit=data["settings"]["canEdit"]
    data["threadLifecycle"]=thread_lifecycle.summary(db,data["workers"],can_edit)
    data["launchIssues"]=manual_launch.issues(db, data["workers"]) if can_edit else []
    if can_edit:
        data["pairWake"]=thread_pair.summary(db,data["workers"],getattr(data,"_members",None),
                                             getattr(server,"wake",None))
        takeover.decorate(db, data["tasks"])
        available={w["id"] for w in data["workers"]
                   if not (w.get("unavailable") or w.get("nativeArchived"))}
        data["reviews"]=[r for r in reviews.summary(db,server.owner,approved_history=True) if r["sender"] in available]
        overflow,more=[],{}
        data["threadNotices"]=thread_mail.summary(db,server.owner,data["workers"],overflow=overflow,more=more)
        if direct.exists(db):
            data.update(direct.summary(db,server.owner,data["workers"]))
        if overflow:
            data["threadNoticeOverflow"]=overflow
        if more:
            data["threadNoticeMore"]=more
    data["contextInfo"]=contextdesk.summary(db,can_edit,server,data["workers"])
    data["successors"]=successor.summary(db,can_edit,{w["id"] for w in data["workers"]})
    for worker in data["workers"]:
        worker["transferring"]=successor.is_locked(db,worker["id"])
        if can_edit:
            worker["hasGoal"]=thread_goal.has_goal(db,worker["id"])
    data["operations"]=operations.summary(db,server,data["workers"],data["settings"]["canEdit"])
    if hasattr(server,"wake"):
        data["wake"]=server.wake.status(data["workers"])
        if not can_edit:
            data["wake"].pop("directAfter",None)
        data["backgroundError"]=server.scheduler.error
        if hasattr(server.scheduler, "health"):
            health=server.scheduler.health()
            health.update(guarded=bool(getattr(server,"guard",None)))
            if can_edit:
                health["handoff"]=bool(lead_handoff.pending(db))
                health["uncertain"]=bool(operations.present(db) and db.execute(
                    """SELECT 1 FROM desk_activity WHERE owner=? AND (retry='uncertain' OR
                       (state='queued' AND queueProof IS NULL)) LIMIT 1""",
                    (operations.identity(server.owner),)).fetchone())
            data["serviceHealth"]=health
    data["messages"]=relay.render(db,messages,data["workers"],server.owner)
    # A newly persisted thread can take several seconds to appear in thread/list.
    if any(t.get("unavailable") and not t.get("nativeArchived") and t["state"]=="working"
           for t in data["tasks"]):
        server.directory.expires=min(server.directory.expires,time.monotonic()+5)
    for worker in data["workers"]:
        run=server.chats.hub.lookup(worker["id"])
        if run:
            worker["live"]=run.summary()
    data["attention"]=attention.summary(db,server,data)
    if can_edit and os.getenv("CODEX_THREAD_ID")==server.owner:
        data["attention"]["items"].extend(failures.items(db,data))
    data["away"]=away.summary(db,data)
    data["results"]=recent_results.summary(db,data,finished=finished)
    if hasattr(data, "_members"):
        del data._members
    return data


def remind(db,server,request,guard=None):
    """Reserve before calling the native client. Never retry an uncertain submission."""
    mid = relay.identifier(request.get("message"))
    owner = server.owner
    recipient = field(request,"thread",36)
    rev = request.get("revision")
    claimed = None

    @operations.DeliveryAttempt
    def validate(verified):
        ledger.check_root(db)
        ledger.require_dispatch(db)
        if guard:
            guard()
        if owner!=ledger.meta(db,"coordinator"):
            raise ValueError(_local_text('panel.validate'))
        message = relay.get(db,mid)
        ledger.check_handover(db,recipient,message["task"])
        if (message["recipient"]!=recipient or recipient==owner or message["state"]!="pending"
                or claimed is not None and message != claimed):
            raise ValueError(_local_text('panel.validate_2'))
        relay.active(db,message["sender"],verified)
        relay.active(db,recipient,verified)
        task=ledger.get_task(db,message["task"])
        if (task["state"]=="done" or (guard and task["state"]=="review") or task["thread"]!=message["responsible"]
                or ledger.worker(db,recipient,verified)["revision"]!=rev):
            raise ValueError(_local_text('panel.validate_3'))
        return message
    validate.check_permit = guard
    verified=server.directory.read(force=True)
    db.execute("BEGIN IMMEDIATE")
    m=validate(verified)
    if getattr(server.chats,"managed",False) is True:
        operations.ensure(db,owner,recipient)
    if m["reminder"]:
        raise ValueError(_local_text('panel.remind_2'))
    claimed = dict(m, reminder="unknown")
    db.execute("UPDATE desk_messages SET reminder='unknown' WHERE id=?", (mid,))
    db.commit()
    prompt=(_local_text('panel.remind_7')+str(mid)+_local_text('panel.remind_6')+
            json.dumps(str(Path(__file__).with_name("desk.py")),ensure_ascii=False)+
            " team inbox --task "+str(m["task"])+" --message "+str(mid)+
            _local_text('panel.remind_4')+
            _local_text('panel.remind_3')+
            _local_text('panel.remind'))
    try:
        result=server.chats.request(db,owner,recipient,rev,text=prompt,token=request.get("ticket"),
                                    realtime=True,before_send=validate,automatic=bool(guard),
                                    **({"source":"wake"} if getattr(server.chats,"managed",False) is True else {}))
        validate.submitted = True
        state="queued" if result.get("queued") else "sent"
        if relay.get(db, mid) != claimed:
            raise ValueError(_local_text('panel.validate_2'))
        db.execute("UPDATE desk_messages SET reminder=? WHERE id=?", (state,mid))
        return {"reminder":state}
    except (ValueError, OSError, sqlite3.Error, EOFError, RuntimeError, KeyError, TypeError, AttributeError) as err:
        if not validate.submitted:
            # Roll back the send transaction before releasing our separate
            # reservation. A changed message or a newer receipt is never ours.
            db.rollback()
            with db:
                db.execute("BEGIN IMMEDIATE")
                operations.check(db, owner)
                if hasattr(server, "lifecycle"):
                    server.lifecycle.check_board(db)
                current = relay.get(db, mid)
                if dict(current, state=claimed["state"]) == claimed:
                    db.execute("UPDATE desk_messages SET reminder=NULL WHERE id=?", (mid,))
            if isinstance(err, channel.Occupied):
                raise
            raise ValueError(_local_text('operations.schedule_10')) from err
        raise ValueError(_local_text('panel.remind_5')) from err


def _accepts_gzip(headers):
    """Only an explicit, valid gzip offer can opt in to compressed snapshots."""
    quality = {}
    for line in headers.get_all("Accept-Encoding", []):
        for item in line.lower().split(","):
            name, sep, parameter = item.partition(";")
            name = name.strip()
            if name not in ("gzip", "identity"):
                continue
            weight = 1.0
            if sep:
                match = re.fullmatch(r"q[ \t]*=[ \t]*(0(?:\.[0-9]{0,3})?|1(?:\.0{0,3})?)", parameter.strip())
                if not match:
                    return False
                weight = float(match[1])
            # Conflicting offers must never cancel an explicit refusal.
            quality[name] = min(weight, quality.get(name, 1.0))
    return quality.get("gzip", 0) > 0 and quality["gzip"] >= quality.get("identity", 0)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def setup(self):
        super().setup()
        self.connection.settimeout(10)

    def output(self, code, data, mime="application/json"):
        snapshot = isinstance(data, snapshot_history.Snapshot)
        if snapshot:
            data = data.encode()
        elif not isinstance(data, bytes):
            data = json.dumps(data, ensure_ascii=False).encode()
        vary = snapshot and code == 200 and mime == "application/json" and len(data) >= 256 * 1024
        compressed = False
        if vary and _accepts_gzip(self.headers):
            encoded = gzip.compress(data, compresslevel=1, mtime=0)
            if len(encoded) < len(data):
                data, compressed = encoded, True
        self.send_response(code)
        if vary:
            self.send_header("Vary", "Accept-Encoding")
        if compressed:
            self.send_header("Content-Encoding", "gzip")
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'self'; style-src 'self'; "
                         "connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.headers.get("Host") != self.server.host:
            return self.output(404, {})
        if self.path == "/session":
            info=dict(session=self.server.access.session)
            if getattr(self.server,"guard",None):
                info["guarded"]=True
            return self.output(200, info)
        if self.path not in STATIC:
            return self.output(404, {})
        files, mime = STATIC[self.path]
        separator = b"\n;\n" if mime=="text/javascript" else b"\n"
        content=separator.join((ASSETS / filename).read_bytes() for filename in files)
        if mime=="text/javascript":
            from desk_catalog import browser_catalog
            content = browser_catalog() + content
        if mime=="text/html":
            # Pin the document to the public /session ID even if the first
            # lookup fails. No capability or redemption ticket enters HTML.
            content=content.replace(b"__DESK_SESSION__",self.server.access.session.encode("ascii"),1)
            content=content.replace(b"__DESK_BUILD__",getattr(self.server,"overview_build","").encode("ascii"),1)
        self.output(200, content, mime)

    def send_files(self, n, access, editor):
        # Do not hold the lifecycle write lock during a transfer. dispatch()
        # rechecks the session, board, ticket and turn after the last byte.
        srv = self.server
        if srv.setup or n < 5 or n > 4 + local_inputs.MAX_HEADER + local_inputs.MAX_BYTES:
            raise ValueError(_local_text('panel.send_files'))
        _check_session(srv, editor)
        with closing(ledger.connect()) as db:
            srv.lifecycle.check_board(db)
            ledger.check_root(db)
            ledger.require_active(db)
            ledger.require_dispatch(db)
            if ledger.meta(db, "coordinator") != srv.owner:
                raise ValueError(_local_text('panel.send_files_3'))
        def preflight(req):
            if access is not srv.access:
                raise ValueError(_local_text('panel.preflight'))
            if not editor and "reviewer" in req:
                raise ValueError(COORDINATOR_ONLY)
            field(req, "text", 4000)
            tid = field(req, "thread", 36)
            with srv.lifecycle.admission("send"):
                srv.chats.check_upload(srv.owner, tid, req.get("revision"), field(req, "ticket", 80))
                # Only the transfer identity and target. Do not consume the
                # send ticket or retain the request while the file streams.
                srv.lifecycle.uploads[transfer] = tid

        transfer = object()
        if not srv.upload_slots.acquire(blocking=False):
            raise ValueError(_local_text('panel.send_files_2'))
        try:
            with local_inputs.receive(self.rfile, n, preflight=preflight) as batch:
                req = batch.request
                # Only this authenticated transport can supply a Batch.
                req["composer"]["attachments"] = batch
                return dispatch(req, srv, editor=editor, access=access)
        finally:
            with srv.lifecycle.lock:
                srv.lifecycle.uploads.pop(transfer, None)
            srv.upload_slots.release()

    def do_POST(self):
        denied = {"error": _local_text('panel.do_POST')}
        binary = self.headers.get_content_type() == "application/octet-stream"
        files = self.headers.get_content_type() == library_batch.MEDIA
        if (self.path != "/api" or self.headers.get("Host") != self.server.host or
                self.headers.get("Origin") != "http://" + self.server.host or
                self.headers.get("Transfer-Encoding") is not None or
                not (files or binary or self.headers.get_content_type() == "application/json")):
            return self.output(403, denied)
        access = None
        try:
            lengths = self.headers.get_all("Content-Length", [])
            if len(lengths)!=1 or len(lengths[0])>20 or not lengths[0].isascii() or not lengths[0].isdecimal():
                raise ValueError(_local_text('panel.do_POST_2'))
            n = int(lengths[0])
            token = self.headers.get("X-Desk-Token", "")
            large = n > 200 * 1024
            if n < 1 or (not files and not binary and n > 6 * 1024 * 1024):
                raise ValueError(_local_text('panel.do_POST_2'))
            access = self.server.access
            if (files or binary or large) and not access.authorized(token):
                return self.output(403, denied)
            req = {"op":"library-batch"} if files else {"op": "send"} if binary else json.loads(self.rfile.read(n))
            if not isinstance(req, dict):
                raise ValueError(_local_text('panel.do_POST_3'))
            if large and req.get("op") not in ("library-create", "library-replace", "send","library-batch"):
                raise ValueError(_local_text('panel.do_POST_2'))
            if req.get("op") == "pair":
                # Old clients do not send this field. Check it before redeem()
                # so a service change cannot consume a code or a PIN attempt.
                if "session" in req and req["session"]!=access.session:
                    return self.output(403,denied)
                returning = req.get("returnToTab") is True
                if returning:
                    if (set(req)!={"op","session","returnToTab"} or not getattr(self.server,"guard",None)
                            or not token):
                        return self.output(403, denied)
                    receipt = _tab_receipt(self.server,access,token)
                    key = access.key if receipt else None
                else:
                    key = access.redeem(token)
                if not key:
                    return self.output(403, denied)
                try:
                    _check_session(self.server, access.can_edit(key))
                    if owner(self.server.setup) != self.server.owner or access is not self.server.access:
                        return self.output(403, denied)
                except (ValueError, OSError, sqlite3.Error):
                    return self.output(403, denied)
                paired = dict(key=key,basicKey=access.basic_key,canEdit=access.can_edit(key))
                if paired["canEdit"] and getattr(self.server,"guard",None):
                    paired["tabReceipt"] = receipt if returning else _tab_receipt(self.server,access)
                return self.output(200, paired)
            if not access.authorized(token):
                upgrade=getattr(self.server,"upgrade",None)
                if upgrade and upgrade.matches(token):
                    # A previous tab can only check the board and complete a
                    # single encrypted view handoff. Never run an old action.
                    if req.get("op") not in ("snapshot","overview-view"):
                        return self.output(503,dict(error=overview_view.EXPIRED))
                    try:
                        result=upgrade.read(self.server,token,req)
                    except (ValueError,OSError,sqlite3.Error,KeyError,TypeError):
                        return self.output(403,denied)
                    return self.output(200,result)
                return self.output(403, denied)
            if files:
                if not access.can_edit(token) or self.server.setup:
                    raise ValueError(COORDINATOR_ONLY)
                _check_session(self.server,True)
                if not self.server.upload_slots.acquire(blocking=False):
                    raise ValueError(_local_text('panel.do_POST_4'))
                try:
                    with library_batch.receive(self.rfile,n,self.server) as batch_request:
                        res = dispatch(batch_request,self.server,editor=True,access=access)
                finally:
                    self.server.upload_slots.release()
            elif binary:
                res = self.send_files(n, access, access.can_edit(token))
            elif (req.get("op")=="library-save" or
                  req.get("op")=="library-batch" and req.get("action")=="import"):
                if not access.can_edit(token) or self.server.setup or access is not self.server.access:
                    raise ValueError(COORDINATOR_ONLY)
                _check_session(self.server,True)
                if not self.server.upload_slots.acquire(blocking=False):
                    raise ValueError(_local_text('panel.do_POST_4'))
                try:
                    with library_batch.prepare_local(req,self.server) as staged_request:
                        res = dispatch(staged_request,self.server,editor=True,access=access)
                finally:
                    self.server.upload_slots.release()
            else:
                res = dispatch(req,self.server,editor=access.can_edit(token),access=access)
            self.server.last = time.monotonic()
            status = 200
        except board_backup.RestoreUnconfirmed as err:
            status, res = (500 if err.installed else 503), {"error": error_text(err)}
        except board_backup.RestoreNotInstalled as err:
            status, res = 400, {"error": error_text(err)}
        except ValueError as err:
            # Another tab may have restored while this request waited for admission.
            if access is not None and access is not self.server.access:
                status, res = 403, denied
            elif getattr(getattr(self.server,"guard",None),"closing",None):
                status, res = 503, {"error":_local_text('panel.do_POST_6')}
            elif isinstance(err,conversation.SendTicketError):
                status,res=400,{"error":error_text(err),"sendTicket":err.reason}
            else:
                # Transport loss after a write is not a malformed request.
                status, res = 400, {"error": error_text(err) if type(err) in (ValueError, stdio_transport.Unconfirmed)
                                    else _local_text('panel.do_POST_7')}
        except (KeyError, OverflowError, TypeError, sqlite3.Error, RecursionError, OSError) as exc:
            import library_objects
            detail = str(library_objects.error(exc))
            status, res = 400, {"error":detail if detail==library_objects.SPACE else _local_text('panel.do_POST_5')}
        # A lost receipt must never trigger a second "not saved" response.
        try:
            self.output(status, presentation(self.headers, res))
        except OSError:
            self.close_connection = True


def owner(setup=False):
    if setup and not ledger.DB.exists() and not ledger.DB.is_symlink():
        return ledger.actor()
    db = ledger.connect()
    try:
        lead = ledger.meta(db, "coordinator")
        if not lead:
            raise ValueError(_local_text('panel.owner'))
        if os.getenv("CODEX_THREAD_ID"):
            ledger.require_lead(db)
        return lead
    finally:
        db.close()


def _managers(srv):
    if hasattr(srv, "event_history"):
        srv.event_history.close()
        threads.close_owner_reader()
    srv.event_history = snapshot_history.History()
    srv.reload_keys = overview_view.ReloadKeys()
    srv.backups = board_backup.Manager()
    srv.directory = Directory()
    srv.takeover = takeover.Manager()
    srv.git = gitflow.Manager()
    srv.environment = environment.Manager()
    srv.contextdesk = contextdesk.Manager()
    srv.sidechat = sidechat.Manager()
    srv.lead_handoff = lead_handoff.Manager()
    srv.lead_wake = lead_wake.LeadWake()
    srv.failures = failures.Checks()
    srv.successor = successor.Manager()
    srv.changes = thread_actions.Changes()
    srv.chats = conversation.Conversations(managed=True)
    srv.meter = meter.Meter()


def _apply_backup(db, server, request, editor):
    access = launcher.Access()
    uncertain = None
    try:
        result = server.backups.process(db, server, request, editor)
    except board_backup.RestoreUnconfirmed as exc:
        uncertain = exc
    # Revoke before even releasing the retired inode. If we cannot identify
    # or initialize the new board, the old service must stop accepting work.
    server.access = access
    server.lifecycle.tickets.clear()
    server.backups.tickets.clear()
    try:
        db.rollback()
        if uncertain and not uncertain.installed:
            raise uncertain
        _reset_restored(server, uncertain.installed if uncertain else None)
        if getattr(server,"guard",None):
            server.guard.restored(server)
    except Exception as exc:
        server.lifecycle.retired = True
        server.lifecycle.retire_reason = _local_text('panel.apply_backup')
        raise board_backup.RestoreUnconfirmed(None, uncertain.safety if uncertain else result["safety"]) from exc
    if uncertain:
        raise uncertain
    return dict(result, session=access.session, key=access.key, basicKey=access.basic_key)


def _reset_restored(server, installed):
    # The scheduler holds a reference to the lifecycle gate. Keep that gate
    # and invalidate every offer, preview, cache and previous browser session.
    server.wake.stop()
    server.lead_wake.stop()
    server.sidechat.close()
    server.chats.hub.close()
    with closing(ledger.connect()) as db:
        board = lifecycle._board(db)
        if (installed and board[-2:] != installed) or ledger.project_state(db) != "paused":
            raise ValueError(board_backup.INVALID)
    _managers(server)
    server.lifecycle.board = board
    with closing(ledger.connect()) as db:
        server.lead_wake.restore(db,server)


def make_server(port=0, setup=False, *, listener=None):
    if listener is None and not setup and not ledger.DB.is_symlink():
        import auto_migrate
        auto_migrate.startup()
    lead = owner(setup)
    if listener is None:
        srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    else:
        srv = ThreadingHTTPServer(("127.0.0.1",0),Handler,bind_and_activate=False)
        srv.socket.close()
        srv.socket=socket.socket(fileno=listener)
        srv.server_address=srv.socket.getsockname()
        srv.server_name,srv.server_port=srv.server_address
        if srv.server_address!=("127.0.0.1",launcher.address()[0]):
            raise ValueError(_local_text('panel.make_server'))
    srv.host = f"127.0.0.1:{srv.server_port}"
    srv.lifecycle = lifecycle.Manager()
    srv.access = launcher.Access()
    srv.overview_build = overview_view.build(ASSETS, STATIC)
    srv.owner = lead
    _managers(srv)
    if ledger.DB.exists():
        with closing(ledger.connect()) as db:
            srv.lifecycle.board=lifecycle._board(db)
            with db:
                ledger.seal_lead(db)
                environment.startup(db,lead)
            with db:
                library.fs.establish_volumes(db,lead)
            with db:
                thread_pair.establish_identity(db,srv)
            with db:
                lead_wake.establish_identity(db,srv)
            srv.lead_wake.restore(db,srv)
    srv.setup = setup and not ledger.DB.exists()
    srv.setup_lock = threading.Lock()
    srv.upload_slots = threading.BoundedSemaphore(2)
    srv.wake = wake.Wake()
    srv.scheduler = wake.Scheduler(srv,remind)
    srv.last = time.monotonic()
    srv.timeout = 5
    return srv


def keep_alive(server):
    if server.lifecycle.retired:
        return False
    if getattr(server,"guard",None) is not None or time.monotonic()-server.last < 24*3600:
        return True
    if os.getenv("CODEX_THREAD_ID")!=server.owner:
        return False
    if server.lead_wake.always:
        return True
    if ledger.DB.is_file():
        try:
            with closing(ledger.connect()) as db:
                server.lifecycle.check_board(db)
                reports=lead_reports.grant(db)
                return bool(thread_pair.grant(db) or (reports and reports["worker"] is None))
        except (ValueError,sqlite3.Error,OSError):
            pass
    return False


def serve(server,ready=None):
    try:
        server.scheduler.start()
        if ready:
            ready()
        while keep_alive(server):
            server.handle_request()
            with server.lifecycle.lock:
                if server.lifecycle.retired:
                    break
                guard=getattr(server,"guard",None)
                if guard and os.getppid()!=guard.parent:
                    break
                if guard:
                    with closing(ledger.connect()) as db:
                        ledger.require_lead(db)
                        server.lifecycle.check_board(db)
                elif owner(server.setup)!=server.owner:
                    break
    finally:
        if server.scheduler.thread.is_alive():
            server.scheduler.close()
        server.event_history.close()
        threads.close_owner_reader()
        server.sidechat.close()
        server.chats.hub.close()


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--action", action="store_true", help=_local_text('panel.labels_2'))
    parser.add_argument("--setup",action="store_true",help=_local_text('panel.labels_3'))
    control=parser.add_mutually_exclusive_group()
    for command,help_text in (("guard",_local_text('panel.labels_4')),("status",_local_text('panel.labels_5')),
                              ("restart",_local_text('panel.labels_6')),("stop",_local_text('panel.labels_7'))):
        control.add_argument("--"+command,dest="control",action="store_const",const=command,help=help_text)
    control.add_argument("--stop-for-upgrade",dest="control",action="store_const",const="stop-for-upgrade",
                         help="Use the staged release to stop an idle guard and prepare a brief tab handoff.")
    args = parser.parse_args()
    try:
        if args.control:
            if args.action or args.setup:
                raise ValueError(_local_text('panel.labels_8'))
            import guardian
            guardian.command(args.control)
            sys.exit(0)
        if not args.action or args.setup:
            ledger.actor()
        setup = args.setup and not ledger.DB.exists()
        if not args.action and not setup:
            import auto_migrate
            auto_migrate.startup()
        if setup:
            if ledger.FOLDER.is_symlink() or ledger.DB.is_symlink() or ledger.actor() not in threads.project_threads():
                raise ValueError(_local_text('panel.labels_9'))
            ledger.FOLDER.mkdir(mode=0o700,exist_ok=True)
        with launcher.instance(args.action, lambda port:make_server(port,setup), lambda:owner(setup)) as server:
            if server:
                serve(server)
    except KeyboardInterrupt:
        pass
    except (ValueError, OSError, sqlite3.Error) as err:
        parser.error(str(err))
