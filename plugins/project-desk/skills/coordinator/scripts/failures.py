"""Verify one incident against its original worker. Never submit or replay work."""
from desk_catalog import native as _local_text
from datetime import datetime, timezone
from pathlib import Path
import secrets
import time

import ledger
import threads

# Only retain categories derived from a terminal Codex event. Provider text,
# command output, request URLs and error payloads never enter the board.
_CODES = {
    "contextWindowExceeded":"context", "sessionBudgetExceeded":"limit",
    "usageLimitExceeded":"limit", "apiKeySpendLimitExceeded":"billing",
    "projectSpendLimitExceeded":"billing","organizationSpendLimitExceeded":"billing",
    "billingHardLimitReached":"billing","rateLimitExceeded":"busy",
    "serverOverloaded":"busy","flexUnavailable":"busy","policyCapacityUnavailable":"busy",
    "internalServerError":"server", "unauthorized":"auth",
    "badRequest":"badRequest", "modelNotFound":"badRequest",
}
_NETWORK = {"responseStreamConnectionFailed", "httpConnectionFailed", "responseStreamDisconnected",
            "responseTooManyFailedAttempts"}
KNOWN = frozenset(_CODES.values()) | {"network","failed"}
STALE = _local_text('failures.labels')


def classify(error):
    info = error.get("codexErrorInfo") if isinstance(error,dict) else None
    if isinstance(info,str):
        return _CODES.get(info,"failed")
    if isinstance(info,dict) and len(info)==1 and set(info) <= _NETWORK:
        detail=next(iter(info.values()))
        http=detail.get("httpStatusCode") if isinstance(detail,dict) else None
        if http in (401,403):
            return "auth"
        if http==429:
            return "busy"
        if type(http) is int and 500<=http<600:
            return "server"
        return "network"
    return "failed"


def reason(code):
    return "failure/"+code if isinstance(code,str) and code in KNOWN else ""


def _code(row):
    if row["state"]=="lost" or row["retry"]=="uncertain":
        return "unknown"
    value=(row["reason"] or "").partition("/")
    return value[2] if value[0]=="failure" and value[2] in KNOWN else "failed"


# Filter on terminal state only AFTER finding the latest activity. A later
# successful, canceled, queued or already reviewed run hides the old issue.
_QUERY = """SELECT a.* FROM desk_activity a JOIN (
    SELECT worker,max(id) AS latest FROM desk_activity WHERE owner=? GROUP BY worker
    ) x ON a.id=x.latest WHERE a.state IN ('failed','lost') AND a.retry IN ('','uncertain')"""


def items(db,data):
    import operations
    if not operations.present(db):
        return []
    workers={operations.identity(w["id"]):w for w in data["workers"]
             if not w.get("resolved") and not w.get("transferring") and not (w.get("live") or {}).get("active")}
    tasks={}
    for t in data["tasks"]:
        if not t["archived"] and t["state"]!="done" and t["thread"]:
            tasks.setdefault(t["thread"],[]).append(t["id"])
    entries=[]
    for row in db.execute(_QUERY+" ORDER BY a.id DESC",(operations.identity(data["coordinator"]),)):
        w=workers.get(row["worker"])
        if not w or (w["id"] not in tasks and row["source"] != "thread"):
            continue
        linked=[] if row["source"] == "thread" else tasks[w["id"]]
        entries.append(dict(key="failure/"+str(row["id"]),kind="failure",group="recovery",
            title=w["label"],thread=w["id"],task=linked[0] if len(linked)==1 else None,
            job=row["job"],utc=row["utc"],count=1,message=None,activity=row["id"],
            code=_code(row),source=row["source"] if row["source"] in ("chat","wake","batch","schedule","recovery") else "chat"))
    return entries


def _scope(db,server,tid,activity,editor):
    import operations
    server.lifecycle._admin(db,server,editor)
    ledger.require_active(db)
    ledger.check_handover(db,tid)
    w=ledger.worker(db,tid,{tid})
    if w["resolved"] or not operations.present(db):
        raise ValueError(STALE)
    row=db.execute(_QUERY+" AND a.id=? AND a.worker=?",
                   (operations.identity(server.owner),activity,operations.identity(tid))).fetchone()
    ids,current=operations.scope(db,tid)
    if not row or (not ids and row["source"] != "thread") or server.chats.hub.active(tid):
        raise ValueError(STALE)
    return (row["turn"],row["state"],_code(row),row["scope"],current,row["retry"])


def _progress(turn, tid):
    """Count only visible, terminal commands. Missing summaries are not zero work."""
    records = {}
    items = turn.get("items")
    if not isinstance(items, list):
        return None
    for item in items:
        if not isinstance(item, dict) or item.get("type") != "commandExecution":
            continue
        if item.get("threadId", tid) != tid or item.get("turnId", turn["id"]) != turn["id"]:
            raise ValueError(STALE)
        key, code, status = item.get("id"), item.get("exitCode"), item.get("status")
        if not isinstance(key, str) or not key or type(code) is not int or status not in ("completed","failed"):
            continue
        if key in records and records[key] != (code,status):
            return None
        records[key] = (code,status)
    if records:
        done = sum(value == (0, "completed") for value in records.values())
        return dict(completed=done, other=len(records)-done)


def _native(owner,tid):
    import live
    with threads.connection(experimental=True) as rpc:
        # Restrict the check to the same active account, project and exact IDs.
        params=dict(cwd=str(Path.cwd()),includedThreadIds=[owner,tid],currentAccountOnly=True,
                    sourceKinds=["appServer","cli","vscode"],limit=2,modelProviders=[],
                    archived=False,useStateDbOnly=True)
        page=rpc("thread/list",params,120)
        members={t["id"]:t for t in page["data"]}
        if page.get("nextCursor") or set(members)!={owner,tid}:
            raise ValueError(STALE)
        for key,member in members.items():
            live.check_identity(member,key)
            if member.get("attachedToThreadId") or member.get("projectId")!=members[owner].get("projectId"):
                raise ValueError(STALE)
        read=rpc("thread/read",dict(threadId=tid,includeTurns=False),121)
        if read.get("threadId",tid)!=tid:
            raise ValueError(STALE)
        info=read["thread"]
        live.check_identity(info,tid)
        if info.get("attachedToThreadId") or info.get("projectId")!=members[tid].get("projectId"):
            raise ValueError(STALE)
        runtime=info["status"]["type"]
        if runtime=="active":
            return ("active",None,None,None)
        if runtime not in ("idle","notLoaded"):
            raise ValueError(STALE)
        queue=rpc("thread/queue/list",dict(threadId=tid,limit=1),122)
        if queue.get("threadId",tid)!=tid:
            raise ValueError(STALE)
        if queue["data"]!=[] or queue.get("nextCursor"):
            return ("queued",None,None,None)
        page=rpc("thread/turns/list",dict(threadId=tid,sortDirection="desc",itemsView="summary",limit=1),123)
        turns=page["data"]
        if page.get("threadId",tid)!=tid or len(turns)!=1 or turns[0].get("threadId",tid)!=tid:
            raise ValueError(STALE)
        latest=turns[0]
        status=latest.get("status")
        if status=="inProgress":
            return ("active",None,None,None)
        if (status not in live.FINAL or not latest.get("completedAt") or
                not isinstance(latest.get("id"),str) or not latest["id"]):
            raise ValueError(STALE)
        return (status,latest["id"],latest["completedAt"],_progress(latest,tid))


class Checks:
    """One-use, short-lived proof of the exact result shown to the Coordinator."""
    def __init__(self):
        self.pending={}

    def process(self,db,server,req,editor):
        # Both calls run under lifecycle admission. Check again after the
        # native round trip without holding a write lock over that trip.
        apply=req["op"]=="failure-review"
        tid=req.get("thread")
        number=req.get("activity")
        fields={"op","thread","activity"} | ({"ticket"} if apply else set())
        if (set(req)!=fields or type(number) is not int or number<1 or
                not isinstance(tid,str) or not threads.THREAD_ID.fullmatch(tid)):
            raise ValueError(STALE)
        db.execute("BEGIN")
        scope=_scope(db,server,tid,number,editor)
        db.commit()
        key=(server.owner,tid,number,scope)
        if apply:
            token=req["ticket"]
            saved=self.pending.pop(token,None) if isinstance(token,str) else None
            if not saved or saved[0]<=time.monotonic() or saved[1]!=key:
                raise ValueError(STALE)
        try:
            status,turn,at,progress=_native(server.owner,tid)
        except (OSError,ValueError,KeyError,IndexError,TypeError,EOFError,RuntimeError,AttributeError):
            raise ValueError(_local_text('failures.process')) from None
        db.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
        if scope!=_scope(db,server,tid,number,editor):
            raise ValueError(STALE)
        stamp=(status,turn,at,progress)
        if apply:
            if not turn or stamp!=saved[2] or saved[0]<=time.monotonic():
                raise ValueError(STALE)
            # Acknowledgement changes only the recovery status of this record.
            # Keep the original result, task, notification and retry settings.
            if db.execute("UPDATE desk_activity SET retry='reviewed' WHERE id=? AND retry IN ('','uncertain')",
                          (number,)).rowcount!=1:
                raise ValueError(STALE)
            return {"ok":True}
        result=dict(status=status,sameTurn=bool(turn and turn==scope[0]),changed=scope[3]!=scope[4],
                    utc=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"))
        if result["sameTurn"] and progress:
            result["commands"]=progress
        if turn:
            now=time.monotonic()
            self.pending={k:v for k,v in list(self.pending.items())[-31:] if v[0]>now}
            token=secrets.token_urlsafe(22)
            self.pending[token]=(now+120,key,stamp)
            result["ticket"]=token
        return result
