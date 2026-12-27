"""Read history by ID, then send once through the verified owner of that turn."""
from desk_catalog import native as _local_text
import hashlib
import json
import secrets
import threading
import time
import uuid
from pathlib import Path

import ledger
import threads
import channel
import composer
import live
import settings
import operations
import manual_launch


def _source(db, tid, source):
    # Distinguish an independent chat from a failure whose task later closed.
    if source == "chat" and not db.execute("""SELECT 1 FROM task_links l JOIN tasks t ON t.id=l.task
            WHERE l.worker=? AND l.ended IS NULL AND t.state!='done' AND t.archived=0""", (tid,)).fetchone():
        return "thread"
    return source


def visible(items):
    messages = []
    for item in items:
        kind = item.get("type")
        if kind == "userMessage":
            text = composer.display(item.get("content", []))
            role = "user"
        elif kind == "agentMessage" and item.get("phase") != "commentary":
            text, role = item.get("text"), "assistant"
        else:
            continue
        if isinstance(text, str) and text.strip():
            messages.append(dict(role=role, text=text[:16000], truncated=len(text)>16000))
            if kind == "userMessage":
                images = sum(p.get("type") in ("image", "localImage") for p in item.get("content", []))
                if images and not text.startswith(_local_text('conversation.visible')):
                    messages[-1]["imageCount"] = images
    return messages


def _history_boundary(send,tid,evidence,anchor):
    """Find a compression since the last confirmed turn, without reading a transcript.

    Native summaries can omit a manual compression entirely. An empty items
    array is ambiguous, so ask for the typed items on that exact turn. Fail
    conservatively if a bounded scan cannot reach the saved cursor.
    """
    turn=evidence["head"]
    latest=operations.identity(turn["id"])
    cursor=evidence.get("cursor")
    page_data=[turn]
    try:
        for page_no in range(6):
            for row in page_data:
                ident=row["id"]
                if row.get("threadId",tid)!=tid or not isinstance(ident,str) or not ident:
                    raise ValueError
                token=operations.identity(ident)
                items=row.get("items")
                if not items:
                    details=send("thread/items/list",dict(threadId=tid,turnId=ident,limit=64,
                        sortDirection="desc",deferOutput=dict(commandExecution=True,mcpToolCall=True)),180+page_no)
                    if details.get("nextCursor") or any(it.get("turnId")!=ident for it in details["data"]):
                        raise ValueError
                    items=[it["item"] for it in details["data"]]
                if any(it.get("type")=="contextCompaction" for it in items):
                    return {"native":token}
                if token==anchor:
                    return {}
            if not cursor or not page_data or page_no==5:
                break
            response=send("thread/turns/list",dict(threadId=tid,sortDirection="desc",itemsView="summary",
                          limit=3,cursor=cursor),190+page_no)
            page_data=response["data"]
            cursor=response.get("nextCursor")
    except (ValueError,OSError,EOFError,KeyError,TypeError,AttributeError,RuntimeError):
        pass
    return {"gap":latest}


def _progress(turn, items, partial):
    """Presentation only. Progress must never become a reply or handoff evidence."""
    # Retain only public updates and activity categories, never command arguments,
    # tool results, patch contents or reasoning. Prefer recent events on long turns.
    actions = {"commandExecution": "command", "fileChange": "edit", "webSearch": "search",
               "mcpToolCall": "tool", "dynamicToolCall": "tool"}
    entries = []
    files = set()
    after = 0
    for item in items:
        kind = item.get("type")
        if kind == "agentMessage" and item.get("phase") == "commentary":
            text = item.get("text")
            if isinstance(text, str) and text.strip():
                entries.append(dict(kind="commentary", text=text, after=after))
        elif isinstance(kind, str) and kind in actions:
            state = item.get("status")
            if kind == "fileChange" and state == "completed" and isinstance(item.get("changes"),list):
                files.update(change["path"] for change in item["changes"] if isinstance(change,dict)
                             and isinstance(change.get("path"),str) and change["path"])
            entry = dict(kind=actions[kind], after=after)
            if state in ("inProgress", "failed", "declined"):
                entry["state"] = state
            entries.append(entry)
        elif not partial and kind in ("userMessage", "agentMessage") and visible([item]):
            after += 1
    if not entries:
        return None
    # A partial page does not tell us where earlier steers occurred. Put its
    # tail after the summary prompt, before the final answer.
    if partial:
        for entry in entries:
            entry["after"] = int(bool(turn["messages"] and turn["messages"][0]["role"] == "user"))
    remaining = 16000
    for entry in reversed(entries):
        if "text" in entry:
            if len(entry["text"]) > remaining:
                partial = True
                entry["text"] = entry["text"][:remaining]
            remaining -= len(entry["text"])
    return dict(turn=turn["id"], files=len(files),
                ended=bool(turn["completedAt"]) or turn["status"] in ("completed","failed"),
                partial=partial, items=[e for e in entries if e.get("text") != ""])


def _belongs(row, tid, turn=None):
    # Older entries omit threadId. Explicit foreign identifiers are never usable.
    return (isinstance(row,dict) and row.get("threadId",tid)==tid and
            (turn is None or row.get("turnId",turn)==turn))


def _queue_rows(reply, tid):
    """Only an empty, complete page for this worker can authorize new input."""
    data = reply.get("data") if _belongs(reply, tid) else None
    if (isinstance(data, list) and (data or not reply.get("nextCursor"))
            and all(_belongs(row, tid) for row in data)):
        return data


def _display_details(send, tid, turn, number, progress):
    summary,ident=turn["messages"],turn["id"]
    try:
        details=send("thread/items/list",dict(threadId=tid,turnId=ident,limit=100,
            sortDirection="desc",deferOutput=dict(commandExecution=True,mcpToolCall=True)),number)
        rows=details.get("data") if _belongs(details,tid,ident) else None
        if (not isinstance(rows,list) or not 0<len(rows)<=100 or
                not all(_belongs(row,tid) and row.get("turnId")==ident
                        and _belongs(row.get("item"),tid,ident) for row in rows)):
            return summary,None
        items=[row["item"] for row in reversed(rows)]
        partial=bool(details.get("nextCursor"))
        public=visible(items)
        shown=summary if partial else public
        if progress is None:
            return shown,None  # No display merge for handoff evidence.
        # A lagging detail stream must not erase the prompt or final answer
        # already in the summary. Only use partial details as a display tail.
        if not shown:
            shown=summary or public
            partial=True
        elif not partial and summary and summary[0]["role"]=="user" and shown[0]["role"]!="user":
            shown=[summary[0],*shown]
            partial=True
        tail=public if details.get("nextCursor") else summary
        if tail and tail[-1]["role"]=="assistant" and shown and shown[-1]["role"]!="assistant":
            shown=[*shown,tail[-1]]
        return shown,_progress(turn,items,partial)
    except (ValueError,KeyError,TypeError,AttributeError):
        return summary,None  # Optional detail RPC unavailable or incompatible.


def page(send, tid, limit, include_steers=False, *, evidence=None, progress=None, window=None):
    # Summary turns include full inline images. Three 3 MiB uploads expand to
    # 12 MiB in base64, below the 16 MiB stdio limit. Retain only display data.
    params = dict(threadId=tid, sortDirection="desc", itemsView="summary")
    turns = []
    cursor = None
    seen,cursors=set(),set()
    while len(turns) < limit:
        size = min(limit-len(turns), 3) if include_steers else limit
        result = send("thread/turns/list", dict(params, limit=size), 104)
        rows=result.get("data") if _belongs(result,tid) else None
        if not isinstance(rows,list):
            if not turns:
                raise ValueError(_local_text('conversation.page'))
            if window is not None: window.clear()
            cursor=None
            break
        start=len(turns)
        invalid=False
        for turn in rows:
            ident=turn.get("id") if _belongs(turn,tid) else None
            if (not isinstance(ident,str) or not ident.strip() or ident in seen
                    or not isinstance(turn.get("items",[]),list)
                    or not all(_belongs(item,tid,ident) for item in turn.get("items",[]))):
                if not turns:
                    raise ValueError(_local_text('conversation.page'))
                invalid=True
                break
            seen.add(ident)
            if evidence is not None and not turns:
                evidence.update(head=turn,cursor=result.get("nextCursor"))
                if (turn.get("threadId",tid)==tid and evidence.get("proof") and isinstance(turn.get("id"),str)
                        and operations._matches(turn,evidence["proof"],tid)):
                    evidence["consumed"]=True
                for item in turn.get("items",[]):
                    if item.get("type")=="contextCompaction" and isinstance(turn.get("id"),str):
                        evidence["native"]=operations.identity(turn["id"])
            turns.append(dict(id=turn.get("id"), status=turn.get("status"), startedAt=turn.get("startedAt"),
                              completedAt=turn.get("completedAt"), messages=visible(turn.get("items", []))))
            if len(turns)==limit:
                break
        if invalid:
            if window is not None: window.clear()
            cursor=None
            break
        cursor = result.get("nextCursor")
        if not start and window is not None and include_steers and len(turns)>1:
            # Only a display hint. Always re-read the latest turn, native
            # permissions, model and queue. No transcript or ticket is cached.
            key=operations.identity(json.dumps([window["scope"],tid,limit,turns[0]["id"],
                                                turns[1:],bool(cursor)],sort_keys=True))
            window["key"]=key
            if window["known"]==key:
                window["headOnly"]=True
                turns=turns[:1]
                break
        if not (include_steers and cursor and rows):
            break
        if not isinstance(cursor,str) or cursor in cursors:
            if window is not None: window.clear()
            cursor=None
            break
        cursors.add(cursor)
        params["cursor"] = cursor
    messages = []
    for index,turn in enumerate(reversed(turns)):
        shown=turn["messages"]
        # The normal summary omits in-turn user messages. Request only the display
        # items for this turn and defer tool outputs. Do not retain tool payloads.
        if include_steers:
            shown,block=_display_details(send,tid,turn,120+index,progress)
            if block:
                block["start"]=len(messages)
                progress.append(block)
        first=True
        for m in shown:
            if m["role"]=="user":
                if not first:
                    m["phase"]="steer"
                first=False
            at=turn.get("startedAt") if m["role"]=="user" else (turn.get("completedAt") or turn.get("startedAt"))
            if type(at) in (int,float) and at>0:
                m["at"]=at
            messages.append(dict(m,turn=turn.get("id")))
        if include_steers and turn.get("completedAt") and turn.get("status") in ("interrupted","failed"):
            messages.append(dict(role="notice",text=_local_text('conversation.page_2') if turn["status"]=="interrupted" else _local_text('conversation.page_3'),
                                 turn=turn.get("id")))
    latest = turns[0] if turns else {}
    stamp = (latest.get("id"), latest.get("status"), latest.get("completedAt"))
    return stamp, messages, bool(cursor)


class SendTicketError(ValueError):
    """A known unused, expired offer differs from a missing or consumed one."""
    def __init__(self,unused):
        self.reason="unused-expired" if unused else "check-receipt"
        super().__init__(_local_text("conversation.expired") if unused else _local_text("conversation.ticket_state"))


class Conversations:
    def __init__(self,managed=False):
        self.managed=managed
        self.lock = threading.Lock()
        self.offers = {}
        self.reads = {}
        self.sending = set()
        self.queued = {}
        self.hub = live.Hub()
        self.notices = {}

    def notice(self, kind, tid, turn):
        # A different app-server may own this turn. An optional permission
        # hook observes a prompt, not its result. Never infer authorization.
        if not threads.THREAD_ID.fullmatch(tid) or not threads.THREAD_ID.fullmatch(turn):
            return
        with self.lock:
            if kind == "ask":
                if len(self.notices) >= 128:
                    self.notices.pop(next(iter(self.notices)))
                self.notices[tid] = (turn, time.monotonic() + 120)
            elif kind == "clear" and self.notices.get(tid, (None,))[0] == turn:
                self.notices.pop(tid, None)

    def _recent_request(self, tid, stamp, runtime):
        turn, status, completed = stamp
        with self.lock:
            previous, expiry = self.notices.get(tid, (None, 0))
            if expiry <= time.monotonic() or (previous == turn and (
                    completed is not None or status in ("completed", "failed"))):
                self.notices.pop(tid, None)
                return False
            # A separate app-server may see an unfinished desktop turn as
            # interrupted with no end timestamp. Only relay a matching hook.
            return previous == turn and (
                (runtime == "notLoaded" and status in ("inProgress", "interrupted"))
                or (runtime == "active" and status == "inProgress"))

    def forget(self, tid):
        with self.lock:
            self.notices.pop(tid, None)
            self.offers.pop(tid, None)
            self.reads.pop(tid,None)
            self.queued.pop(tid, None)
        with self.hub.lock:
            run = self.hub.by_id.get(tid)
            if run and not run.active:
                self.hub.by_id.pop(tid, None)

    def invalidate_offers(self, tid):
        """Retire both outstanding send tickets and reads overtaken by compaction."""
        with self.lock:
            self.offers.pop(tid, None)
            self.reads.pop(tid, None)

    def queued_item(self, tid, owner, pending, *, db):
        # The queue is shared with desktop clients. Offer withdrawal only for an
        # unchanged item this process enqueued and can still identify exactly.
        with self.lock:
            saved = self.queued.get(tid)
            if not saved or not pending:
                return None
            row = pending[0]
            if not _belongs(row, tid) or (owner, row.get("id"), row.get("clientUserMessageId")) != saved[:3]:
                return None
            parts = row.get("input", [])
            if (not isinstance(parts, list) or len(parts)!=1 or not _belongs(parts[0], tid)
                    or parts[0].get("type")!="text"):
                return None
            text = parts[0].get("text")
            if not isinstance(text,str) or hashlib.sha256(text.encode()).digest()!=saved[3]:
                return None
        if self.managed:
            # A stale desktop page can outlive the original queue slot. Check
            # the persisted proof again under the withdrawal transaction.
            worker = operations.identity(tid)
            held = [r for r in operations.active(db, owner) if r["worker"] == worker]
            if (len(saved) < 8 or len(held) != 1 or held[0]["state"] != "queued" or not held[0].get("queueProof")
                    or held[0]["queueProof"] != saved[7]):
                return None
        return dict(key=saved[4], text=text[:saved[5]])

    def withdraw(self, db, owner, tid, revision, key):
        if not threads.THREAD_ID.fullmatch(tid) or tid==owner:
            raise ValueError(_local_text('conversation.withdraw'))
        with threads.connection(experimental=True) as send:
            valid = threads._list(send,Path.cwd())
            db.execute("BEGIN IMMEDIATE")
            self._check(db,owner,tid,revision,valid)
            info = send("thread/read",dict(threadId=tid,includeTurns=False),103)
            if not _belongs(info, tid):
                raise ValueError(_local_text('conversation.check'))
            live.check_identity(info["thread"], tid, getattr(valid, "account_project", ...))
            pending = _queue_rows(send("thread/queue/list",dict(threadId=tid,limit=1),104), tid)
            item = self.queued_item(tid,owner,pending,db=db)
            if not item or item["key"]!=key:
                raise ValueError(_local_text('conversation.withdraw_2'))
            with self.lock:
                saved = self.queued.get(tid)
                if not saved or saved[4] != key:
                    raise ValueError(_local_text('conversation.withdraw_2'))
            response = send("thread/queue/delete",dict(threadId=tid,queuedSubmissionId=pending[0]["id"]),105)
            if (not _belongs(response, tid) or response.get("deleted") is not True
                    or response.get("queuedSubmissionId", saved[1]) != saved[1]):
                raise ValueError(_local_text('conversation.withdraw_3'))
            settings.restore_withdrawn(db,tid,saved[6])
            if self.managed:
                operations.withdrawn(db,owner,tid)
            with self.lock:
                self.queued.pop(tid,None)
            return {"withdrawn":True}

    def _ticket_state(self, tid, token):
        offer = self.offers.get(tid)
        if not offer or tid in self.sending or not isinstance(token,str) or not token:
            raise SendTicketError(False)
        if offer[0]!=token or time.monotonic()>=offer[1]:
            raise SendTicketError(token==offer[0] or token==offer[3])
        return offer[2]

    def check_upload(self, owner, tid, revision, token):
        # No reservation or deadline extension. The final send must still
        # consume this same ticket and revalidate the native conversation.
        with self.lock:
            if type(revision) is not int or self._ticket_state(tid, token)[:2] != (owner, revision):
                raise ValueError(_local_text('conversation.check_upload'))

    def _consume(self, tid, token):
        with self.lock:
            state = self._ticket_state(tid, token)
            del self.offers[tid]
            self.reads.pop(tid,None)
            self.sending.add(tid)
            return state

    def _offer(self, tid, state, observation, renew=None):
        with self.lock:
            if tid in self.sending:
                return None
            now=time.monotonic()
            offer=self.offers.get(tid)
            same=offer and offer[2]==state
            expired=same and offer[1]<=now
            if renew is not None:
                # Require a fresh native read on the same head. Consuming an
                # offer discards both IDs, including across concurrent tabs.
                if (not same or self.reads.get(tid) is not observation or
                        not (expired and renew==offer[0] or renew==offer[3])):
                    return None
                if not expired:
                    self.offers[tid]=(*offer[:3],None)
                    return offer[0]
            if not same or expired:
                if self.reads.get(tid) is not observation:
                    return None
                prior=offer[0] if expired and renew is None else None
                self.offers[tid]=(secrets.token_urlsafe(24),now+90,state,prior)
            return self.offers[tid][0]

    def models(self, db, owner, tid, revision):
        """Read settings without resuming, sending or issuing a conversation ticket."""
        if not threads.THREAD_ID.fullmatch(tid) or tid == owner or type(revision) is not int:
            raise ValueError(_local_text('conversation.models'))
        with threads.connection(experimental=True) as send:
            verified = threads._list(send, Path.cwd())
            self._check(db, owner, tid, revision, verified)
            info = send("thread/read", dict(threadId=tid, includeTurns=False), 103)["thread"]
            live.check_identity(info, tid, getattr(verified,"account_project",...))
            result = composer.models(send, info)
        ledger.require_active(db)
        self._check(db, owner, tid, revision, verified)
        return result

    def _head_ready(self, db, owner, tid, stamp, runtime, paginated, run):
        """Evaluate the observed head without issuing or consuming a ticket."""
        import contextdesk
        turn, status, ended = stamp
        if not turn or not ended or runtime not in ("idle", "notLoaded"):
            return False
        # A terminal event may arrive before the native history index catches up.
        if run and not run.active:
            if run.state == "completed" and run.turn != turn and getattr(run, "previous_turn", None) == turn:
                return False
            if isinstance(run, contextdesk._Compact) and any(
                    row["turn"] == run.turn and row["worker"] == operations.identity(tid)
                    for row in operations.active(db, owner)):
                return False
        terminal = (status == "completed" or paginated and status in ("interrupted", "failed")
                    or run and run.turn == turn and run.state in live.FINAL and status == run.state)
        return bool(terminal and not self.hub.active(tid))

    def request(self, db, owner, tid, revision, limit=8, text=None, token=None, realtime=False, before_send=None,
                automatic=False, source="chat", job=None, reservation=None, recovery_turn=None, composer_data=None,
                *, allow_auto=True, read_only=False, reviewer=None, history_key=None, basic_session=False, renew=None):
        if not threads.THREAD_ID.fullmatch(tid) or tid == owner:
            raise ValueError(_local_text('conversation.request'))
        if type(limit) is not int or not 1 <= limit <= 40:
            raise ValueError(_local_text('conversation.request_2'))
        if history_key is not None and (text is not None or not isinstance(history_key,str) or len(history_key)!=64):
            raise ValueError(_local_text('conversation.request_3'))
        if renew is not None and (text is not None or not isinstance(renew,str) or len(renew)!=32):
            raise ValueError(_local_text('conversation.check_upload'))
        if reviewer is not None and (
                reviewer not in ("user", "auto_review") or text is None or not realtime or automatic
                or read_only or source != "chat" or before_send is not None or job is not None
                or reservation is not None or recovery_turn is not None):
            raise ValueError(_local_text('conversation.request_4'))
        options = composer.parse(composer_data)
        if options and (text is None or not realtime or automatic or source != "chat"):
            raise ValueError(_local_text('conversation.request_5'))
        consumed=False
        observation=object()
        if text is not None:
            if not isinstance(text, str) or not text.strip() or len(text)>4000:
                raise ValueError(_local_text('conversation.request_6'))
            ledger.require_dispatch(db)
            ledger.check_handover(db,tid)
            self.check_upload(owner,tid,revision,token)
        else:
            with self.lock:
                self.reads[tid]=observation
        try:
            with threads.directory_connection() as (send, verified):
                self._check(db, owner, tid, revision, verified)
                read = send("thread/read", {"threadId":tid, "includeTurns":False}, 103)
                if read.get("threadId",tid)!=tid:
                    raise ValueError(_local_text('conversation.check'))
                info = read["thread"]
                live.check_identity(info,tid,getattr(verified,"account_project",...))
                if options:
                    options = options.for_thread(info.get("modelProvider"))
                paginated=info.get("historyMode")=="paginated"
                evidence={} if text is not None else None
                if evidence is not None:
                    receipt=settings.delivery(db,tid) or {}
                    evidence["proof"]=receipt.get("proof") or receipt.get("pending")
                progress = [] if text is None else None
                window = (dict(scope=[owner,revision,info.get("projectId"),info.get("sessionId")],known=history_key)
                          if paginated and text is None else None)
                stamp, messages, more = page(send, tid, limit if text is None else 1,
                                              include_steers=paginated and text is None,evidence=evidence,
                                              progress=progress,window=window)
                if text is not None:
                    # Never consume a ticket on a foreign native head. Check
                    # again under the lock in case another send won the race.
                    previous=self._consume(tid,token)
                    consumed=True
                status = info["status"] if isinstance(info.get("status"), dict) else {}
                runtime = status.get("type", "unknown")
                run = self.hub.lookup(tid)
                import contextdesk
                ready = self._head_ready(db, owner, tid, stamp, runtime, paginated, run)
                state = (owner,revision,*stamp,info.get("projectId"),info.get("sessionId"),
                         paginated,composer.model_settings(info),ledger.meta(db,"project-revision"))
                pending = None
                try:
                    queue = send("thread/queue/list", {"threadId":tid, "limit":1}, 105)
                    pending = _queue_rows(queue, tid)
                except ValueError:
                    if text is not None:
                        raise ValueError(_local_text('conversation.request_14'))
                recorded, was_read_only = None, False
                if ready or text is None and not (run and run.active):
                    recorded, was_read_only = contextdesk.recorded_access(info,tid,stamp[0])
                state=(*state,recorded,was_read_only)
                preserve_manual=(realtime and recorded=="user" and reviewer is None and
                                 (not automatic and source=="chat" or source=="direct"))
                if text is not None:
                    marks=contextdesk.delivery_marks(info,tid,run)
                    if "native" in evidence:
                        marks["native"]=evidence["native"]
                    elif ("session" not in marks and ready and receipt.get("turn")
                          and not receipt.get("reset") and not evidence.get("consumed")):
                        marks.update(_history_boundary(send,tid,evidence,receipt.get("cursor") or receipt["turn"]))
                # Recheck after the potentially slow fetch, including handoff and unbind.
                db.execute("BEGIN" if text is None else "BEGIN IMMEDIATE")
                row = self._check(db, owner, tid, revision, verified)
                if text is None:
                    can_send = (ready and pending == [] and not row["resolved"]
                                and ledger.project_state(db)=="active" and ledger.dispatch_allowed(db)
                                and not manual_launch.pending(db,tid=tid))
                    import successor
                    ticket = self._offer(tid,state,observation,renew) if can_send and not successor.is_locked(db,tid) else None
                    flags = status.get("activeFlags")
                    desktop_approval = (runtime == "active" and isinstance(flags, list)
                                        and "waitingOnApproval" in flags and not (run and run.active))
                    return dict(thread=tid, revision=revision, messages=messages, more=more, turn=stamp[0], progress=progress,
                                historyKey=(window or {}).get("key"),headOnly=bool(window and window.get("headOnly")),
                                modelSettings=composer.model_settings(info), recordedReviewer=recorded,
                                reviewEvidence=contextdesk.review_evidence(db,owner,info,tid,stamp[0],recorded,was_read_only),
                                recordedReadOnly=was_read_only,
                                complete=ready, runtime=runtime, status=stamp[1], paginated=paginated,
                                desktopApproval=desktop_approval,
                                desktopApprovalSignal=not (run and run.active) and self._recent_request(tid,stamp,runtime),
                                live=run.view() if run and (run.active or run.turn==stamp[0]) else None,
                                withdrawal=self.queued_item(tid,owner,pending,db=db), contextPending=settings.deferred(db,tid),
                                queued=None if pending is None else bool(pending),ticket=ticket,
                                renewed=bool(renew and ticket))
                ledger.require_dispatch(db)
                ledger.check_handover(db,tid)
                if reviewer is not None and (not paginated or info.get("canAcceptDirectInput") is False):
                    raise ValueError(_local_text('conversation.request_7'))
                if options and (not paginated or info.get("canAcceptDirectInput") is False):
                    raise ValueError(_local_text('conversation.request_8'))
                recover = recovery_turn is not None
                paired = automatic and source=="direct" and bool(getattr(before_send,"pair",None))
                changed = operations.SlotBusy if paired else ValueError
                if (not ready or state != previous or pending != [] or row["resolved"]
                    or (automatic and not recover and stamp[1]!="completed")
                    or (recover and (not automatic or not before_send or stamp[:2]!=(recovery_turn,"failed")))):
                    raise changed(_local_text('conversation.request_9'))
                if self.managed:
                    operations.ensure(db,owner,tid)
                if evidence.get("consumed"):
                    settings.settle_context(db,tid,evidence["proof"],stamp[0],stamp[1])
                if stamp[1] in ("failed","interrupted") and (receipt.get("keep") or
                        receipt.get("turn")==operations.identity(stamp[0])):
                    settings.invalidate(db,tid)
                if before_send:
                    before_send(verified)
                if (read_only or reservation is not None) and not automatic:
                    raise ValueError(_local_text('conversation.request_10'))
                # Only a definite rejection *before* turn/start permits a queue fallback.
                # A time-out or an uncertain outcome never causes a second submission.
                if realtime and info.get("historyMode")=="paginated":
                    candidate=live.Run(tid)
                    candidate.previous_turn=stamp[0]
                    if reservation is not None:
                        import timetable
                        candidate.read_only_turn=timetable.read_only(db,owner,reservation)
                    else:
                        candidate.read_only_turn=read_only
                    candidate.owner=owner
                    candidate.automatic=automatic
                    candidate.basic_session=basic_session
                    candidate.account_project=getattr(verified,"account_project",...)
                    candidate.context_config=contextdesk.resume_config(db,tid)
                    try:
                        candidate.connect()
                    except channel.Occupied:
                        candidate.close()
                        if reviewer is not None:
                            raise ValueError(_local_text('conversation.request_15')) from None
                        if options:
                            raise ValueError(_local_text('conversation.request_16')) from None
                    except Exception:
                        candidate.close()
                        raise
                    else:
                        return self._start_live(db, candidate, revision, stamp, text, marks, before_send,
                                                source, job, reservation, options=options, reviewer=reviewer,
                                                preserve_manual=preserve_manual, changed=changed, allow_auto=allow_auto)
                    # Only a definite busy writer before turn/start can reach here.
                    # Give a transient owner one retry to release its live writer.
                    desktop=(paired and self.managed and not basic_session and not read_only and
                             job is None and reservation is None and not recover and
                             getattr(before_send,"desktop",False))
                    if desktop:
                        current=threads._list(send,Path.cwd(),owner=owner)
                    if page(send,tid,1)[0]!=stamp:
                        raise changed(_local_text('conversation.request_12'))
                    queue=send("thread/queue/list",dict(threadId=tid,limit=1),107)
                    if _queue_rows(queue, tid) != []:
                        raise changed(_local_text('conversation.request_12'))
                    if desktop:
                        if (recorded in ("user","auto_review") and not was_read_only
                                and not info.get("forkedFromId") and info.get("source") in ("cli","vscode","appServer")):
                            import pair_queue
                            return pair_queue.enqueue(db,send,owner,tid,stamp[0],recorded,before_send,current)
                        before_send.blocked=True
                if automatic:
                    raise channel.Occupied(_local_text('conversation.request_11'))
                if preserve_manual:
                    raise ValueError(_local_text("conversation.keep_manual"))
                return self._enqueue(db, send, owner, tid, text, stamp[0], marks, source, before_send,
                                     basic_session=basic_session, read_only=read_only,
                                     project=getattr(verified, "account_project", ...))
        finally:
            with self.lock:
                if self.reads.get(tid) is observation:
                    self.reads.pop(tid,None)
                if consumed:
                    self.sending.discard(tid)

    def _start_live(self, db, candidate, revision, stamp, text, marks, before_send,
                    source, job, reservation, *, options, reviewer, preserve_manual, changed, allow_auto):
        """Revalidate the connected writer and submit once. Never fall back after this point."""
        owner, tid = candidate.owner, candidate.tid
        try:
            rpc=candidate.pipe.call
            current_members=threads._list(rpc,Path.cwd())
            if getattr(current_members, "account_project", ...) != candidate.account_project:
                raise ValueError(_local_text('conversation.check'))
            self._check(db,owner,tid,revision,current_members)
            if options:
                candidate.verify_options(options)
            if reviewer is not None:
                candidate.select_reviewer(reviewer)
            elif preserve_manual and candidate.reviewer!="user":
                raise ValueError(_local_text("conversation.keep_manual"))
            if (page(rpc,tid,1)[0]!=stamp or
                    _queue_rows(rpc("thread/queue/list",dict(threadId=tid,limit=1)), tid) != []):
                raise changed(_local_text('conversation.request_12'))
            if candidate.automatic or isinstance(before_send, operations.DeliveryAttempt):
                before_send(current_members)
                if source=="direct" and getattr(before_send,"mail_binding",None):
                    if getattr(before_send,"pair",False) and candidate.sandbox_type!="workspaceWrite":
                        raise ValueError(_local_text("thread_pair.blocked"))
                    candidate.exchange=getattr(before_send,"exchange",None)
                    candidate.mail_binding=before_send.mail_binding
            ledger.require_dispatch(db)
            self.hub.register(candidate)
            on_input = getattr(before_send, "before_input", None)
            if on_input:
                candidate.before_input = on_input
            try:
                if options:
                    result = settings.begin(db, candidate, text, marks=marks, options=options)
                else:
                    result = settings.begin(db, candidate, text, marks=marks)
            finally:
                if on_input:
                    del candidate.before_input
            if self.managed:
                operations.record(db,owner,tid,candidate.turn,_source(db,tid,source),job,reservation,
                                  allow_auto=allow_auto,read_only=candidate.read_only_turn,
                                  project=candidate.account_project)
            return dict(queued=False,live=result)
        except Exception:
            candidate.close()
            raise

    def _enqueue(self, db, send, owner, tid, text, baseline, marks, source, before_send, *,
                 basic_session, read_only, project):
        """Called under the send transaction after the live and approval gates."""
        ledger.require_dispatch(db)
        mid = str(uuid.uuid4())
        prior = settings.delivery(db, tid)
        # Desktop queue admission never confirms delivery of additional context.
        _, scope = settings.plan_turn(db, tid, text, marks=marks, private=not basic_session)
        packet = dict(threadId=tid, clientUserMessageId=mid,
                      input=[dict(type="text", text=text, text_elements=[])])
        on_input = getattr(before_send, "before_input", None)
        if on_input:
            on_input()
        try:
            result = send("thread/queue/add", packet, 106)
            submitted = result["queuedSubmission"]
            if (not _belongs(result, tid) or not _belongs(submitted, tid)
                    or submitted.get("clientUserMessageId") != mid
                    or result.get("clientUserMessageId", mid) != mid):
                raise ValueError
            if "input" in submitted:
                part, = submitted["input"]
                if not _belongs(part, tid) or part.get("type") != "text" or part.get("text") != text:
                    raise ValueError
            # Older native clients omit the submission ID. Keep their admission
            # response but never infer ownership, withdrawal or consumption.
            ident = submitted.get("id")
            if ("id" in submitted and (not isinstance(ident, str) or not ident.strip())
                    or result.get("queuedSubmissionId", ident) != ident):
                raise ValueError
        except (ValueError, OSError, EOFError, TypeError, KeyError):
            raise ValueError(_local_text('conversation.request_13')) from None
        proof = operations.queue_proof(ident, mid, text, worker_mail=not basic_session and not read_only and source=="chat")
        deferred = settings.note_queue(db, tid, scope, proof)
        if self.managed:
            operations.record(db, owner, tid, None, _source(db, tid, source), queued=True,
                              baseline=baseline, proof=proof, project=project)
        if ident:
            with self.lock:
                self.queued[tid] = (owner, ident, mid, hashlib.sha256(text.encode()).digest(),
                                    secrets.token_urlsafe(18), len(text), prior, proof)
        return {"queued":True,"contextPending":True} if deferred else {"queued":True}

    def control(self, db, owner, request, *, basic_session=False):
        if request.get("op")=="steer" and request.get("composer") is not None:
            raise ValueError(_local_text('conversation.control'))
        tid=request.get("thread")
        if not isinstance(tid,str) or not threads.THREAD_ID.fullmatch(tid) or tid==owner:
            raise ValueError(_local_text('conversation.control_2'))
        run=self.hub.lookup(tid)
        if not run or run.turn!=request.get("turn"):
            raise ValueError(_local_text('conversation.control_3'))
        revision=request.get("revision")
        if request["op"]=="watch":
            self._check(db,owner,tid,revision,{tid,owner})
            result=run.view(run.turn,request.get("after"))
            self._check(db,owner,tid,revision,{tid,owner})
            return result
        if not run.active:
            raise ValueError(_local_text('conversation.control_4'))
        verified=threads._list(run.pipe.call,Path.cwd())
        if request["op"]=="steer":
            import contextdesk
            marks=contextdesk.delivery_marks(getattr(run,"context_source",{}),tid,run)
        db.execute("BEGIN IMMEDIATE")
        row=self._check(db,owner,tid,revision,verified)
        if request["op"]=="steer" or (request["op"]=="decide-request" and request.get("action")!="deny"):
            ledger.require_dispatch(db)
            ledger.check_handover(db,tid)
        if row["resolved"] and request["op"]!="interrupt":
            raise ValueError(_local_text('conversation.control_5'))
        if request["op"]=="steer" and isinstance(request.get("text"),str):
            context,scope=settings.plan_turn(db,tid,request["text"],marks=marks,separate=True,
                                              private=not (basic_session or getattr(run,"basic_session",False)),
                                              direct=not getattr(run,"automatic",False),
                                              worker=not (getattr(run,"review_only",False) or getattr(run,"read_only_turn",False)))
            if scope:
                result=run.control(request,context=context)
                if result.get("turn")==run.turn and result.get("status") not in ("lost","failed","interrupted"):
                    settings.confirm(db,tid,scope,run.turn)
                return result
        return run.control(request)

    def launch(self,db,owner,task,text,source="chat",*,job=None,reservation=None,
               before_start=None,before_input=None,manual=None):
        import workflow
        ledger.require_dispatch(db)
        if self.managed:
            operations.ensure(db,owner)
        if task is not None:
            workflow.check(db,task["id"],"working")
            if manual_launch.pending(db,task=task["id"]):
                raise ValueError(manual_launch.UNKNOWN)
        # Only a fresh, server-generated identity can be associated here. Paginated
        # conversations may not appear in the native directory until the first input.
        if (task is None and not manual) or (task is not None and
                (task["thread"] or task["archived"] or task["state"]!="queued")):
            raise ValueError(_local_text('conversation.launch'))
        title=task["title"] if task is not None else manual.title
        previous=threads.project_threads()
        if owner not in previous:
            raise ValueError(_local_text('conversation.launch_2'))
        import contextdesk
        import model_defaults
        run=live.Run(None)
        if reservation is not None:
            import timetable
            run.read_only_turn=timetable.read_only(db,owner,reservation)
        elif source=="batch":
            run.read_only_turn=not workflow._paths(db,task["id"])
        run.owner=owner
        run.account_project=getattr(previous,"account_project",...)
        run.context_config=contextdesk.start_config(db)
        if manual:
            run.before_start=manual.reserve
            run.after_start=lambda: manual.created(run)
        if before_start:
            run.before_start=lambda: before_start(previous)
        if before_input:
            run.before_input=lambda: before_input(previous)
        try:
            choice=model_defaults.read(db)["worker"]
            if choice is not None:
                run.use_defaults(choice)
            run.existing_ids={tid.lower() for tid in previous}
            run.existing_ids.update(row[0].lower() for row in db.execute("SELECT id FROM workers"))
            run.connect(title)
            if (run.tid.lower() in run.existing_ids
                    or ledger.was_deleted(db,run.tid) or ledger.former_coordinator(db,run.tid)
                    or run.tid.lower()==(ledger.pending_coordinator(db) or "").lower()):
                raise ValueError(_local_text('conversation.launch_3'))
            del run.existing_ids
            self.hub.register(run)
            if manual:
                manual.begin(run,text)
            else:
                settings.begin(db,run,text,fresh=True)
            if task is not None:
                ledger.bind(db,task["id"],run.tid,title,{run.tid:title})
                ledger.update(db,task["id"],"working",_local_text('conversation.launch_4'))
            contextdesk.remember(db,run.tid,run.context_config)
            if self.managed:
                operations.record(db,owner,run.tid,run.turn,_source(db,run.tid,source),job,reservation,
                                  read_only=run.read_only_turn,task=task["id"] if task else None,
                                  project=run.account_project)
            if manual:
                manual.finish(run)
            return dict(thread=run.tid,turn=run.turn) if reservation else dict(thread=run.tid)
        except Exception:
            run.close()
            raise
        finally:
            # The hub retains live writers. Do not retain a scheduler transaction
            # or the project directory snapshot beyond this one submission.
            if manual:
                del run.after_start
            if before_start or manual:
                del run.before_start
            if before_input:
                del run.before_input

    @staticmethod
    def _check(db, owner, tid, revision, verified):
        if ledger.meta(db, "coordinator") != owner or not verified or owner not in verified:
            raise ValueError(_local_text('conversation.check'))
        row = ledger.worker(db, tid, verified)
        if type(revision) is not int or row["revision"] != revision:
            raise ValueError(_local_text('conversation.check_2'))
        return row
