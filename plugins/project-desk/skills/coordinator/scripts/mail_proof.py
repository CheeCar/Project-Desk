"""Confirm one foreground mail operation against an unfinished native tool call.

The host can describe a desktop turn as interrupted to a second client even
while a tool runs. An open turn alone is never proof. Use the service's native
directory and trusted session path, not a path or command supplied by a peer.
Only a fingerprint is shared through the existing membership rendezvous.
"""
from contextlib import ExitStack
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re
import shlex
import sys
import time

import live
import meter
import operations
import threads

READ = frozenset(("members", "inbox", "sent", "show", "conversation"))
WRITE = frozenset(("ask", "reply", "send", "report"))
MAX_TAIL = 2 * 1024 * 1024
SCRIPT = Path(__file__).with_name("desk.py").resolve()


def _digest(actor, args):
    return hashlib.sha256(json.dumps([actor, args], ensure_ascii=True).encode()).hexdigest()


def fingerprint(actor, action):
    if (action not in READ | WRITE or sys.argv[1:3] != ["notify", action]
            or Path(sys.argv[0]).resolve() != SCRIPT):
        return ""
    return _digest(actor, sys.argv[1:])


# A small data grammar for a single foreground command. No JS or shell
# evaluation, variable interpolation, nested calls, redirects or extra steps.
_LITERAL = re.compile(r'''"(?:[^"\\\r\n]|\\.)*"|'(?:[^'\\\r\n]|\\.)*'|\x60(?:[^\x60\\]|\\.)*\x60''')
_FIELD = re.compile(r'''(?:"([A-Za-z_]+)"|'([A-Za-z_]+)'|([A-Za-z_]+))\s*:\s*''')
_NUMBER = re.compile(r"(?:0|[1-9][0-9]{0,8}|true|false|null)\b")


def _literal(token):
    quote, inner = token[0], token[1:-1]
    if quote == '"':
        return json.loads(token)
    if quote == chr(96) and "$" + "{" in inner:
        raise ValueError
    # Translate only literal characters and JSON-compatible escapes.
    parts = []
    for part in re.findall(r"\\.|[^\\]", inner):
        if part == "\\" + quote:
            parts.append(quote)
        elif part == '"':
            parts.append('\\"')
        elif part in ("\n", "\r"):
            parts.append(json.dumps(part)[1:-1])
        else:
            parts.append(part)
    return json.loads('"' + "".join(parts) + '"')


def _arguments(source):
    args = {}
    while source:
        field = _FIELD.match(source)
        if not field:
            raise ValueError
        key = next(k for k in field.groups() if k)
        if key in args:
            raise ValueError
        source = source[field.end():]
        value = _LITERAL.match(source) or _NUMBER.match(source)
        if not value:
            raise ValueError
        args[key] = _literal(value[0]) if value.re is _LITERAL else json.loads(value[0])
        source = source[value.end():].lstrip()
        if source and not source.startswith(","):
            raise ValueError
        source = source[1:].lstrip()
    return args


def _desktop(source):
    if not isinstance(source,str) or len(source)>48000:
        return
    source = source.strip()
    if source.startswith("// @exec:"):
        first,_,source = source.partition("\n")
        pragma = json.loads(first.partition(":")[2])
        if not isinstance(pragma,dict) or any(k not in ("yield_time_ms","max_output_tokens")
                                              or type(v) is not int for k,v in pragma.items()):
            return
    call = re.fullmatch(r"\s*(.*?)await\s+tools\.exec_command\s*\(\s*\{\s*(.*)\}\s*\)(.*?)\s*",source,re.S)
    if not call:
        return
    before,body,after=call.groups()
    before=re.sub(r"\s+","",before)
    after=re.sub(r"\s+","",after).removesuffix(";")
    if (before,after) not in (("",""),("text(",")"),("text((",").output)")):
        # Common two-line display of the result of that same call.
        binding=re.fullmatch(r"\s*(?:const|let|var)\s+([a-zA-Z_]\w*)\s*=\s*",call[1])
        if not binding or not re.fullmatch(r"(?:\s*;\s*|\s*\n\s*)text\s*\(\s*"+re.escape(binding[1])+
                                           r"(?:\.output)?\s*\)\s*;?\s*",call[3]):
            return
    return _arguments(body.strip())


def _command(item):
    """Accept a single direct invocation. Never evaluate shell or tool code."""
    name = item.get("name")
    if item.get("namespace") not in (None,"functions"):
        return
    try:
        if name in ("exec_command", "shell_command") and item.get("type")=="function_call":
            args=json.loads(item["arguments"])
        elif name=="exec" and item.get("type") in ("function_call","custom_tool_call"):
            args=_desktop(item.get("input") or item.get("arguments"))
        else:
            return
        key="command" if name=="shell_command" else "cmd"
        if (not isinstance(args,dict) or set(args)-{key,"workdir","yield_time_ms","max_output_tokens",
                "timeout_ms","login","tty","sandbox_permissions"} or args.get("tty",False) is not False
                or args.get("sandbox_permissions") not in (None,"use_default")
                or "login" in args and type(args["login"]) is not bool
                or any(type(args[k]) is not int for k in ("yield_time_ms","max_output_tokens","timeout_ms") if k in args)):
            return
        cwd=args.get("workdir")
        if cwd is not None and (not isinstance(cwd,str) or Path(cwd)!=Path.cwd()):
            return
        return args.get(key)
    except (KeyError,ValueError,TypeError,RecursionError):
        return


def _match(item, tid, expected, writing):
    text = _command(item)
    if not isinstance(text, str) or len(text) > 24000:
        return False
    try:
        words = shlex.split(text)
    except ValueError:
        return False
    if (len(words) < 5 or Path(words[0]).name not in ("python3", "python")
            or words[1:4] != ["-B", str(SCRIPT), "notify"]
            or words[4] not in (WRITE if writing else READ)):
        return False
    return _digest(tid, words[3:]) == expected


def _stamp(stream):
    info = os.fstat(stream.fileno())
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _session(path, tid, turn, digest, writing, created, reviewer=None):
    with ExitStack() as stack:
        stream = meter._rollout(stack, path, tid)
        stamp = _stamp(stream)
        first = json.loads(stream.readline(512 * 1024))
        if (first["type"] != "session_meta" or first["payload"]["id"] != tid
                or first["payload"]["cwd"] != str(Path.cwd())):
            return
        if stamp[2] - stream.tell() > MAX_TAIL:
            stream.seek(-MAX_TAIL, os.SEEK_END)
            stream.readline(MAX_TAIL)
        started = allowed = False
        pending = set()
        tail=stream.read(MAX_TAIL+1)
        if len(tail)>MAX_TAIL:
            return
        for raw in tail.splitlines(keepends=True):
            if not raw.endswith(b"\n") or len(raw) > MAX_TAIL:
                return
            record = json.loads(raw)
            kind, item = record["type"], record["payload"]
            event = item.get("type")
            if kind in ("session_meta", "compacted") or kind == "event_msg" and event in (
                    "task_started", "task_complete", "turn_aborted", "thread_rolled_back"):
                started = kind == "event_msg" and event == "task_started" and item.get("turn_id") == turn
                allowed = False
                pending.clear()
            elif started and kind == "turn_context":
                allowed = (item.get("turn_id") == turn and item.get("cwd") == str(Path.cwd())
                           and item.get("sandbox_policy", {}).get("type") == "workspace-write")
                if reviewer is not None:
                    allowed = allowed and live._reviewer(dict(approvalPolicy=item.get("approval_policy"),
                        approvalsReviewer=item.get("approvals_reviewer"))) == reviewer
                pending.clear()
            elif allowed and kind == "response_item" and item.get("call_id"):
                if event in ("function_call_output", "custom_tool_call_output"):
                    pending.discard(item["call_id"])
                elif event in ("function_call", "custom_tool_call"):
                    when = datetime.fromisoformat(record["timestamp"].replace("Z", "+00:00"))
                    if (when.tzinfo and -2 <= created - when.timestamp() <= 20
                            and _match(item, tid, digest, writing)):
                        pending.add(item["call_id"])
        if allowed and len(pending) == 1 and _stamp(stream) == stamp:
            return path, stamp


def observe(verified, owner, requests, stop):
    """Observe outside the lifecycle lock and outside SQLite transactions."""
    results = {}
    if not requests or not verified or owner not in verified:
        return results
    try:
        with threads.budget(3, cancel=stop), threads.directory_connection(owner=owner) as (send, current_members):
            if owner not in current_members or current_members.account_project != verified.account_project:
                return results
            for n, (nonce, tid, writing, created, queued) in enumerate(requests):
                if (tid not in verified or tid not in current_members or stop.is_set()
                        or not 0 <= time.time() - created < 10):
                    continue
                read = send("thread/read", dict(threadId=tid, includeTurns=False), 601 + 2*n)
                info = read["thread"]
                live.check_identity(info, tid, verified.account_project)
                if (read.get("threadId", tid) != tid or info.get("forkedFromId")
                        or info.get("source") not in ("cli", "vscode", "appServer")):
                    continue
                page = send("thread/turns/list", dict(threadId=tid, itemsView="summary", limit=1,
                                                      sortDirection="desc"), 602 + 2*n)
                row, = page["data"]
                turn = row["id"]
                if (page.get("threadId", tid) != tid or row.get("threadId", tid) != tid
                        or not isinstance(turn, str) or not turn or row.get("completedAt") is not None
                        or (info["status"]["type"], row["status"]) not in (
                            ("active", "inProgress"), ("notLoaded", "inProgress"), ("notLoaded", "interrupted"))):
                    continue
                if not queue_matches(queued,row,tid):
                    continue
                reviewer = None
                if queued and queued.get("source") == "direct":
                    import pair_queue
                    reviewer = pair_queue.parse(queued)[2]
                proof = _session(info["path"], tid, turn, nonce.split(".")[1], writing, created, reviewer)
                if proof:
                    results[nonce] = tid, (*proof, turn) if reviewer else proof, queued
    except meter.UNAVAILABLE + (IndexError,):
        pass
    return results


def queue_matches(queued,row,tid):
    if not queued:
        return not any(item.get("queuedSubmissionId") for item in row.get("items",[]))
    proof=queued.get("queueProof")
    if queued.get("source")=="direct":
        import pair_queue
        try:
            native=pair_queue.parse(queued)[3]
        except ValueError:
            return False
        messages=[item for item in row.get("items",[]) if item.get("type")=="userMessage"]
        return bool(queued.get("state")=="queued" and queued.get("queuedStamp") and row["id"]!=queued["queuedStamp"]
                    and not queued.get("turn") and not queued.get("readOnlyTurn") and len(messages)==1
                    and messages[0].get("phase")!="steer" and operations._matches(row,native,tid))
    return bool(queued.get("queuedStamp") and row["id"]!=queued["queuedStamp"]
                and not queued.get("readOnlyTurn") and isinstance(proof,str)
                and proof.startswith(operations.MAIL_QUEUE) and operations._matches(row,proof,tid))


def current(proofs, nonce, tid, active):
    if not proofs or not proofs.get(nonce):
        return False
    actor, receipt, queued = proofs[nonce]
    path, stamp = receipt[:2]
    if active != ([queued] if queued else []):
        return False
    try:
        with ExitStack() as stack:
            return actor == tid and _stamp(meter._rollout(stack, path, tid)) == stamp
    except meter.UNAVAILABLE:
        return False
