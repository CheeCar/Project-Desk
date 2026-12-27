"""Own exactly the turns started in Overview. Never infer control from a transcript."""
from desk_catalog import native as _local_text
import copy
import json
from pathlib import Path
import secrets
import threading
import time
import uuid

import channel
import decisions
import failures
import ledger
import threads

STEPS = {"commandExecution":_local_text('live.labels_2'), "fileChange":_local_text('live.labels_3'), "mcpToolCall":_local_text('live.labels_4'),
         "dynamicToolCall":_local_text('live.labels_4'), "webSearch":_local_text('live.labels_5'), "collabAgentToolCall":_local_text('live.labels_6'),
         "imageGeneration":_local_text('live.labels_7'), "contextCompaction":_local_text('live.labels_8'), "plan":_local_text('live.labels_9')}
FINAL = ("completed", "interrupted", "failed")
EARLY_EVENTS = 300
EARLY_BYTES = 16 * 1024 * 1024
OVERFLOW = _local_text('live.labels')


def _turn_id(params):
    turn = params.get("turn") or {}
    tid = params.get("turnId") or turn.get("id")
    if turn.get("id", tid) != tid or turn.get("threadId", params.get("threadId")) != params.get("threadId"):
        return None
    return tid


def check_identity(info, tid, account_project=...):
    root = Path(info.get("cwd") or "")
    if (not isinstance(tid, str) or not threads.THREAD_ID.fullmatch(tid)
            or info.get("id") != tid or not root.is_absolute() or root.resolve()!=Path.cwd()
            or info.get("ephemeral") or info.get("archived") or not threads.independent(info)
            or (account_project is not ... and info.get("projectId") != account_project)):
        raise ValueError(_local_text('live.check_identity'))


def input_data(text, context=None, *, attachments=None, exchange=None):
    client = str(uuid.uuid4())
    data = dict(clientUserMessageId=client, input=[dict(type="text",text=text,text_elements=[])])
    if context or attachments or exchange:
        # Codex records untrusted fragments as reference output, apart from the
        # user's message. Keep every part below the per-output truncation cap.
        # The native client deduplicates by key and value across compaction.
        # Use a new key only when the persisted delivery plan calls for a sync.
        parts = data["additionalContext"] = {}
        for name, value in (("project_desk", context), ("project_desk_attachment", attachments),
                            ("project_desk_exchange", exchange)):
            for start in range(0, len(value or ""), 2400):
                parts[f"desk_{client}_{len(parts):06d}"] = dict(
                    kind="untrusted", name=name, value=value[start:start+2400])
    return data


def _reviewer(result):
    """Report the native reviewer only for policies that route eligible prompts."""
    reviewer = result.get("approvalsReviewer")
    if reviewer not in ("user", "auto_review"):
        return None
    policy = result.get("approvalPolicy")
    if policy == "on-request":
        return reviewer
    if isinstance(policy, dict) and set(policy) == {"granular"}:
        flags = policy["granular"]
        if (isinstance(flags, dict) and {"sandbox_approval", "rules", "mcp_elicitations"} <= flags.keys()
                and all(type(v) is bool for v in flags.values()) and any(flags.values())):
            return reviewer
    return None


class DefaultUnavailable(ValueError):
    """Catalog check failed before any thread/start or first message."""


def verify_default(call, choice, *, coordinator=False):
    """Check a saved model against the provider this writer will actually use."""
    import model_defaults
    if not coordinator and choice["provider"] not in model_defaults.worker_providers(call)[1]:
        raise DefaultUnavailable(_local_text('live.verify_default'))
    models = model_defaults._catalog(call, choice["provider"])["models"]
    model = next((m for m in models if m["id"] == choice["model"]), None)
    if model is None or (choice["effort"] and choice["effort"] not in model["efforts"]):
        raise DefaultUnavailable(_local_text('live.verify_default_2'))
    return model


class Run:
    def __init__(self, tid):
        self.tid = tid
        self.turn = None
        self.read_only_turn = False
        self.review_only = False
        self.sandbox_type = None
        self.reviewer = None
        self.requested_reviewer = None
        self.reviewer_source = None
        self.cv = threading.Condition()
        self.control_lock = threading.Lock()
        self.requests, self.files, self.items = {}, {}, {}
        self.early = []
        self.early_bytes = 0
        self.early_overflow = self.early_incomplete = False
        self.awaiting_start = self.eof = False
        self.active = True
        self.nonce = secrets.token_urlsafe(18)
        self.seq = 0
        self.state = "starting"
        self.messages = []
        self.plan = []
        self.steps = {}
        self.note = ""
        self.quota = False
        self.failure = None
        self.approval_serial = 0
        self.deltas = 0
        self.updated = time.time()
        self.pipe = None
        self.defaults = None
        self.account_project = ...

    def notify(self):
        self.seq += 1
        self.updated = time.time()
        self.cv.notify_all()

    def finish(self, state):
        self.state = state
        self.active = False
        self.early.clear()  # A missing start receipt may leave inline images in early events.
        self.early_bytes = 0
        self.requests.clear()
        self.files.clear()
        self.steps.clear()
        self.items.clear()
        self.messages.clear()  # the durable thread is now authoritative
        self.plan.clear()
        self.notify()

    def disconnected(self):
        with self.cv:
            self.eof = True
            # The start reply and a terminal event can both be in memory
            # before the waiting caller gets CPU time to bind the turn ID.
            if self.active and not self.awaiting_start:
                self.finish("lost")

    def close(self):
        if self.pipe:
            self.pipe.close()
        self.disconnected()

    def summary(self):
        with self.cv:
            return dict(turn=self.turn, status=self.state, active=self.active, pending=len(self.requests),
                        quota=self.quota,failure=self.failure,approvalSerial=self.approval_serial,
                        earlyOverflow=self.early_overflow,
                        updated=int(self.updated), step=next(iter(self.steps.values()), ""))

    def view(self, turn=None, after=None):
        with self.cv:
            if self.active and self.turn==turn and after==self.seq:
                self.cv.wait_for(lambda:self.seq!=after,timeout=7)
            return dict(self.summary(),seq=self.seq, controls=self.nonce if self.active else None,
                        reviewer=self.reviewer, reviewOnly=self.review_only,
                        reviewerSource=self.reviewer_source,requestedReviewer=self.requested_reviewer,
                        sandboxType="readOnly" if self.review_only or self.read_only_turn else self.sandbox_type,
                        messages=copy.deepcopy(self.messages), plan=self.plan,
                        note=OVERFLOW if self.early_overflow else self.note,
                        cards=[r.card for r in self.requests.values()], deltas=self.deltas)

    def _message(self, role, text, item=None, append=False, phase=None):
        if item and item in self.items:
            m = self.items[item]
            m["text"] = ((m["text"] if append else "")+text)[:32000]
            if phase:
                m["phase"] = phase
        else:
            m = dict(role=role,text=text[:32000],phase=phase,turn=self.turn,at=int(time.time()*1000))
            if item:
                self.items[item]=m
            self.messages.append(m)
            if len(self.messages)>100:
                old=self.messages.pop(0)
                self.items={k:v for k,v in self.items.items() if v is not old}

    def _unsupported(self, message):
        self.approval_serial+=1
        if self.pipe:
            self.pipe.write(dict(id=message["id"],error=dict(code=-32601,message="Unsupported request in Overview")))
        self.note = _local_text('live.unsupported')
        self.notify()

    def _save_early(self, message):
        # Keep arrival order. A resolution or file-change detail can change
        # whether it is safe to display or approve an outstanding request.
        method = message["method"]
        item = message["params"].get("item") or {}
        priority = 2 if method == "turn/completed" and "id" not in message else int(
            "id" in message or method == "serverRequest/resolved" or
            (method in ("item/started", "item/completed") and item.get("type") == "fileChange"))
        if priority == 2:
            # Inline attachments and item history are irrelevant to settlement.
            turn = message["params"]["turn"]
            message = dict(method=method, params=dict(threadId=self.tid, turnId=_turn_id(message["params"]),
                           turn=dict(status=turn["status"], error=turn.get("error"))))
        size = len(json.dumps(message, ensure_ascii=False).encode())
        while len(self.early) >= EARLY_EVENTS or self.early_bytes + size > EARLY_BYTES:
            self.early_overflow = True
            if not priority:
                return
            victim = min(range(len(self.early)), key=lambda i: self.early[i][0], default=None)
            if victim is None or self.early[victim][0] >= priority:
                self.early_incomplete |= bool(priority)
                return
            dropped, amount, _ = self.early.pop(victim)
            self.early_incomplete |= bool(dropped)
            self.early_bytes -= amount
        self.early.append((priority, size, message))
        self.early_bytes += size

    def event(self, message):
        method = message["method"]
        p = message.get("params") or {}
        with self.cv:
            if method == "thread/settings/updated" and "id" not in message:
                if (self.active and self.tid and p.get("threadId") == self.tid
                        and (p.get("turnId") is None or p["turnId"] == self.turn)
                        and (self.awaiting_start or self.turn) and not self.read_only_turn and not self.review_only):
                    settings = p.get("threadSettings")
                    sandbox = settings.get("sandboxPolicy") if isinstance(settings, dict) else None
                    kind = sandbox.get("type") if isinstance(sandbox, dict) else None
                    self.sandbox_type = kind if kind in ("workspaceWrite", "readOnly") else None
                    self.reviewer = _reviewer(settings) if self.sandbox_type == "workspaceWrite" else None
                    self.reviewer_source = "turn" if self.turn and p.get("turnId")==self.turn else "settings"
                    self.notify()
                return
            tid = _turn_id(p)
            if (self.active and not self.turn and self.tid and p.get("threadId")==self.tid
                    and self.state=="starting" and (tid or method=="serverRequest/resolved")):
                self._save_early(message)
                return
            if (method=="serverRequest/resolved" and p.get("threadId")==self.tid
                    and p.get("turnId",self.turn)==self.turn):
                self.requests.pop(p.get("requestId"),None)
                self.notify()
                return
            if not self.active or not self.tid or p.get("threadId")!=self.tid:
                if "id" in message:
                    self._unsupported(message)
                return
            if tid!=self.turn or not self.turn:
                if "id" in message:
                    self._unsupported(message)
                return
            if "id" not in message and method in ("thread/tokenUsage/updated","thread/compacted","item/completed"):
                import contextdesk
                contextdesk.observe(self,message)
            if "id" in message:
                try:
                    request=decisions.Decision(message,self.files.get(p.get("itemId")))
                    if self.read_only_turn or self.review_only:
                        # Even a valid Coordinator ticket cannot elevate a
                        # read-only turn if an approval arrives.
                        request.card["allow"]=False
                    if request.request in self.requests:
                        return
                    self.requests[request.request]=request
                    self.approval_serial+=1
                except (ValueError,KeyError,TypeError):
                    self._unsupported(message)
                    return
            elif method=="turn/completed":
                final=p["turn"]["status"]
                error=p["turn"].get("error") or {}
                # Only a terminal, structured plan limit. Never trust prose, HTTP
                # throttling, billing failures, transient errors or permission prompts.
                self.quota=bool(final=="failed" and isinstance(error,dict) and
                    error.get("codexErrorInfo")=="usageLimitExceeded" and
                    not self.approval_serial and not self.early_overflow and not self.eof
                    and self.state=="running")
                if final=="failed" and not self.quota:
                    self.failure=failures.classify(error)
                self.finish(final if final in FINAL else "lost")
                self.pipe.close()
                return
            elif method=="item/agentMessage/delta":
                self._message("assistant",p["delta"],p["itemId"],append=True)
                self.deltas+=1
            elif method in ("item/started","item/completed"):
                start=method=="item/started"
                item=p["item"]
                kind, item_id=item.get("type"),item.get("id")
                if kind=="agentMessage":
                    self._message("assistant",item.get("text") or "",item_id,phase=item.get("phase"))
                elif kind in STEPS:
                    if start:
                        self.steps[item_id]=STEPS[kind]
                        if kind=="fileChange":
                            self.files[item_id]=item.get("changes")
                    else:
                        self.steps.pop(item_id,None)
                        self.files.pop(item_id,None)
                else:
                    return
            elif method=="turn/plan/updated":
                self.plan=[dict(step=s["step"][:500],status=s["status"]) for s in p["plan"][:30]]
            elif method=="error":
                self.note=_local_text('live.event') if p.get("willRetry") else _local_text('live.event_2')
            else:
                return
            self.notify()

    def use_defaults(self, choice, *, coordinator=False):
        """Bind a project choice to a fresh writer only. Never alter a resumed chat."""
        if choice is None:
            return
        if self.tid is not None or self.pipe is not None or self.defaults is not None:
            raise ValueError(_local_text('live.use_defaults'))
        if coordinator and choice["provider"] != getattr(self, "start_provider", None):
            raise ValueError(_local_text('live.use_defaults_2'))
        self.start_model = choice["model"]
        self.start_provider = choice["provider"]
        self.defaults = (coordinator, choice.copy())

    def _configure_model(self, params):
        coordinator, choice = self.defaults
        model = verify_default(self.pipe.call, choice, coordinator=coordinator)
        params["allowProviderModelFallback"] = False
        # Omitting the override can inherit a different model's global effort.
        # Keep compaction settings intact, including the separately stored copy.
        self.start_effort = choice["effort"] or model["defaultEffort"]
        self.available_efforts = model["efforts"]
        if self.start_effort:
            params["config"] = dict(params.get("config", {}), model_reasoning_effort=self.start_effort)

    def _check_effort(self, info, result=None):
        effort = info.get("reasoningEffort")
        if result is not None:
            effort = result.get("reasoningEffort", effort)
        if (info.get("reasoningEffort", effort) != effort or
                (self.start_effort and effort != self.start_effort) or
                (effort is not None and effort not in self.available_efforts)):
            raise ValueError(_local_text('live.check_effort'))

    def connect(self, new_label=None):
        if self.defaults and new_label is None:
            raise ValueError(_local_text('live.connect'))
        self.pipe=channel.Pipe(self.event,self.disconnected)
        call=self.pipe.call
        if self.account_project is not ...:
            # The writer is a new native process. Its account can differ from
            # the one used for the directory lookup, even at the same path.
            directory = threads._list(call, Path.cwd(), owner=getattr(self, "owner", None))
            if (directory.account_project != self.account_project
                    or (new_label is None and self.tid not in directory)):
                raise ValueError(_local_text('live.connect_7'))
            if new_label is not None:
                self.existing_ids = set(getattr(self, "existing_ids", ()))
                self.existing_ids.update(tid.lower() for tid in directory)
        if new_label is not None:
            params=dict(cwd=str(Path.cwd()),historyMode="paginated",ephemeral=False)
            if self.account_project is not ... and self.account_project is not None:
                params["projectId"] = self.account_project
            model=getattr(self,"start_model",None)
            provider=getattr(self,"start_provider",None)
            if model is not None or provider is not None:
                if not all(isinstance(v,str) and v.strip() for v in (model,provider)):
                    raise ValueError(_local_text('live.connect_9'))
                params.update(model=model,modelProvider=provider)
            if self.review_only or self.read_only_turn:
                params.update(sandbox="read-only",approvalPolicy="never")
            if getattr(self,"context_config",None):
                params["config"]=self.context_config
            if self.defaults:
                self._configure_model(params)
            if getattr(self,"before_start",None):
                self.before_start()
            result=call("thread/start",params)
            self.tid=result["thread"]["id"]
            if (not isinstance(self.tid,str) or not threads.THREAD_ID.fullmatch(self.tid)
                    or self.tid.lower() in getattr(self,"existing_ids",())):
                raise ValueError(_local_text('live.connect_8'))
        else:
            params=dict(threadId=self.tid,excludeTurns=True)
            if getattr(self,"context_config",None):
                params["config"]=self.context_config
            result=call("thread/resume",params)
        if result.get("threadId", self.tid) != self.tid:
            raise ValueError(_local_text('live.check_identity'))
        info=result["thread"]
        self.context_model=result.get("model") or info.get("model")
        self.model_provider=result.get("modelProvider") or info.get("modelProvider")
        self.thread_provider=info.get("modelProvider", self.model_provider)
        self.history_mode=info.get("historyMode")
        check_identity(info,self.tid,self.account_project)
        self.context_source=dict(id=self.tid,path=info.get("path"),forkedFromId=info.get("forkedFromId"))
        if new_label is not None and info.get("forkedFromId"):
            raise ValueError(_local_text('live.connect_2'))
        if new_label is not None and model is not None and (
                self.context_model!=model or self.model_provider!=provider or
                info.get("model",model)!=model or self.thread_provider!=provider):
            raise ValueError(_local_text('live.connect_3'))
        if self.defaults:
            self._check_effort(info, result)
        if new_label is not None and self.read_only_turn and (
                result.get("approvalPolicy")!="never" or result["sandbox"].get("type")!="readOnly"
                or result["sandbox"].get("networkAccess") is not False):
            raise ValueError(_local_text('live.connect_4'))
        if self.review_only and (
                info.get("attachedToThreadId") or result["sandbox"]["type"]!="readOnly"
                or result["sandbox"].get("networkAccess")
                or result.get("approvalPolicy","never")!="never"):
            raise ValueError(_local_text('live.connect_5'))
        cwd = Path(result["cwd"])
        if (not cwd.is_absolute() or cwd.resolve()!=Path.cwd() or info["status"]["type"]!="idle"
                or info.get("canAcceptDirectInput") is False or
                result["sandbox"]["type"] not in ("workspaceWrite","readOnly")):
            raise ValueError(_local_text('live.connect_6'))
        # Keep just the native mode for this run. Never expose its paths or
        # infer access from the task assignment, model or approval reviewer.
        self.sandbox_type = result["sandbox"]["type"]
        if new_label is None and not self.read_only_turn and self.sandbox_type == "workspaceWrite":
            self.reviewer = _reviewer(result)
            self.reviewer_source = "resume"
        if new_label is not None:
            if getattr(self,"after_start",None):
                self.after_start()
            call("thread/name/set",dict(threadId=self.tid,name=new_label))

    def select_reviewer(self, reviewer):
        # On resume an override can persist even when the draft later fails validation.
        # Hold the choice locally until the verified turn/start, leaving sandbox and policy intact.
        if (reviewer not in ("user", "auto_review") or self.reviewer is None
                or self.history_mode != "paginated" or self.read_only_turn or self.review_only):
            raise ValueError(_local_text('live.select_reviewer'))
        self.requested_reviewer = reviewer

    def verify_options(self,options):
        if self.history_mode!="paginated":
            raise ValueError(_local_text('live.verify_options'))
        if options.provider and options.provider != self.thread_provider:
            raise ValueError(_local_text('live.verify_options_2'))
        options.verify(self.pipe.call,self.context_model,self.model_provider)
        # Discovery can be slow. Confirm this writer is still idle before
        # changing any sticky turn settings, then recheck the stamp and queue.
        info=self.pipe.call("thread/read",dict(threadId=self.tid,includeTurns=False))["thread"]
        check_identity(info,self.tid,self.account_project)
        if (info.get("historyMode")!="paginated" or info["status"]["type"]!="idle"
                or info.get("canAcceptDirectInput") is False or not self.active
                or (options.provider and options.provider != info.get("modelProvider"))
                or (info.get("modelProvider") and info["modelProvider"]!=self.model_provider)
                or (not options.model and info.get("model") and info["model"]!=self.context_model)):
            raise ValueError(_local_text('live.verify_options_3'))

    def begin(self,text,options=None,*,context=None):
        exchange=getattr(self,"exchange",None)
        params=dict(threadId=self.tid,**input_data(text,context,attachments=getattr(options,"appendix",None),
                    exchange=json.dumps(exchange,ensure_ascii=False) if exchange else None))
        if self.defaults:
            # Handoffs can take several native calls between creation and first input.
            info=self.pipe.call("thread/read",dict(threadId=self.tid,includeTurns=False))["thread"]
            check_identity(info,self.tid,self.account_project)
            if (not self.active or self.turn or options or info["status"]["type"]!="idle"
                    or info.get("canAcceptDirectInput") is False or info.get("attachedToThreadId")
                    or info.get("model")!=self.start_model or info.get("modelProvider")!=self.start_provider):
                raise ValueError(_local_text('live.begin'))
            self._check_effort(info)
            params["model"]=self.start_model
            if self.start_effort:
                params["effort"]=self.start_effort
        if options:
            if options.model:
                params["model"]=options.model
                self.context_model=options.model
            if options.effort:
                params["effort"]=options.effort
            params["input"].extend(options.images)
        # Enforce the planned read-only scope. Native policy overrides may
        # persist into later turns. Never silently restore broader access.
        if self.read_only_turn or self.review_only:
            params.update(sandboxPolicy=dict(type="readOnly",networkAccess=False),approvalPolicy="never")
        elif self.requested_reviewer is not None:
            params["approvalsReviewer"] = self.requested_reviewer
            # A turn receipt alone does not prove the host applied this reviewer.
            self.reviewer = None
            self.reviewer_source = None
        if getattr(self,"before_input",None):
            self.before_input()
        with self.cv:
            self.awaiting_start = True
        try:
            reply=self.pipe.call("turn/start",params)
        except Exception:
            with self.cv:
                self.awaiting_start = False
            self.close()
            raise
        receipt = reply.get("turn") if isinstance(reply,dict) else None
        turn = receipt.get("id") if isinstance(receipt,dict) else None
        with self.cv:
            self.awaiting_start = False
            if (not isinstance(turn,str) or not turn.strip() or turn == getattr(self, "previous_turn", None)
                    or any(row.get("threadId", self.tid) != self.tid or row.get("turnId", turn) != turn
                           or row.get("clientUserMessageId", params["clientUserMessageId"]) != params["clientUserMessageId"]
                           for row in (reply, receipt))):
                self.close()
                raise ValueError(_local_text('live.begin_2'))
            if not self.active:
                raise ValueError(_local_text('live.begin_3'))
            self.turn=turn
            self.state="running"
            self._message("user",text)
            if options and options.images:
                self.messages[-1]["imageCount"]=len(options.images)
            early,self.early=self.early,[]
            self.early_bytes = 0
            if self.early_overflow or self.eof:
                # A confirmed terminal event outranks stale requests. Do not
                # write to the pipe while replaying an already finished turn.
                for priority, _, event in early:
                    if priority == 2 and _turn_id(event["params"]) == turn:
                        self.event(event)
                        break
            if self.active and (self.early_incomplete or self.eof):
                self.close()
            for priority, _, event in early:
                if not self.active:
                    break
                self.event(event)
            self.notify()
        return self.view()

    def control(self, req, *, context=None):
        with self.control_lock:
            with self.cv:
                if (not self.active or self.state!="running" or self.turn!=req.get("turn")
                        or self.nonce!=req.get("controls") or self.tid!=req.get("thread")):
                    raise ValueError(_local_text('live.control'))
                op=req["op"]
                if op=="decide-request":
                    if (self.read_only_turn or self.review_only) and req.get("action")=="allow":
                        raise ValueError(_local_text('live.control_4'))
                    decision=next((r for r in self.requests.values() if r.token==req.get("request")),None)
                    if not decision:
                        raise ValueError(_local_text('live.control_5'))
                    response=decision.response(req.get("action"),req.get("answers"))
                    self.requests.pop(decision.request)
                elif op=="interrupt":
                    self.state="stopping"
                elif op=="steer":
                    if self.requests:
                        raise ValueError(_local_text('live.control_7'))
                    text=req.get("text")
                    if not isinstance(text,str) or not text.strip() or len(text)>4000:
                        raise ValueError(_local_text('live.control_8'))
                else:
                    raise ValueError(_local_text('live.control_6'))
                self.nonce=secrets.token_urlsafe(18)
                self.notify()
            if op=="decide-request":
                # Consume the proof once but allow a terminal event or close
                # to interrupt a blocked write without waiting for the view.
                self.pipe.write(dict(id=decision.request,result=response))
                with self.cv:
                    if self.active:
                        self.note=_local_text('live.control_2')
                        self.notify()
            if op=="interrupt":
                try:
                    self.pipe.call("turn/interrupt",dict(threadId=self.tid,turnId=self.turn))
                except ValueError:
                    with self.cv:
                        if self.active:
                            # On transport failure the reader still owns any
                            # terminal event already in stdout. EOF settles lost.
                            if not getattr(self.pipe, "closed", False):
                                self.state="running"
                                self.notify()
                            raise
            if op=="steer":
                reply=self.pipe.call("turn/steer",dict(threadId=self.tid,expectedTurnId=self.turn,
                                                     **input_data(text,context)))
                if reply.get("turnId")!=self.turn or reply.get("threadId",self.tid)!=self.tid:
                    raise ValueError(_local_text('live.control_3'))
                with self.cv:
                    if self.active:
                        self._message("user",text,phase="steer")
                        self.notify()
            return self.view()


class Hub:
    def __init__(self):
        self.lock=threading.Lock()
        self.by_id={}

    def register(self,run):
        with self.lock:
            old=self.by_id.get(run.tid)
            if old and old.active:
                raise ValueError(_local_text('live.register'))
            self.by_id[run.tid]=run

    def lookup(self,tid):
        with self.lock:
            return self.by_id.get(tid)

    def active(self,tid):
        run=self.lookup(tid)
        return run if run and run.active else None

    def close(self):
        with self.lock:
            runs=list(self.by_id.values())
        for run in runs:
            run.close()
