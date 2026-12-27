"""Project-scoped GitHub metadata. Never store tokens, diffs or review bodies."""
from desk_catalog import native as _local_text
import hashlib
import json
import re
import time

import ledger
import operations


KEY="github-project-v1"
PUSH_PENDING=_local_text('gitdesk.labels')
LABELS=dict(branch=_local_text('gitdesk.labels_2'),draft=_local_text('gitdesk.labels_3'),review=_local_text('gitdesk.labels_4'),waiting=_local_text('gitdesk.labels_5'),
            landing=_local_text('gitdesk.labels_6'),merged=_local_text('gitdesk.labels_7'),closed=_local_text('gitdesk.labels_8'))
PRIVATE={"key","link","worker","owner","events","next","stamp","permit","attempt","account","binding","guard","manualHash","permitSha","accessIssue","issueUtc","fixId","pendingTip"}
ACCESS_ISSUES={"signin","sso","forbidden","not-found","rate-limit","unavailable",
               "renamed","empty","identity","readonly"}


def read(db):
    stored=ledger.meta(db,KEY)
    return json.loads(stored) if stored else dict(revision=0,repos=[],items=[])


def save(db,data):
    if not db.in_transaction:
        raise ValueError(_local_text('gitdesk.save'))
    data["revision"]+=1
    ledger.put(db,KEY,json.dumps(data,separators=(",",":"),ensure_ascii=False))


def reveal(item):
    result={k:v for k,v in item.items() if k not in PRIVATE}
    if item.get("pendingTip"):
        result["pushPending"]=True
        result["note"]=PUSH_PENDING
    return result


def summary(db,editor):
    import forge
    data=read(db)
    if editor:
        for r in data["repos"]:
            ref=r.pop("binding",None)
            if ref:
                row=db.execute("SELECT rowid,worker FROM task_links WHERE task=? AND ended IS NULL",(r["task"],)).fetchone()
                if not row or ref!=[row[0],operations.identity(row[1])]:
                    r.pop("added",None)
        return dict(data,auth=forge.auth_status(),items=[reveal(i) for i in data["items"]])
    return dict(revision=0,repos=[],items=[],auth=dict(available=False,source="",detail=_local_text('gitdesk.summary')))


def watches(db):
    return sum(bool(i["watch"] or i["busy"]) for i in read(db)["items"])


def halt(item,note):
    item.pop("fixId",None)
    if item.get("pendingTip"):
        note=PUSH_PENDING
    item.update(watch=False,auto=False,busy=False,permit="",note=note,next=0,remaining=0)
    item["revision"]+=1


def mark_incident(item,exc):
    """Record only classified failures on a PR that can be explicitly re-read."""
    code=getattr(exc,"github_code",None)
    if item.get("number") and code in ACCESS_ISSUES:
        item.update(accessIssue=code,issueUtc=time.strftime("%Y-%m-%d %H:%M:%S",time.gmtime()))


def clear_incident(item):
    if item.pop("accessIssue",None):
        item.pop("issueUtc",None)
        item["note"]=_local_text('gitdesk.clear_incident')


def recovery_kind(data,item):
    """After checking assignment, prefer uncertain writes over access checks."""
    if item.get("attempt"):
        return "git-receipt"
    if item.get("accessIssue") not in ACCESS_ISSUES:
        return None
    scope=item.get("scope",0)
    linked=repo(data,item["slug"],scope)
    if (linked and linked["id"]==item["repoId"] and linked.get("viewer")==item.get("account")
            and (not scope or (scope==item["task"] and linked.get("binding")==[item["link"],item["worker"]]))):
        return "repo-access"
    return None


def suspend(db,note,only=None):
    if not ledger.meta(db,KEY):
        return
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    data=read(db)
    changed=False
    for i in data["items"]:
        if (only is None or only==i["task"]) and (i["watch"] or i["busy"]):
            halt(i,note)
            changed=True
    if changed:
        save(db,data)


def slug(value):
    if (not isinstance(value,str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}/[a-zA-Z0-9_.-]{1,100}",value)
            or value.endswith(("/.","/..",".git"))):
        raise ValueError(_local_text('gitdesk.slug'))
    return value


def repo(data,name,task):
    name=slug(name).lower()
    return next((r for r in data["repos"] if r["slug"].lower()==name and r["task"]==task),None)


def item_for(data,task):
    return next((i for i in data["items"] if i["task"]==task),None)


def binding(db,task):
    row=db.execute("""SELECT l.rowid, l.worker FROM task_links l JOIN tasks t ON l.task=t.id
         JOIN workers w ON l.worker=w.id WHERE l.task=? AND l.ended IS NULL AND
         t.archived=0 AND t.state!='done' AND w.resolved=0""",(task,)).fetchone()
    if not row:
        raise ValueError(_local_text('gitdesk.binding'))
    return (row[0],operations.identity(row[1]))


def ensure_bound(db,owner,item):
    if item["owner"]!=operations.identity(owner) or (item["link"],item["worker"])!=binding(db,item["task"]):
        raise ValueError(_local_text('gitdesk.ensure_bound'))


def context(db,tid):
    """A connection does not implicitly grant a thread an editable clone."""
    if not ledger.meta(db,KEY):
        return ""
    data=read(db)
    who=operations.identity(tid)
    lines=[]
    for i in data["items"]:
        if i["worker"]!=who or i["state"] in ("closed","merged"):
            continue
        try:
            ensure_bound(db,ledger.meta(db,"coordinator"),i)
        except ValueError:
            continue
        lines.append(_local_text('gitdesk.context').format(i['task'], i['slug'], i['head'], i['base'], i['path']))
    if lines:
        return (_local_text('gitdesk.context_2')+"\n".join(lines))
    defaults=[r["slug"]+(_local_text('gitdesk.context_4') if r.get("empty") else "") for r in data["repos"] if not r["task"]]
    if defaults and not db.execute("SELECT 1 FROM task_links WHERE worker=?",(tid,)).fetchone():
        return _local_text('gitdesk.context_5')+", ".join(defaults)+_local_text('gitdesk.context_3')
    return ""


def alerts(db,i,text,category="tasks"):
    if operations.present(db):
        operations.alert(db,category,_local_text('gitdesk.alerts').format(i['task'], i['slug'])+text,
                         f"pull/{i['key']}/{i['revision']}",i["worker"])


def fingerprint(obj):
    return hashlib.sha256(json.dumps(obj,sort_keys=True,ensure_ascii=False).encode()).hexdigest()


def verify_repo(old,new,write=False):
    if (not new.get("id") or old["id"]!=new["id"] or old["slug"].lower()!=new["slug"].lower()
            or new.get("archived") or (old.get("viewer") and new.get("viewer")!=old["viewer"])):
        problem=ValueError(_local_text('gitdesk.verify_repo'))
        problem.github_code="identity"
        raise problem
    if write and not new.get("push"):
        problem=ValueError(_local_text('gitdesk.verify_repo_2'))
        problem.github_code="readonly"
        raise problem


def verify_pr(i,pr):
    identity_changed=(pr.get("repoId")!=i["repoId"] or pr.get("headRepoId")!=i["repoId"]
        or (pr.get("headSlug") or "").lower()!=i["slug"].lower()
        or (i.get("account") and i["account"]!=pr.get("viewer")))
    if (identity_changed or pr["number"]!=i["number"]
        or pr["head"]!=i["head"] or pr["base"]!=i["base"]
        or not all(isinstance(s,str) and re.fullmatch("[a-f0-9]{40}",s) for s in [pr["sha"],pr["baseSha"]])):
        problem=ValueError(_local_text('gitdesk.verify_pr'))
        if identity_changed:
            problem.github_code="identity"
        raise problem


def obstacles(pr):
    reasons=[]
    if pr["state"]!="open":
        reasons.append(_local_text('gitdesk.obstacles'))
    if pr["draft"]:
        reasons.append(_local_text('gitdesk.obstacles_2'))
    if pr["landing"] or pr.get("queueEnabled") or pr.get("autoMerge"):
        reasons.append(_local_text('gitdesk.obstacles_3'))
    if not pr["complete"]:
        reasons.append(_local_text('gitdesk.obstacles_4'))
    if pr["reviewDecision"] not in ("","APPROVED"):
        reasons.append(_local_text('gitdesk.obstacles_5'))
    if pr["comments"]:
        reasons.append(_local_text('gitdesk.obstacles_6'))
    if any(c["state"] not in ("success","neutral") for c in pr["checks"]):
        reasons.append(_local_text('gitdesk.obstacles_7'))
    if pr.get("mergeable") is not True or pr["mergeState"]!="CLEAN":
        reasons.append(_local_text('gitdesk.obstacles_8'))
    return reasons


def stage(pr):
    if pr["state"] in ("merged","closed"):
        return pr["state"]
    if pr["landing"]:
        return "landing"
    if pr["draft"]:
        return "draft"
    if (not pr["complete"] or pr["comments"] or pr["reviewDecision"]=="CHANGES_REQUESTED"
            or pr["mergeState"]=="DIRTY" or any(c["state"]=="failure" for c in pr["checks"])):
        return "waiting"
    return "review"


def ci_state(pr):
    checks={c["state"] for c in pr["checks"]}
    if "failure" in checks:
        return _local_text('gitdesk.ci_state')
    if not pr["complete"] or "unknown" in checks:
        return _local_text('gitdesk.ci_state_2')
    if "pending" in checks:
        return _local_text('gitdesk.ci_state_3')
    return _local_text('gitdesk.ci_state_4') if checks else ""


def update_pr(i,pr):
    verify_pr(i,pr)
    target=stage(pr)
    changed=target!=i["state"] or i["watch"] or i["busy"]
    i.update(state=target,ci=ci_state(pr),remoteSha=pr["sha"],title=pr["title"][:200],
             url="https://github.com/{}/pull/{}".format(i["slug"],i["number"]))
    if changed and target in ("closed","merged"):
        halt(i,"PR "+LABELS[target]+_local_text('gitdesk.update_pr'))


def fresh_item(task,owner,repo,base,head,key,link,local):
    return dict(task=task,owner=operations.identity(owner),link=link[0],worker=link[1],key=key,
        slug=repo["slug"],repoId=repo["id"],account=repo.get("viewer"),base=base,head=head,
        path=local["path"],sha=local["sha"],remoteSha="",number=0,title="",url="",note="",
        watch=False,auto=False,remaining=0,busy=False,revision=1,state="branch",next=0,
        permit="",events=[],attempt="",stamp="",guard="")


def begin_watch(i,auto,budget):
    import secrets
    clear_incident(i)
    i.update(watch=True,auto=auto,remaining=budget if auto else 0,next=int(time.time())+15,
             permit=secrets.token_hex(16),note=_local_text('gitdesk.begin_watch') if auto else _local_text('gitdesk.begin_watch_2'))
    i["revision"]+=1


def changed(db,i):
    label=LABELS[i["state"]]
    if i["state"] not in ("merged","closed") and i.get("ci"):
        label+=" · "+i["ci"]
    alerts(db,i,"PR #{} · {}".format(i["number"],label))

