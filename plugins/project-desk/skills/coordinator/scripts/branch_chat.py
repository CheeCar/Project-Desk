"""Check and branch a stored native conversation. No turn, resume or input RPCs."""
from desk_catalog import native as _local_text
import hashlib
import json
from pathlib import Path

import thread_actions
import threads


def _check(ok, reason=_local_text('branch_chat.check')):
    if not ok:
        raise ValueError(reason)


def _identity(info, tid, project, archived):
    root = Path(info.get("cwd") or "")
    _check(info.get("id") == tid and root.is_absolute() and root.resolve() == Path.cwd()
           and info.get("projectId") == project and not info.get("ephemeral")
           and not info.get("attachedToThreadId") and not info.get("parentThreadId")
           and info.get("source") in ("cli", "vscode", "appServer")
           and info.get("archived", archived) is archived)


def _member(send, tid, archived):
    result = send("thread/list", dict(cwd=str(Path.cwd()), includedThreadIds=[tid],
                  currentAccountOnly=True, modelProviders=[], sourceKinds=["cli", "vscode", "appServer"],
                  archived=archived, useStateDbOnly=True, limit=1), 701)
    _check(not result.get("nextCursor") and len(result["data"]) == 1)
    return result["data"][0]


def project(send, server):
    lead = _member(send, server.owner, False)
    project_id = lead.get("projectId")
    _identity(lead, server.owner, project_id, False)
    return project_id


def inspect(send, server, tid, archived=False):
    """Return only the details needed for a decision, never transcript items or paths."""
    owner = server.owner
    _check(isinstance(tid, str) and threads.THREAD_ID.fullmatch(tid)
           and tid.lower() != owner.lower() and type(archived) is bool)
    project_id = project(send, server)
    _identity(_member(send, tid, archived), tid, project_id, archived)
    info, turn = thread_actions.check_idle(send, server.chats.hub, tid, archived, owner)
    _identity(info, tid, project_id, archived)
    _check(info.get("canAcceptDirectInput") is not False or archived, _local_text('branch_chat.inspect'))
    _check((not turn[1] and not turn[0]) or (isinstance(turn[0], str) and turn[0]),
           _local_text('branch_chat.inspect_2'))
    details = dict(label=(info.get("name") or "").strip()[:160], model=info.get("model"),
                   provider=info.get("modelProvider"), updated=info.get("updatedAt"),
                   forkedFrom=info.get("forkedFromId"), lastTurn=turn[0] or "", hasHistory=bool(turn[0]))
    evidence = [owner, tid, archived, project_id, turn, details, info.get("createdAt"),
                info.get("reasoningEffort"), info.get("historyMode")]
    details["stamp"] = hashlib.sha256(json.dumps(evidence, sort_keys=True).encode()).hexdigest()
    return details


def _unchanged(send, server, tid, source, archived=False):
    _check(inspect(send, server, tid, archived) == source, _local_text('branch_chat.unchanged'))


def fork(send, server, tid, source, title, *, before_fork=None):
    """Pin the copied history to the exact last turn, even if another client writes."""
    _check(isinstance(title, str) and title.strip() and len(title) <= 120, _local_text('branch_chat.fork'))
    project_id = project(send, server)
    existing = {item.lower() for state in (False, True)
                for item in threads._list(send, Path.cwd(), state, account_project=project_id)}
    _unchanged(send, server, tid, source)
    _check(source["hasHistory"], _local_text('branch_chat.fork_2'))
    params = dict(threadId=tid, lastTurnId=source["lastTurn"], excludeTurns=True, ephemeral=False)
    if source["model"]:
        params["model"] = source["model"]
    if source["provider"]:
        params["modelProvider"] = source["provider"]
    if before_fork is not None:
        before_fork()
    reply = send("thread/fork", params, 702)
    info = reply["thread"]
    target = thread_actions.check_item(info, server.owner)
    _check(target.lower() not in existing and target.lower() != tid.lower()
           and info.get("forkedFromId") == tid and not info.get("attachedToThreadId")
           and not info.get("parentThreadId") and info["status"]["type"] == "idle",
           _local_text('branch_chat.fork_3'))
    copied = inspect(send, server, target)
    _check(copied["forkedFrom"] == tid and copied["hasHistory"]
           and all(copied[k] == source[k] for k in ("lastTurn", "model", "provider")),
           _local_text('branch_chat.fork_4'))
    send("thread/name/set", dict(threadId=target, name=title.strip()), 703)
    return target


def _change(send, server, tid, source, archived):
    _unchanged(send, server, tid, source, not archived)
    # Ask about descendants and attachments in both directories, including
    # non-interactive sources. An ordinary history fork is not a descendant.
    members = thread_actions.family(send, tid, not archived, server.owner, "archive")
    _check(set(members) == {tid}, _local_text('branch_chat.change'))
    _unchanged(send, server, tid, source, not archived)
    action = "archive" if archived else "restore"
    result = send(thread_actions.NATIVE[action], dict(threadId=tid), 704)
    _check(isinstance(result, dict) and (archived or result["thread"]["id"] == tid),
           _local_text('branch_chat.change_2'))
    thread_actions.verify(send, dict(action=action, members=[dict(id=tid)]))
    changed = inspect(send, server, tid, archived)
    _check(changed["lastTurn"] == source["lastTurn"], _local_text('branch_chat.change_3'))
    return changed


def archive(send, server, tid, source):
    return _change(send, server, tid, source, True)


def restore(send, server, tid, source):
    return _change(send, server, tid, source, False)
