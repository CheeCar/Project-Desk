"""On-demand projections of the same measured turns. No estimates from today's task links."""
from desk_catalog import native as _local_text
from collections import defaultdict

import re

import gitdesk
import ledger
import meter
import operations
import recent_results
import reviews
import timetable


def _tokens(row, gaps=()):
    total=meter._count(row.get("total"))
    if total is None and "total" not in gaps:
        parts=[meter._count(row.get(k)) for k in ("input","output")]
        if None not in parts:
            total=meter._count(sum(parts))
    return total


def _bucket(**fields):
    return dict(fields,total=None,cached=None,turns=0,estimated=False,partialCache=False)


def _add(bucket, n, cached, estimate):
    bucket["total"]=(bucket["total"] or 0)+n
    bucket["estimated"] |= estimate
    if cached is None:
        bucket["partialCache"]=True
    else:
        bucket["cached"]=(bucket["cached"] or 0)+cached


def _receipts(db,owner,roster):
    """Bind the native (thread,turn) pair. Conflicting receipts cannot win by row order."""
    grouped=defaultdict(list)
    if operations.present(db):
        columns={row[1] for row in db.execute("PRAGMA table_info(desk_activity)")}
        fields=["id","source","worker","turn","job","reservation","state","retry","meterTask","meterLink","meterBasis"]
        select=",".join(name if name in columns else "NULL AS "+name for name in fields)
        for r in db.execute("SELECT "+select+" FROM desk_activity WHERE owner=? AND turn IS NOT NULL",
                            (operations.identity(owner),)):
            grouped[(r["worker"],r["turn"])].append(dict(r))
    links={}
    schedules={}
    for row in db.execute("SELECT rowid,task,worker FROM task_links"):
        if row["worker"] in roster:
            links[row["rowid"]]=(row["task"],row["worker"])
    if timetable._exists(db):
        for row in db.execute("""SELECT r.id,r.job,r.task,r.binding,r.turn,r.status FROM desk_schedule_runs r
                JOIN desk_schedules s ON s.id=r.job WHERE s.owner=? AND r.task IS NOT NULL""",(owner,)):
            schedules[row["id"]]=dict(row)
        # A successful retry updates the reservation's final turn. Keep the
        # failed original only with a matching, later recovery receipt.
        for number,record in schedules.items():
            record["retryReceipts"]={}
        for group in grouped.values():
            if len(group)==1:
                r=group[0]
                record=schedules.get(r["reservation"])
                if (record and r["source"]=="recovery" and r["turn"]==record["turn"] and
                        r["job"]==record["job"]):
                    record["retryReceipts"][r["worker"]]=r["id"]
    bindings={timetable._binding(task,number,tid):(task,tid) for number,(task,tid) in links.items()}
    return grouped,links,schedules,bindings


def _classify(rows,tid,links,schedules,bindings):
    if not rows:
        return None,"unrecorded"
    if len(rows)!=1:
        return None,"ambiguous"
    r=rows[0]
    if r["state"] in ("queued","withdrawn") or r["source"] in ("lead-wake","compact","successor"):
        return None,"unassigned"
    if r["reservation"] is not None or r["source"]=="schedule":
        record=schedules.get(r["reservation"])
        # A recovery may share the reservation but has its own turn ID.
        if (not record or record["job"]!=r["job"] or record["status"] in ("reserved","blocked")
                or r["source"] not in ("schedule","recovery")
                or r["source"]=="schedule" and record["turn"]!=r["turn"] and not (
                    r["state"]=="failed" and r["retry"]=="sent"
                    and record["retryReceipts"].get(r["worker"],0)>r["id"])
                or bindings.get(record["binding"])!=(record["task"],tid)
                or r["meterTask"] not in (None,record["task"])):
            return None,"ambiguous"
        return record["task"],"schedule"
    if r["meterBasis"]=="multiple":
        return None,"multiple"
    if r["meterBasis"] in ("launch","single"):
        if links.get(r["meterLink"])==(r["meterTask"],tid):
            return r["meterTask"],r["meterBasis"]
        return None,"ambiguous"
    return None,"unassigned" if r["source"]=="thread" else "unrecorded"


def _results(db,owner,tasks,roster):
    completed=recent_results.completed_tasks(db,dict(tasks=list(tasks.values())))
    buckets={("task",n):_bucket(kind="task",id=n,revision=t["revision"]) for n,t in completed.items()}
    by_turn=defaultdict(list)
    if reviews._exists(db):
        columns={r[1] for r in db.execute("PRAGMA table_info(desk_reviews)")}
        modern={"meterActivity","meterTurn"}<=columns
        for row in db.execute("SELECT * FROM desk_reviews WHERE state='approved'"):
            if row["sender"] not in roster or row["sender"]==owner or not recent_results.approved(row):
                continue
            key=("review",row["id"])
            buckets[key]=_bucket(kind="review",id=row["id"],thread=row["sender"],decided=row["decided"])
            if modern and row["meterTurn"] and row["meterActivity"]:
                by_turn[(row["sender"],row["meterTurn"],row["meterActivity"])].append(key)
    return buckets,by_turn


def _origin(rows, lead):
    """An action and a task link are independent facts about the same turn."""
    if not rows:
        return None, "unrecorded"
    sources = {r["source"] for r in rows}
    if len(sources) != 1:
        return None, "ambiguous"
    source = sources.pop()
    if source not in ("chat", "thread", "batch", "schedule", "wake", "direct", "lead-wake",
                       "recovery", "compact", "successor", "pull") or lead != (source == "lead-wake"):
        return None, "unrecorded"
    if any(r["state"] not in ("running", "completed", "failed", "interrupted") for r in rows):
        return None, "incomplete"
    return source, None


def _watch_gaps(db, owner, links, tasks):
    # The ephemeral PR helper reserves an event before starting. Neither a
    # poll nor a reservation is evidence of a measured native thread turn.
    try:
        items = gitdesk.read(db)["items"]
    except (ValueError, KeyError, TypeError):
        return
    if not isinstance(items, list):
        return
    seen = set()
    for item in items:
        if not isinstance(item, dict) or item.get("owner") != operations.identity(owner):
            continue
        task, link, events = item.get("task"), item.get("link"), item.get("events")
        if type(task) is not int or task not in tasks or type(link) is not int or link not in links:
            continue
        number, tid = links[link]
        if number != task or operations.identity(tid) != item.get("worker") or not isinstance(events, list):
            continue
        keys = {(task, link, k) for k in events[-40:] if isinstance(k, str) and re.fullmatch("[0-9a-f]{64}", k)}
        added = keys - seen
        if added:
            seen.update(added)
            utc = item.get("started")
            yield dict(id=task, revision=tasks[task]["revision"], thread=tid, count=len(added),
                       utc=utc if isinstance(utc, str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2} [0-9]{2}:[0-9]{2}:[0-9]{2}", utc) else None)


def annotate(db,owner,stats,roster):
    """Task, result and schedule totals overlap. Never add one dimension to another."""
    operations.check(db,owner)
    tasks={t["id"]:t for t in ledger.rows(db,ledger.TASKS)}
    task_usage={n:_bucket(id=n,revision=t["revision"]) for n,t in tasks.items()}
    results,by_turn=_results(db,owner,tasks,roster)
    receipts,links,schedules,bindings=_receipts(db,owner,roster)
    origins={}
    known,missing=0,0
    seen=set()
    for row in stats["rows"]:
        tid=row["id"]
        if tid not in roster or tid in seen:
            raise ValueError(_local_text('usage_attribution.annotate'))
        seen.add(tid)
        worker=operations.identity(tid)
        turns=row.get("turns") or []
        total=_tokens(row,row.get("gaps",()))
        if total is None:
            missing+=1
        else:
            known+=total
        used={k:0 for k in ("task","result","origin")}
        ids=set()
        duplicate=set()
        measured=0
        for turn in turns:
            key=turn["id"]
            if key in ids:
                duplicate.add(key)
            ids.add(key)
            measured+=_tokens(turn,row.get("gaps",())) or 0
        conflict=row.get("conflict") or total is not None and measured>total
        for turn in turns:
            key=turn["id"]
            rows=receipts.get((worker,key),[])
            receipt=rows[0] if len(rows)==1 else None
            n,basis=_classify(rows,tid,links,schedules,bindings)
            if n not in tasks:
                n=None
            origin,reason=_origin(rows,tid==owner)
            turn.update(origin=None,originGap=reason,source=receipt["source"] if receipt else None,
                        job=receipt["job"] if receipt and basis=="schedule" else None,
                        activity=receipt["id"] if receipt else None,basis=basis)
            amount=_tokens(turn,row.get("gaps",()))
            if (conflict or total is None or amount is None or key in duplicate or turn.get("baseline")):
                turn["basis"]=turn["originGap"]="incomplete"
                continue
            cached=meter._count(turn.get("cached"))
            inputs=meter._count(turn.get("input"))
            if cached is not None and (cached>amount or inputs is not None and cached>inputs):
                cached=None
            estimate=bool(row.get("estimated") or row.get("source")=="account" or turn.get("estimated")
                          or turn.get("total") is None or basis=="single")
            turn.update(tokens=amount,estimated=estimate,cacheRead=cached)
            if origin and key:
                turn["origin"]=origin
                if origin not in origins:
                    origins[origin]=_bucket(id=origin)
                bucket=origins[origin]
                _add(bucket,amount,cached,estimate)
                bucket["turns"]+=1
                used["origin"]+=amount
            if n is not None:
                turn["task"]=n
                _add(task_usage[n],amount,cached,estimate)
                task_usage[n]["turns"]+=1
                used["task"]+=amount
            # A task delivery is one view of the task. A task-free review
            # covers only the matching submitting turn, never all sender usage.
            candidates=by_turn.get((tid,key,turn["activity"]),[])
            if n is not None and ("task",n) in results:
                candidates=[("task",n),*candidates]
            if len(candidates)==1:
                result=candidates[0]
                turn["result"]=dict(kind=result[0],id=result[1])
                _add(results[result],amount,cached,estimate or result[0]=="review")
                results[result]["turns"]+=1
                used["result"]+=amount
            elif candidates:
                turn["resultConflict"]=True
        row["unattributed"]={k:total-v if total is not None else None for k,v in used.items()}
    known=known if len(seen)>missing else None
    summary=dict(total=known,missingThreads=missing,tasks=list(task_usage.values()),results=list(results.values()))
    summary.update(origins=list(origins.values()), watchGaps=list(_watch_gaps(db,owner,links,tasks)))
    for field,kind in (("tasks","task"),("results","result"),("origins","origin")):
        assigned=sum(item["total"] or 0 for item in summary[field])
        summary[kind+"Unattributed"]=None if known is None else known-assigned
    stats["attribution"]=summary
