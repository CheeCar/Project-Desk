"""Project-scoped capabilities, dispatch policy and explicit task handover."""
from desk_catalog import native as _local_text
from datetime import datetime, timezone
import hashlib
import json
import os
import secrets
import time

import capabilities
import cloud_runs
import compatibility
import device_checks
import device_progress
import gitdesk
import ledger
import portable
import quiesce


def locked():
    return os.getenv("PROJECT_DESK_DISPATCH","") not in ("","on")


def cloud_snapshot(snapshot):
    """Classify a count-only observation. It never authorizes a dispatch."""
    if snapshot is None:
        return None,"missing"
    try:
        # Conflicting counts cannot establish even a consistent snapshot.
        raw=json.loads(snapshot, object_pairs_hook=portable._unique)
        counts={k:raw[k] for k in ("total","linked","runnable")}
        if not all(type(n)==int and 0<=n<=counts["total"]<=100000 for n in counts.values()):
            return None,"invalid"
        when=datetime.fromisoformat(raw["utc"])
        if when.tzinfo or when.isoformat(" ",timespec="seconds")!=raw["utc"]:
            return None,"invalid"
        age=time.time()-when.replace(tzinfo=timezone.utc).timestamp()
    except (KeyError,ValueError,TypeError,OverflowError,RecursionError):
        return None,"invalid"
    if age < -300:
        return None,"invalid"
    cloud=dict(counts,utc=raw["utc"])
    if age>=24*3600:
        return cloud,"stale"
    if not counts["total"]:
        return cloud,"empty"
    if not counts["runnable"]:
        return cloud,"unrunnable"
    if not counts["linked"]:
        return cloud,"unlinked"
    # Runnable and linked are independent counts, not a matched environment.
    if min(counts.values())<counts["total"]:
        return cloud,"partial"
    return cloud,"listed"


def summary(db,editor):
    cloud,state=cloud_snapshot(ledger.meta(db,"cloud-status")) if editor is True else (None,"hidden")
    return dict(runner="local",enabled=ledger.dispatch_allowed(db),locked=locked(),
                cloud=cloud,cloudState=state)


def guard(db,req):
    op=req.get("op")
    if req.get("runner","local")!="local":
        raise ValueError(_local_text('environment.guard'))
    action=req.get("action")
    if (op in ("send","enqueue","launch","new-thread","steer","remind","git-plan","git-apply")
            or op=="coordinate" and action not in ("configure","cancel","decline")
            or op in ("wake","lead-wake","pair-wake","report-wake") and action!="stop"
            or op=="schedule-edit" and action not in ("pause","cancel")
            or op=="batch-create" and req.get("launch")!="save"
            or op=="batch-control" and action!="pause"
            or op=="quota-control" and action!="dismiss"
            or op=="decide-request" and action!="deny"):
        ledger.require_dispatch(db)


def _change(db,owner,enabled):
    if not enabled:
        quiesce.freeze(db,owner)
    ledger.put(db,"dispatch-mode","on" if enabled else "off")
    ledger.put(db,"project-revision",str(int(ledger.meta(db,"project-revision") or 0)+1))


def startup(db,owner):
    if (locked() and os.getenv("CODEX_THREAD_ID")==owner and ledger.meta(db,"dispatch-mode")!="off"
            and ledger.project_state(db)=="active"):
        db.execute("BEGIN IMMEDIATE")
        _change(db,owner,False)


def _mode(db,server,enabled):
    if type(enabled)!=bool or enabled==ledger.dispatch_allowed(db):
        raise ValueError(_local_text('environment.mode_2'))
    if locked():
        raise ValueError(_local_text('environment.mode_3'))
    counts=quiesce.counts(db,server.owner)
    watches=gitdesk.watches(db)
    note=(_local_text('environment.mode') if enabled else
          _local_text('environment.mode_6').format(**counts)+
          str(watches)+_local_text('environment.mode_4')+
          _local_text('environment.mode_5').format(**counts))
    return dict(notice=note,counts=counts,watches=watches,wake=server.wake.serial,
                leadWake=getattr(getattr(server,"lead_wake",None),"serial",0))


def _view(db,server,op,params,target=None):
    result=(_mode(db,server,params.get("enabled")) if op=="environment-mode"
            else portable.preview(db,params,target=target))
    proof=json.dumps([result,ledger.meta(db,"project-revision"),ledger.meta(db,"coordinator"),
                      ledger.project_state(db),ledger.dispatch_allowed(db),ledger.meta(db,"report-wake-epoch")],sort_keys=True)
    return result,hashlib.sha256(proof.encode()).digest()


class Manager:
    # Requests enter through the same serialized admission gate as the scheduler.
    def __init__(self):
        self.tickets={}
        self.cloud=cloud_runs.Manager()

    def process(self,db,server,req,editor):
        server.lifecycle._admin(db,server,editor)
        op=req["op"]
        if "runner" in req:
            raise ValueError(_local_text("environment.guard"))
        if op.startswith("environment-cloud-"):
            return self.cloud.process(db,server,req)
        if op.startswith("environment-progress-"):
            return device_progress.process(db,server,req)
        if op=="environment-conditions":
            import run_conditions
            return run_conditions.inspect(db,server,req,editor)
        if op=="environment-inspect":
            result=capabilities.inspect_runtime(db,server)
            result["verification"]=device_checks.inspection(db,server,result["checks"])
            server.lifecycle._admin(db,server,editor)
            return result
        if op=="environment-compat":
            return compatibility.report(db)
        if op in ("environment-receiver","environment-choices","environment-export","environment-records"):
            roster=device_checks.directory(server)
            db.execute("BEGIN")
            local=device_checks.identity(db,server,roster)
            if op=="environment-records":
                return device_checks.records(db,server,roster,local,req)
            if op=="environment-receiver" and set(req)=={"op"}:
                return dict(target=local,project=portable._project(db))
            if op=="environment-choices" and not set(req)-{"op","after"}:
                return portable.choices(db,local,req.get("after",0))
            if op=="environment-export":
                if set(req)=={"op"}:
                    return portable.export_board(db)
                if set(req)=={"op","selected","target"}:
                    return portable.export_selection(db,local,req["target"],req["selected"])
            raise ValueError(_local_text("environment.process"))
        if op=="environment-cancel" and set(req)=={"op","ticket"} and type(req["ticket"]) is str:
            return dict(cancelled=self.tickets.pop(req["ticket"],None) is not None
                        or self.cloud.tickets.pop(req["ticket"],None) is not None)
        ledger.require_active(db)
        now=time.monotonic()
        self.tickets={k:v for k,v in list(self.tickets.items())[-12:] if v[0]>now}
        if op in ("environment-mode","environment-preview"):
            params={k:v for k,v in req.items() if k!="op"}
            if op=="environment-mode" and set(params)!={"enabled"}:
                raise ValueError(_local_text('environment.process_5'))
            roster=device_checks.directory(server) if op=="environment-preview" else None
            db.execute("BEGIN")
            target=device_checks.identity(db,server,roster) if roster is not None else None
            if target is not None and params.pop("receiver",target)!=target:
                raise ValueError(_local_text("device.changed"))
            result,proof=_view(db,server,op,params,target)
            if op=="environment-mode" or result["selected"]:
                key=secrets.token_urlsafe(24)
                self.tickets[key]=(now+120,op,params,proof)
                result["ticket"]=key
            return result
        if op!="environment-apply" or set(req)!={"op","ticket"} or type(req["ticket"])!=str:
            raise ValueError(_local_text('environment.process'))
        saved=self.tickets.pop(req["ticket"],None)
        if not saved:
            raise ValueError(_local_text('environment.process_2'))
        expiry,op,params,proof=saved
        roster=device_checks.directory(server) if op=="environment-preview" else None
        if op=="environment-mode" and params["enabled"] and server.owner not in (server.directory.read(force=True) or {}):
            raise ValueError(_local_text('environment.process_3'))
        db.execute("BEGIN IMMEDIATE")
        server.lifecycle._admin(db,server,editor)
        ledger.require_active(db)
        target=device_checks.identity(db,server,roster) if roster is not None else None
        if expiry<=time.monotonic() or proof!=_view(db,server,op,params,target)[1]:
            raise ValueError(_local_text('environment.process_4'))
        if op=="environment-preview":
            return portable.restore(db,params,target=target)
        enabled=params["enabled"]
        _change(db,server.owner,enabled)
        db.commit()
        server.wake.stop()
        if getattr(server,"lead_wake",None) is not None:
            server.lead_wake.transition(db,server)
        with server.chats.lock:
            server.chats.offers.clear()
        self.tickets.clear()
        return dict(notice=_local_text('environment.process_6') if enabled else _local_text('environment.process_7'))
