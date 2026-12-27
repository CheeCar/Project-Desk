"""Read-only results from current project evidence. Task and review IDs are distinct."""
from desk_catalog import native as _local_text
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import re

import ledger
import library
import library_fs
import relay


LIMIT = 30
_STALE = _local_text('recent_results.labels')


def _stamp(*values):
    return hashlib.sha256(json.dumps(values,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def _date(value):
    if isinstance(value,str) and len(value)==19:
        try:
            if datetime.fromisoformat(value).isoformat(" ")==value:
                return value
        except ValueError:
            pass
    return None


def _finished(events, tasks):
    # Archive, restore, new attachments and link changes update other dates.
    # Only a state transition can supply a completion time.
    latest={}
    ambiguous=set()
    for event in events:
        number=event["task"]
        if number not in tasks:
            continue
        state,_,note=event["detail"].partition(" ")
        if state not in ledger.STATES:
            continue
        if number not in latest:
            latest[number]=_date(event["utc"]) if state=="done" and note==tasks[number]["note"] else None
        elif state=="done" and latest[number]==event["utc"]:
            ambiguous.add(number)
    return latest,ambiguous


def _decisions(db,owner,tasks,dates,ambiguous):
    """A completed task by itself is not proof that a submission was approved."""
    result={}
    if not tasks or not relay.exists(db):
        return result
    numbers=tuple(tasks)
    query="""SELECT s.task,s.id AS submission,s.sender,s.utc AS submitted,s.file,s.digest,
          d.id AS decision,d.text,d.utc
        FROM desk_messages s JOIN desk_messages d ON d.replyTo=s.id AND d.task=s.task
        JOIN task_links l ON l.task=s.task AND l.worker=s.sender AND l.ended IS NULL
        WHERE s.kind='submit' AND s.state='approved' AND s.sender=s.responsible AND s.recipient=?
          AND d.kind='decision' AND d.sender=s.recipient AND d.recipient=s.sender
          AND d.responsible=s.sender AND d.id>s.id AND d.state IN ('pending','read','received','answered')
          AND s.utc>=l.started AND s.utc<=d.utc AND s.task IN ("""+",".join("?" for _ in numbers)+")"
    for row in db.execute(query,(owner,*numbers)):
        n=row["task"]
        if (n in ambiguous or not dates.get(n) or row["utc"]!=dates[n]
                or tasks[n]["note"]!=row["text"] or tasks[n]["thread"]!=row["sender"]):
            continue
        if n in result:
            ambiguous.add(n)
            result.pop(n)
        else:
            result[n]=dict(row)
    return result


def _visible(path):
    try:
        library_fs._parts(path)
        return True
    except ValueError:
        return False


def completed_tasks(db,data):
    current=dict(db.execute("SELECT id,revision FROM tasks WHERE state='done'"))
    # A temporary handoff review is a workflow receipt, not a completed deliverable.
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_successors'").fetchone():
        for row in db.execute("SELECT review FROM desk_successors WHERE review IS NOT NULL"):
            current.pop(row[0],None)
    if relay.exists(db):
        for row in db.execute("SELECT task FROM desk_messages WHERE kind='submit' AND state IN ('pending','read')"):
            current.pop(row[0],None)
    return {t["id"]:t for t in data["tasks"] if t["state"]=="done" and current.get(t["id"])==t["revision"]}


def completion_dates(data):
    # Only these dates and ambiguity flags depend on the long event stream.
    # Check eligibility, current revisions and review evidence on every read.
    done={t["id"]:t for t in data["tasks"] if t["state"]=="done"}
    return _finished(data["events"],done)


def _tasks(db,data,editor,finished):
    tasks=completed_tasks(db,data)
    dates,ambiguous=finished
    ordered=sorted(tasks,key=lambda n:(dates.get(n) or "",n),reverse=True)
    selected={n:tasks[n] for n in ordered[:LIMIT]}
    evidence=_decisions(db,data["coordinator"],selected,dates,ambiguous.copy()) if editor else {}
    files={n:[] for n in selected}
    for f in data["files"]:
        if f["task"] in files and _visible(f["path"]):
            files[f["task"]].append(f["id"])
    items=[]
    for n,t in selected.items():
        record=evidence.get(n)
        item=dict(kind="task",id=n,utc=dates.get(n),outcome="approved" if record else "done",
                  thread=t["thread"],files=files[n],revision=t["revision"])
        if record:
            item.update(submission=record["submission"],decision=record["decision"])
            if (_visible(record["file"]) and isinstance(record["digest"],str)
                    and re.fullmatch("[a-f0-9]{64}",record["digest"])):
                item["delivery"]=dict(name=Path(record["file"]).name,ref=_stamp(t["revision"],record))
        item["ref"]=_stamp(item,t["title"],t["note"])
        items.append(item)
    return items,len(ordered)>LIMIT


def approved(r):
    return (r["state"]=="approved" and _date(r["decided"]) and _date(r["utc"]) and r["decided"]>=r["utc"]
            and isinstance(r["text"],str) and r["text"].strip()
            and isinstance(r["reply"],str) and r["reply"].strip())


def summary(db,data,*,finished=None):
    ledger.check_root(db)
    owner=ledger.meta(db,"coordinator")
    if not owner or owner!=data["coordinator"]:
        raise ValueError(_STALE)
    editor=data["settings"].get("canEdit") is True and os.getenv("CODEX_THREAD_ID")==owner
    tasks,more_tasks=_tasks(db,data,editor,finished if finished is not None else completion_dates(data))
    reviews=[]
    if editor and not data.get("unverified"):
        visible={w["id"] for w in data["workers"] if not w.get("archived") and not w.get("unavailable")}
        for r in data.get("reviews",[]):
            if r["sender"] in visible and approved(r):
                reviews.append(r)
    reviews.sort(key=lambda r:(r["decided"],r["id"]),reverse=True)
    rows=tasks+[dict(kind="review",id=r["id"],utc=r["decided"],thread=r["sender"],
                     outcome="approved",ref=_stamp("review",r)) for r in reviews[:LIMIT]]
    rows.sort(key=lambda r:(r["utc"] or "",r["id"],r["kind"]),reverse=True)
    return dict(items=rows,more=more_tasks or len(reviews)>LIMIT,limit=LIMIT,
                partial=bool(data.get("unverified") or data.get("missingWorkers")))


def preview(db,server,request,editor):
    """Open only the current approved submission, by receipt, never a caller's path."""
    if (editor is not True or set(request)!={"op","task","ref"}
            or not isinstance(request["ref"],str) or not re.fullmatch("[a-f0-9]{64}",request["ref"])):
        raise ValueError(_STALE)
    server.lifecycle._admin(db,server,editor)
    n=relay.identifier(request["task"])
    verified=server.directory.read(force=True)
    db.execute("BEGIN")
    server.lifecycle._admin(db,server,editor)
    task=ledger.get_task(db,n,include_archived=True)
    if task["state"]!="done" or not verified or server.owner not in verified:
        raise ValueError(_STALE)
    ledger.worker(db,task["thread"],verified)
    events=db.execute("SELECT task,detail,utc FROM events WHERE task=? ORDER BY rowid DESC",(n,))
    dates,ambiguous=_finished(events,{n:task})
    record=_decisions(db,server.owner,{n:task},dates,ambiguous).get(n)
    if not record or _stamp(task["revision"],record)!=request["ref"]:
        raise ValueError(_STALE)
    path=record["file"]
    try:
        entry=library_fs.stat_entry(db,0,path)
        raw=library_fs.read(db,0,path,entry["stamp"])
        if hashlib.sha256(raw).hexdigest()!=record["digest"]:
            raise ValueError(_STALE)
        return dict(library._document(entry["name"],raw),name=entry["name"],size=len(raw),
                    task=n,ref=request["ref"])
    except (ValueError,OSError):
        raise ValueError(_STALE) from None
