"""A bounded, on-demand view of one verified conversation's metering receipts."""
from desk_catalog import native as _local_text
from collections import OrderedDict
from contextlib import ExitStack
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
from threading import Lock
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import ledger
import meter
import threads
import usage_attribution

PAGE = 40
STALE = _local_text('thread_usage.labels')
UPDATING = _local_text('thread_usage.labels_2')


class _Moving(Exception):
    """A changing rollout is not an unavailable measurement."""


class _Snapshot:
    """Stop at the original EOF even if a live thread keeps appending."""
    def __init__(self, stream, size):
        self.stream=stream
        self.remaining=size

    def readline(self, size):
        line=self.stream.readline(min(self.remaining,size))
        self.remaining-=len(line)
        return line


def _zone(name):
    if not isinstance(name,str) or len(name)>96 or not re.fullmatch(r"[A-Za-z0-9_+-]+(?:/[A-Za-z0-9_+-]+)*",name):
        raise ValueError(STALE)
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        return timezone.utc


def _evidence(db, server, tid, send):
    # Use the current account's native project, not just a matching directory.
    verified=threads._list(send,Path.cwd(),owner=server.owner)
    if server.owner not in verified or tid not in verified or ledger.was_deleted(db,tid):
        raise ValueError(STALE)
    revision=None if tid==server.owner else ledger.worker(db,tid,verified)["revision"]
    info=send("thread/read",dict(threadId=tid,includeTurns=False),102)["thread"]
    if (not meter._identity(info,tid) or not threads.independent(info)
            or info.get("projectId")!=verified.account_project):
        raise ValueError(STALE)
    server.lifecycle._admin(db,server,True)
    return (server.owner,revision,verified.account_project,None if info.get("forkedFromId") else info.get("path"))


def _add(rows, key, utc, values, estimate):
    row=rows.setdefault(key,dict(id=key,**dict.fromkeys(meter.FIELDS,0)))
    if utc:
        row.setdefault("utc",utc)
        row["lastUtc"]=utc
    if estimate:
        row["estimated"]=True
    for field,n in values.items():
        row[field]=None if n is None or row[field] is None else meter._count(row[field]+n)


def _scan(stream,tid,zone):
    days,turns,audit={},{},{}
    def record(turn,utc,delta,initial,estimate):
        # The first floor may include unknown earlier turns. Never place it on
        # the first visible day. A timestamp belongs to a sample, not a turn.
        if "total" in initial and delta["total"] is not None:
            return
        amounts={k:None if k in initial else n for k,n in delta.items()}
        total=usage_attribution._tokens(amounts,("total",) if "total" not in initial else ())
        if not total:
            return
        if amounts["total"] is None:
            amounts["total"]=total
            estimate=True
        if turn:
            _add(turns,turn,utc,amounts,estimate)
        if utc:
            date=datetime.fromisoformat(utc).replace(tzinfo=timezone.utc).astimezone(zone).date()
            _add(days,date.isoformat(),utc,amounts,estimate)

    counts,_=meter._local(None,tid,stream=stream,audit=audit,observe=record)
    return counts,audit,sorted(days.values(),key=lambda d:d["id"],reverse=True),list(reversed(turns.values()))


def _stamp(stream):
    st=os.fstat(stream.fileno())
    return st.st_dev,st.st_ino,st.st_mtime_ns,st.st_ctime_ns,st.st_size


class History:
    def __init__(self):
        self.cache=OrderedDict()
        self.lock=Lock()

    def _read(self,scope,tid,zone):
        with ExitStack() as stack:
            stream=meter._rollout(stack,scope[-1],tid)
            stamp=_stamp(stream)
            key=(Path.cwd(),scope,tid,str(zone),stamp)
            with self.lock:
                saved=self.cache.get(key)
                if saved:
                    self.cache.move_to_end(key)
                    return saved,stamp
            result=_scan(_Snapshot(stream,stamp[-1]),tid,zone)
            if stamp!=_stamp(stream):
                raise _Moving
            # Cache numeric summaries only. Every reuse reopens the validated
            # file and rechecks membership, account, project and file generation.
            with self.lock:
                self.cache[key]=result
                while len(self.cache)>4:
                    self.cache.popitem(last=False)
            return result,stamp

    def read(self,db,server,req):
        fields={"op","thread","zone"}
        page=set(req)==fields|{"axis","offset","revision"}
        axis,offset=req.get("axis"),req.get("offset",0)
        tid=req.get("thread")
        if (not page and set(req)!=fields or page and (axis not in ("days","turns") or type(offset) is not int
                or not 0<=offset<2**31 or offset%PAGE) or not isinstance(tid,str) or not threads.THREAD_ID.fullmatch(tid)):
            raise ValueError(STALE)
        zone=_zone(req["zone"])
        row=dict(source=None,**dict.fromkeys(meter.FIELDS))
        with threads.connection(experimental=True) as send:
            scope=_evidence(db,server,tid,send)
            try:
                account=meter._usage(send,tid,103)
                if account:
                    row.update(account,source="account")
            except meter.UNAVAILABLE:
                pass
        days,turns,stamp=[],[],None
        if scope[-1]:
            for attempt in range(2):
                try:
                    (counts,audit,by_day,by_turn),stamp=self._read(scope,tid,zone)
                    if meter.merge_session(row,counts,audit):
                        days,turns=by_day,by_turn
                    break
                except _Moving:
                    if attempt or page:
                        raise ValueError(UPDATING) from None
                except meter.UNAVAILABLE:
                    if attempt:
                        raise ValueError(UPDATING) from None
                    break
        with threads.connection(experimental=True) as send:
            if _evidence(db,server,tid,send)!=scope:
                raise ValueError(STALE)
        total=usage_attribution._tokens(row,row.get("gaps",()))
        if total is not None and (row["total"] is None or row["source"]=="account"):
            row["estimated"]=True
        row["total"]=total
        rev=hashlib.sha256(json.dumps([tid,scope,stamp,str(zone),row],sort_keys=True).encode()).hexdigest()
        if page and req["revision"]!=rev:
            raise ValueError(STALE)
        result=dict(thread=tid,coordinator=server.owner,zone=str(zone),revision=rev,totals=row,pageSize=PAGE,
                    utc=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"))
        for key,rows in (("days",days),("turns",turns)):
            if axis and key!=axis:
                continue
            known=sum(r["total"] for r in rows)
            if total is not None and known>total:
                raise ValueError(STALE)
            result[key]=dict(items=rows[offset:offset+PAGE],offset=offset,count=len(rows),
                             missing=total-known if total is not None else None)
        return result
