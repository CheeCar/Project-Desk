"""Project-scoped, previewed native operations. Never infer deletion from a missing row."""
from desk_catalog import native as _local_text
import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3
import threading
import time

import ledger
import threads

NATIVE = {"archive": "thread/archive", "restore": "thread/unarchive", "delete": "thread/delete"}
SOURCES = ["cli", "vscode", "exec", "appServer", "subAgent", "subAgentReview",
           "subAgentCompact", "subAgentThreadSpawn", "subAgentOther", "unknown"]


def handle(tid):
    # An archived row is a management entry, never a conversation link.
    return hashlib.sha256(tid.encode()).hexdigest()


def check_item(item, owner):
    tid = item["id"]
    path = Path(item.get("cwd") or "")
    if (not threads.THREAD_ID.fullmatch(tid) or tid.lower() == owner.lower() or item.get("ephemeral")
            or not path.is_absolute() or path.resolve() != Path.cwd()):
        raise ValueError(_local_text('thread_actions.check_item'))
    return tid


def native_list(send, **filters):
    """Query only the specified family or exact IDs. Include non-interactive sources."""
    cursor = None
    for page in range(10):
        result = send("thread/list", dict(modelProviders=[], cursor=cursor, limit=100,
                      sourceKinds=SOURCES, useStateDbOnly=True, **filters), 210 + page)
        yield from result["data"]
        cursor = result.get("nextCursor")
        if not cursor:
            return
    raise ValueError(_local_text('thread_actions.native_list'))


def family(send, tid, archived, owner, action):
    members = {tid: archived}
    if action not in ("archive", "delete"):
        return members
    for state in (False, True):
        # Discover the complete cascade before account filtering. A hidden
        # descendant must block a destructive action, not disappear from scope.
        for item in native_list(send, archived=state, ancestorThreadId=tid):
            child = check_item(item, owner)
            if child in members or len(members) >= 25:
                raise ValueError(_local_text('thread_actions.family_2'))
            members[child] = state
    for state in (False, True):
        children = {i for i, status in members.items() if i!=tid and status==state}
        if children:
            visible = {check_item(row, owner) for row in native_list(send, archived=state,
                        includedThreadIds=sorted(children), currentAccountOnly=True)}
            if visible != children:
                raise ValueError(_local_text('thread_actions.family_3'))
    for ident in members:
        if any(any(native_list(send, archived=state, attachedToThreadId=ident))
               for state in (False, True)):
            raise ValueError(_local_text('thread_actions.family'))
    return members


def check_idle(send, hub, tid, archived, owner, *, project=..., primary=True):
    if hub.active(tid):
        raise ValueError(_local_text('thread_actions.check_idle'))
    info = send("thread/read", dict(threadId=tid, includeTurns=False), 301)["thread"]
    if (check_item(info, owner) != tid or info.get("archived", archived) is not archived
            or info["status"]["type"] not in ("idle", "notLoaded")):
        raise ValueError(_local_text('thread_actions.check_idle_2'))
    if primary and not threads.independent(info):
        raise ValueError(_local_text('thread_actions.check_idle_3'))
    if project is not ... and info.get("projectId") != project:
        raise ValueError(_local_text('thread_actions.check_idle_4'))
    latest = send("thread/turns/list", dict(threadId=tid, itemsView="summary",
                  sortDirection="desc", limit=1), 302)["data"]
    turn = latest[0] if latest else {}
    if latest and (turn.get("status") not in ("completed", "interrupted", "failed")
                   or not turn.get("completedAt")):
        raise ValueError(_local_text('thread_actions.check_idle_5'))
    # The native queue endpoint is unavailable for archived threads.
    if not archived:
        queue = send("thread/queue/list", dict(threadId=tid, limit=1), 303)
        if queue["data"] != [] or queue.get("nextCursor"):
            raise ValueError(_local_text('thread_actions.check_idle_6'))
    return info, [turn.get("id"), turn.get("status"), turn.get("completedAt"), info.get("updatedAt")]


def prepare(db, server, request, send):
    snapshot = ledger.snapshot(db)
    owner = server.owner
    if snapshot["coordinator"] != owner:
        raise ValueError(_local_text('thread_actions.prepare'))
    if os.getenv("CODEX_THREAD_ID"):
        ledger.require_lead(db)
    workers = {w["id"]:w for w in snapshot["workers"]}
    tid = next((i for i in workers if request.get("thread") in (i,handle(i))), None)
    action = request.get("action")
    if not tid or tid == owner or action not in (*NATIVE,"remove"):
        raise ValueError(_local_text('thread_actions.prepare_2'))
    if type(request.get("revision")) is not int or workers[tid]["revision"] != request["revision"]:
        raise ValueError(_local_text('thread_actions.prepare_3'))
    active = threads._list(send, Path.cwd(), owner=owner)
    archived = threads._list(send, Path.cwd(), True, owner=owner)
    if ((tid in active) == (tid in archived) or owner not in active
            or active.account_project != archived.account_project or ledger.was_deleted(db,tid)):
        raise ValueError(_local_text('thread_actions.prepare_4'))
    state = tid in archived
    if (action=="archive" and state) or (action=="restore" and not state):
        raise ValueError(_local_text('thread_actions.prepare_5'))
    if request.get("archived",state) is not state:
        raise ValueError(_local_text('thread_actions.prepare_6'))
    entries = []
    project_id = active.account_project
    members = family(send, tid, state, owner, action)
    for i in sorted(members, key=lambda i:(i!=tid,i)):
        ledger.check_handover(db,i)
        if action != "restore":
            ledger.check_unsettled(db,i)
        if (ledger.former_coordinator(db,i) or ledger.was_deleted(db,i)
                or i.lower()==(ledger.pending_coordinator(db) or "").lower()):
            raise ValueError(_local_text('thread_actions.prepare_7'))
        info, stamp = check_idle(send,server.chats.hub,i,members[i],owner,
                                 project=project_id,primary=i==tid)
        worker = workers.get(i,{})
        tasks = [dict(id=t["id"],title=t["title"],state=t["state"],archived=t["archived"],
                      revision=t["revision"]) for t in snapshot["tasks"] if t["thread"]==i]
        ids = {t["id"] for t in tasks}
        files = [f for f in snapshot["files"] if f["task"] in ids]
        entries.append(dict(id=i, archived=members[i], stamp=stamp,
                       label=(info.get("name") or worker.get("label") or _local_text('thread_actions.prepare_8'))[:160],
                       revision=worker.get("revision"),tasks=tasks,files=files))
    return dict(action=action, thread=tid, owner=owner, project=project_id, members=entries)


def verify(send, plan):
    action = plan["action"]
    ids = [item["id"] for item in plan["members"]]
    expected = set(ids)
    if "owner" in plan:
        # A change of account can also make every ID disappear. Never turn
        # such a directory response into a confirmed deletion receipt.
        directory = threads._list(send, Path.cwd(), owner=plan["owner"])
        if directory.account_project != plan["project"]:
            raise ValueError(_local_text('thread_actions.verify'))
    states = {s:{r["id"] for r in native_list(send, includedThreadIds=ids, archived=s)
                   if r["id"] in expected} for s in (True,False)}
    if action == "delete":
        if states[True] or states[False]:
            raise ValueError(_local_text('thread_actions.verify_2'))
    else:
        archived = action == "archive"
        if states[archived] != expected or states[not archived]:
            raise ValueError(_local_text('thread_actions.verify_3'))


def apply(db, plan, send):
    tid, action = plan["thread"], plan["action"]
    if action in NATIVE:
        try:
            reply = send(NATIVE[action],dict(threadId=tid),401)
            if not isinstance(reply,dict) or (action=="restore" and reply["thread"]["id"]!=tid):
                raise ValueError
            verify(send,plan)
        except (OSError, KeyError, TypeError, EOFError, ValueError) as exc:
            raise ValueError(_local_text('thread_actions.apply')) from exc
    for item in plan["members"]:
        ident, rev = item["id"], item["revision"]
        if action in ("remove","delete"):
            if rev is not None:
                ledger.detach_worker(db,ident,rev,deleted=action=="delete")
            elif action=="delete":
                ledger.scrub_deleted(db,ident)
        elif rev is not None:
            db.execute("UPDATE workers SET revision=revision+1 WHERE id=?", (ident,))
            for task in item["tasks"]:
                if action=="archive":
                    import gitdesk
                    gitdesk.suspend(db,_local_text('thread_actions.apply_2'),task["id"])
                ledger.event(db,task["id"],action+"-thread "+item["label"])


class Changes:
    def __init__(self):
        self.lock = threading.Lock()
        self.pending = {}

    def process(self, db, server, request, *, editor=False):
        import sidebar
        commit = request["op"]=="thread-apply"
        with self.lock:
            now = time.monotonic()
            self.pending = {k:v for k,v in self.pending.items() if v[0]>now}
            if commit:
                ticket = request.get("ticket")
                saved = self.pending.pop(ticket,None) if isinstance(ticket,str) else None
                if not saved:
                    raise ValueError(_local_text('thread_actions.process'))
            db.execute("BEGIN IMMEDIATE" if commit else "BEGIN")
            with threads.connection(experimental=True) as send:
                plan = prepare(db,server,request,send)
                restore=plan["action"]=="restore"
                sync=restore and bool(ledger.meta(db,sidebar.LINK)) and bool(
                    db.execute("SELECT resolved FROM workers WHERE id=?",(plan["thread"],)).fetchone()[0])
                plan["restoreGroup"]=ledger.meta(db,sidebar.LINK) if sync else None
                digest = hashlib.sha256(json.dumps(plan,sort_keys=True).encode()).digest()
                if not commit:
                    ticket = secrets.token_urlsafe(24)
                    if len(self.pending)>=128:
                        self.pending.pop(next(iter(self.pending)))
                    self.pending[ticket] = (now+120,digest)
                    return dict(ticket=ticket, members=plan["members"],restoreGroup=sync and editor)
                if digest!=saved[1] or saved[0]<=time.monotonic():
                    raise ValueError(_local_text('thread_actions.process_2'))
                if plan["action"]=="delete" and request.get("confirm")!=_local_text('thread_actions.process_4')+plan["thread"][-6:]:
                    raise ValueError(_local_text('thread_actions.process_3'))
                result={}
                try:
                    for member in plan["members"]:
                        sidebar.guard_moves(db, member["id"])
                    apply(db,plan,send)
                    if sync:
                        tid=plan["thread"]
                        revision=plan["members"][0]["revision"]+1
                        ledger.put(db,sidebar._key(tid),f"{revision}/pending")
                        result["sidebar"]="pending"
                    db.commit()
                    # Restoration succeeded even if the optional move fails.
                    # Re-check membership and placement before any section write.
                    if sync and editor:
                        try:
                            verified=threads._list(send,Path.cwd(),only=tid)
                            db.execute("BEGIN IMMEDIATE")
                            if ledger.meta(db,sidebar.LINK)==plan["restoreGroup"]:
                                result=sidebar.edit(db,tid,verified,"sidebar-retry",
                                                    revision,editor=True,rpc=send)
                            db.commit()
                        except (ValueError,KeyError,OSError,RuntimeError,EOFError,sqlite3.Error):
                            db.rollback()
                            result["sidebar"]="pending"
                finally:
                    server.directory.invalidate()
            ids = [m["id"] for m in plan["members"]]
            for tid in ids:
                server.chats.forget(tid)
            return dict(result,ok=True,affected=ids)

