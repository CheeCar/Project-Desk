"""Coordinator-only two-step actions for a single task branch."""
from desk_catalog import native as _local_text
from collections import deque
import re
import secrets
import time

import branchbox
import forge
import github_connector
import gitdesk as store
import ledger
import operations
import pr_inspect
import repo_readiness

ACTIONS=dict(connect=_local_text('gitflow.labels'),disconnect=_local_text('gitflow.labels_2'),branch=_local_text('gitflow.labels_3'),
    push=_local_text('gitflow.labels_4'),create=_local_text('gitflow.labels_5'),link=_local_text('gitflow.labels_6'),review=_local_text('gitflow.labels_7'),
    watch=_local_text('gitflow.labels_8'),stop=_local_text('gitflow.labels_9'),fix=_local_text('gitflow.labels_10'),merge=_local_text('gitflow.labels_11'))


def check(condition,message):
    if not condition:
        raise ValueError(message)


def text(req,key,limit,required=True):
    s=req.get(key,"")
    check(isinstance(s,str) and len(s)<=limit and (s.strip() or not required) and "\0" not in s,
          _local_text('gitflow.text'))
    return s.strip()


def number(req,key):
    v=req.get(key)
    check(type(v) is int and 0<=v<2**53,_local_text('gitflow.number'))
    return v


def flag(req,key):
    value=req.get(key,False)
    check(type(value) is bool,_local_text('gitflow.flag'))
    return value


def coords(i):
    return i["key"],i["slug"],i["base"],i["head"]


def _remote(i):
    pr=forge.status(i["slug"],i["number"])
    store.verify_pr(i,pr)
    return pr


def _guard(db,s,editor):
    ledger.check_root(db)
    ledger.require_lead(db)
    check(editor and ledger.actor()==s.owner,_local_text('gitflow.guard'))
    s.lifecycle.check_board(db)


def _member(db,s,task,i=None,*,verified=None):
    if i:
        store.ensure_bound(db,s.owner,i)
    target=ledger.get_task(db,task)
    ledger.check_handover(db,target["thread"],task)
    current=store.binding(db,task)
    if verified is None:
        verified=s.directory.read(force=True) or {}
    check(s.owner in verified and target["thread"] in verified and target["thread"]!=s.owner,
          _local_text('gitflow.member'))
    return current


def _auth(db,s):
    _guard(db,s,True)
    ledger.require_active(db)
    check(not s.lifecycle.retired,_local_text('gitflow.auth'))


def _repo(slug, *, for_link=False):
    name=store.slug(slug)
    # Only the explicit association flow may consult the connected app.
    # All Git and PR operations keep their native, independently checked login.
    if for_link and not forge.auth_status()["available"]:
        r=github_connector.repo(name)
    else:
        r=forge.repo(name)
    check(store.slug(r["slug"]).lower()==slug.lower() and r.get("id") and r.get("viewer"),
          _local_text('gitflow.repo'))
    if not for_link and (r.get("empty") or not r.get("defaultBranch")):
        raise forge._problem("empty")
    return r


def _pr_gate(pr,req):
    check(pr["state"]=="open",_local_text('gitflow.pr_gate'))
    check(pr["sha"]==req.get("sha") and pr["baseSha"]==req.get("baseSha"),_local_text('gitflow.pr_gate_2'))


def _trusted(repo,pr):
    return [dict(author=c.get("author",""),body=c.get("body","")[:2600],path=c.get("path",""),
                 id=c.get("id")) for c in pr["comments"]+pr["reviews"]
            if c.get("association") in ("MEMBER","OWNER","COLLABORATOR") and c.get("body")
            and c.get("state","COMMENTED") in ("COMMENTED","CHANGES_REQUESTED")
            and (not c.get("sha") or c["sha"]==pr["sha"])]


def evidence(i,pr):
    failures=[dict(name=c["name"],detail=c.get("detail","")[:1200]) for c in pr["checks"] if c["state"]=="failure"]
    comments=_trusted(i,pr)
    return dict(failures=failures,comments=comments)


def _local(i):
    return branchbox.inspect(*coords(i))


def _invariants(db,s,req,d):
    action=req["action"]
    task=number(req,"task")
    check(action in ACTIONS,_local_text('gitflow.invariants'))
    check(number(req,"revision")==d["revision"],_local_text('gitflow.invariants_2'))
    if action in ("connect","disconnect"):
        if task and action=="connect":
            _member(db,s,task)
        return
    check(task,_local_text('gitflow.invariants_3'))
    i=store.item_for(d,task)
    check(bool(i)!=(action=="branch"),_local_text('gitflow.invariants_4'))
    if action!="stop":
        _member(db,s,task,i)
        if i:
            check(not i["busy"],_local_text('gitflow.invariants_5'))
            check(i["state"] not in ("closed","merged"),_local_text('gitflow.invariants_6'))
            check(not i.get("attempt"),_local_text('gitflow.invariants_7'))


def _stamp(db,action,task):
    revision=ledger.get_task(db,task)["revision"] if task and action not in ("disconnect","stop") else None
    return [ledger.meta(db,"project-revision"),ledger.meta(db,"settings-revision"),revision]


def _association_access(old):
    """Verify a connector link or a repository that had no initial commit."""
    connector=old.get("source")==github_connector.SOURCE and not forge.auth_status()["available"]
    extra=dict(source=github_connector.SOURCE,roleWrite=None) if connector else {}
    try:
        fresh=github_connector.repo(old["slug"]) if connector else forge.repo(old["slug"])
    except ValueError as exc:
        return getattr(exc,"github_code","unknown"),extra
    if fresh["id"]!=old["id"]:
        return "replaced",extra
    if fresh["viewer"]!=old["viewer"]:
        return "account",extra
    if connector:
        extra["roleWrite"]=fresh["roleWrite"]
    if fresh["archived"]:
        return "archived",extra
    if fresh.get("empty"):
        return "empty",dict(extra,empty=True)
    extra.update(defaultBranch=fresh["defaultBranch"],empty=False)
    write=fresh["roleWrite"] if connector else fresh["push"]
    return ("readonly" if write is False else "ok"),extra


def _access(db,s,req):
    readiness=req["op"]=="git-readiness"
    pull=req["op"]=="git-pr-inspect"
    fields={"op","slug","task","revision"}
    if readiness or pull:
        fields.update(("repoId","number" if pull else "branch"))
    check(set(req)==fields,_local_text('gitflow.access'))
    slug=store.slug(req["slug"])
    task=number(req,"task")
    revision=number(req,"revision")
    if readiness or pull:
        repo_id=number(req,"repoId")
        query=dict(number=forge._number(req["number"])) if pull else dict(branch=repo_readiness.branch_name(req["branch"]))

    def proof():
        # Membership reads can block. Recheck local authority after each read
        # and never hold a database write lock while contacting GitHub.
        verified=s.directory.read(force=True) or {}
        _auth(db,s)
        check(s.owner in verified,_local_text('gitflow.proof'))
        data=store.read(db)
        check(data["revision"]==revision,_local_text('gitflow.proof_2'))
        repo=store.repo(data,slug,task)
        check(repo and type(repo.get("id")) is int and repo["id"]>0
              and isinstance(repo.get("viewer"),str) and repo["viewer"].strip(),
              _local_text('gitflow.proof_3'))
        if readiness or pull:
            check(repo["id"]==repo_id,_local_text('gitflow.proof_4'))
        if task:
            link=_member(db,s,task,verified=verified)
            check(repo.get("binding")==list(link),_local_text('gitflow.proof_5'))
        return repo,_stamp(db,"access",task)

    before=proof()
    linked=before[0]
    if readiness or pull:
        result=(pr_inspect if pull else repo_readiness).inspect(linked,**query)
        check(proof()==before,_local_text('gitflow.access_2'))
        return dict(result,slug=linked["slug"],repoId=repo_id,task=task,revision=revision,**query,
                    utc=db.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0])
    if linked.get("source")==github_connector.SOURCE or linked.get("empty"):
        code,extra=_association_access(linked)
    else:
        code,extra=forge.access(linked),{}
    check(proof()==before,_local_text('gitflow.access_2'))
    read,write={"ok":(True,True),"readonly":(True,False),
                "archived":(True,False),"empty":(True,None)}.get(code,(None,None))
    return dict(code=code,utc=db.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0],
                read=read,write=None if extra.get("source")==github_connector.SOURCE else write,**extra)


def plan(db,s,req,seed):
    action=req["action"]
    task=number(req,"task")
    d=store.read(db)
    _invariants(db,s,req,d)
    i=store.item_for(d,task)
    details=[]
    blockers=[]
    plan=dict(action=action,task=task,stamp=_stamp(db,action,task))
    if action in ("connect","disconnect"):
        name=store.slug(req.get("slug"))
        existing=store.repo(d,name,task)
        details=[name,_local_text('gitflow.plan_8')+str(task) if task else _local_text('gitflow.plan')]
        if action=="connect":
            check(not existing and len(d["repos"])<32,_local_text('gitflow.plan_2'))
            r=_repo(name,for_link=True)
            check(not r["archived"],_local_text('gitflow.plan_3'))
            if r.get("empty"):
                details.extend([_local_text('gitflow.plan_46')+r["viewer"]+_local_text('gitflow.plan_28'),
                                _local_text('gitflow.plan_16')])
            else:
                details.extend([_local_text('gitflow.plan_46')+r["viewer"]+_local_text('gitflow.plan_47')+r["defaultBranch"],
                                _local_text('gitflow.plan_29') if r["push"] else _local_text('gitflow.plan_30')])
            if r.get("source")==github_connector.SOURCE:
                details.append(_local_text('gitflow.plan_9'))
            plan["repo"]=dict(r,task=task)
        else:
            check(existing,_local_text('gitflow.plan_4'))
            plan["repo"]=existing
            if any(j["repoId"]==existing["id"] and j.get("scope",0)==task and (j["watch"] or j["busy"]) for j in d["items"]):
                blockers.append(_local_text('gitflow.plan_10'))
            details.append(_local_text('gitflow.plan_5'))
    elif action=="stop":
        details=[_local_text('gitflow.plan_6')]
    else:
        name=store.slug(req.get("slug")) if action=="branch" else i["slug"]
        scope=(task if store.repo(d,name,task) else 0) if action=="branch" else i["scope"]
        old=store.repo(d,name,scope)
        check(old,_local_text('gitflow.plan_7'))
        r=_repo(name)
        store.verify_repo(old,r,write=action not in ("link","review","watch") or flag(req,"auto"))
        plan.update(repo=r,scope=scope)
        details=[_local_text('gitflow.plan_11').format(name, task)+r["viewer"]]
        if action=="branch":
            base=text(req,"base",180,False) or r["defaultBranch"]
            head=f"desk/t{task}-{seed[:10]}"
            check(not base.startswith(("-", "/")) and ".." not in base and re.fullmatch(r"[\w./-]+",base)
                  and base!=head,_local_text('gitflow.plan_12'))
            plan.update(base=base,head=head,key=seed,link=store.binding(db,task))
            details.extend([_local_text('gitflow.plan_17').format(base, head),_local_text('gitflow.plan_18')])
        else:
            check(i["repoId"]==r["id"] and i["account"]==r["viewer"],_local_text('gitflow.plan_13'))
            details.append(i["head"]+" → "+i["base"])
            check(i["head"]!=r["defaultBranch"],_local_text('gitflow.plan_14'))
            if action in ("push","create","fix","link","merge"):
                local=_local(i)
                plan["local"]=local
                details.append(_local_text('gitflow.plan_53')+local["sha"][:12]+_local_text('gitflow.plan_50')+str(local["ahead"])+_local_text('gitflow.plan_31'))
                check(not local["behind"],_local_text('gitflow.plan_19'))
                check(not local["dirty"],_local_text('gitflow.plan_20'))
            if action in ("push","create"):
                check(local["sha"]==req.get("sha") and local["ahead"]>0,_local_text('gitflow.plan_21'))
                prev=branchbox.remote(name,i["head"])
                check(prev in (i["remoteSha"],local["sha"]),_local_text('gitflow.plan_22'))
                plan["remote"]=prev
                details.append(_local_text('gitflow.plan_23'))
                if action=="push":
                    check(prev!=local["sha"],_local_text('gitflow.plan_32'))
            if action in ("link","create"):
                check(not i["number"],_local_text('gitflow.plan_24'))
                if action=="create":
                    check(not forge.find(name,i["head"],i["base"]),_local_text('gitflow.plan_33'))
                    title=text(req,"title",240)
                    check(len(title.splitlines())==1,_local_text('gitflow.plan_34'))
                    plan.update(title=title,body=text(req,"body",12000,False),draft=flag(req,"draft"))
                    details.extend([(_local_text('gitflow.plan_54') if plan["draft"] else _local_text('gitflow.plan_55'))+title,plan["body"] or _local_text('gitflow.plan_51')])
                else:
                    no=number(req,"number")
                    check(no,_local_text('gitflow.plan_35'))
                    pr=_remote(dict(i,number=no))
                    check(pr["sha"]==local["sha"],_local_text('gitflow.plan_36'))
                    plan.update(number=no,sha=pr["sha"])
                    details.append(_local_text('gitflow.plan_37').format(no, pr['title']))
            if action in ("review","merge","watch","fix") or (action=="push" and i["number"]):
                check(i["number"],_local_text('gitflow.plan_25'))
                pr=_remote(i)
                if action=="push":
                    check(pr.get("queueKnown",True) and not pr.get("autoMerge") and not pr["landing"] and pr["state"]=="open" and pr["sha"]==prev,_local_text('gitflow.plan_38'))
                else:
                    _pr_gate(pr,req)
                plan.update(sha=pr["sha"],baseSha=pr["baseSha"],prHash=store.fingerprint(pr))
                details.append(_local_text('gitflow.plan_48').format(i["number"],pr["sha"][:12],pr["baseSha"][:12]))
                if action=="review":
                    event=req.get("event")
                    check(event in ("COMMENT","APPROVE","REQUEST_CHANGES"),_local_text('gitflow.plan_39'))
                    check(event=="COMMENT" or pr["author"].lower()!=r["viewer"].lower(),_local_text('gitflow.plan_40'))
                    plan.update(event=event,body=text(req,"body",12000,event!="APPROVE"))
                    details.extend([{"COMMENT":_local_text('gitflow.plan_56'),"APPROVE":_local_text('gitflow.plan_57'),"REQUEST_CHANGES":_local_text('gitflow.plan_58')}[event],
                                    plan["body"] or _local_text('gitflow.plan_52')])
                if action in ("merge","fix") or action=="watch" and flag(req,"auto"):
                    check(pr["sha"]==_local(i)["sha"]==i["remoteSha"],_local_text('gitflow.plan_41'))
                    check(not pr["landing"] and not pr.get("autoMerge"),_local_text('gitflow.plan_42'))
                if action=="merge":
                    method=req.get("method")
                    check(method in ("squash","merge","rebase") and method in r["methods"],_local_text('gitflow.plan_43'))
                    blockers.extend(store.obstacles(pr))
                    plan["method"]=method
                    details.append(_local_text('gitflow.plan_60')+method+_local_text('gitflow.plan_59')+i["base"]+_local_text('gitflow.plan_49'))
                if action=="fix":
                    check(pr["complete"] and any(evidence(i,pr).values()),_local_text('gitflow.plan_44'))
                    check(not i["watch"],_local_text('gitflow.plan_45'))
        if action in ("watch","create","fix"):
            auto=flag(req,"auto") or action=="fix"
            watch=action!="create" or flag(req,"watch")
            budget=req.get("budget",1) if auto and action!="fix" else 1
            check(type(budget) is int and 1<=budget<=3 and (watch or not auto),_local_text('gitflow.plan_15'))
            plan.update(auto=auto,watch=watch,budget=budget)
            if watch:
                details.append(_local_text('gitflow.plan_26'))
            if auto:
                details.append(_local_text('gitflow.plan_27').format(budget))
    plan["proof"]=store.fingerprint([d["revision"],ledger.meta(db,"project-revision"),plan,details,blockers])
    return plan,dict(title=ACTIONS[action],details=details,blockers=blockers)


def _save(db,d):
    store.save(db,d)
    db.commit()


def _track(db,d,i,pr):
    old=i["state"],i["remoteSha"],i.get("ci","")
    store.update_pr(i,pr)
    if i["auto"] and i.get("permitSha")!=pr["sha"]:
        store.halt(i,_local_text('gitflow.track'))
    if old!=(i["state"],i["remoteSha"],i.get("ci","")):
        i["revision"]+=1
        store.changed(db,i)


def _check_working(db,s,i):
    tid=ledger.get_task(db,i["task"])["thread"]
    check(not s.chats.hub.active(tid) and not any(r["worker"]==i["worker"] for r in operations.active(db,s.owner)),
          _local_text('gitflow.check_working'))


def _target(db,s,task):
    data=store.read(db)
    i=store.item_for(data,task)
    check(i,_local_text('gitflow.target'))
    store.ensure_bound(db,s.owner,i)
    return data,i


def _detail(db,s,req):
    task=number(req,"task")
    d,i=_target(db,s,task)
    local=_local(i)
    before=store.fingerprint(i)
    i["sha"]=local["sha"]
    pr=None
    linked=store.repo(d,i["slug"],i["scope"])
    if linked:
        check(linked["id"]==i["repoId"] and linked.get("viewer")==i.get("account"),
              _local_text('gitflow.detail'))
        if not i["number"] and i["attempt"] in ("create","push"):
            expected=branchbox.remote(i["slug"],i["head"])
            check(expected in (i["remoteSha"],local["sha"]),_local_text('gitflow.detail_3'))
            i["remoteSha"]=expected
            if i["attempt"]=="create" and expected:
                i["number"]=forge.find(i["slug"],i["head"],i["base"]) or 0
        if i["number"]:
            pr=_remote(i)
            store.clear_incident(i)
        if i.get("pendingTip"):
            # A PR response alone can lag behind a push. Only this explicit
            # read may reconcile the receipt once the worker has stopped.
            if not i["busy"] and pr and branchbox.remote(i["slug"],i["head"])==pr["sha"]:
                expected=i.pop("pendingTip")
                i["attempt"]=""
                i["note"]=(_local_text('gitflow.detail_5') if pr["sha"]==expected else
                           _local_text('gitflow.detail_6'))
        elif i["attempt"]:
            i["note"]=_local_text('gitflow.detail_4')
            i["attempt"]=""
    if pr or before!=store.fingerprint(i):
        db.execute("BEGIN IMMEDIATE")
        _auth(db,s)
        store.ensure_bound(db,s.owner,i)
        check(store.read(db)["revision"]==d["revision"],_local_text('gitflow.detail_2'))
        if pr:
            _track(db,d,i,pr)
        if before!=store.fingerprint(i):
            _save(db,d)
        else:
            db.commit()
    return dict(item=store.reveal(i),revision=d["revision"],local=local,pr=pr,
                mergeBlockers=store.obstacles(pr) if pr else [],notice=i["note"])


class Manager:
    def __init__(self):
        self.tickets={}
        self.worker=None
        self.finished_fixes=deque()

    def process(self,db,s,req,editor=False):
        _guard(db,s,editor)
        op=req["op"]
        if op=="git-stop":
            db.execute("BEGIN IMMEDIATE")
            _guard(db,s,editor)
            task=number(req,"task")
            store.suspend(db,_local_text('gitflow.process_4'),task)
            self.tickets.clear()
            return dict(notice=_local_text('gitflow.process_6'),task=task)
        ledger.require_active(db)
        if op in ("git-access","git-readiness","git-pr-inspect"):
            return _access(db,s,req)
        if op=="git-check":
            return _repo(store.slug(req.get("slug")),for_link=True)
        if op=="git-detail":
            return _detail(db,s,req)
        if op=="git-diff":
            d,i=_target(db,s,number(req,"task"))
            if flag(req,"remote"):
                check(i["number"] and store.repo(d,i["slug"],i["scope"]),_local_text('gitflow.process_7'))
                pr=_remote(i)
                diff=forge.diff(i["slug"],i["number"])
                latest=_remote(i)
                check(pr["sha"]==latest["sha"] and pr["baseSha"]==latest["baseSha"],_local_text('gitflow.process_8'))
                return dict(diff=diff,sha=pr["sha"])
            return dict(diff=branchbox.diff(*coords(i)),sha=_local(i)["sha"])
        if op=="git-plan":
            check(isinstance(req.get("action"),str) and req["action"] in ACTIONS,_local_text('gitflow.process_5'))
            seed=secrets.token_hex(16)
            prepared,view=plan(db,s,req,seed)
            now=time.monotonic()
            self.tickets={k:v for k,v in list(self.tickets.items())[-11:] if v[0]>now}
            if not view["blockers"]:
                token=secrets.token_urlsafe(24)
                self.tickets[token]=(now+120,seed,dict(req),prepared["proof"])
                view["ticket"]=token
            return view
        check(op=="git-apply",_local_text('gitflow.process'))
        token=req.get("ticket")
        saved=self.tickets.pop(token,None) if isinstance(token,str) else None
        check(saved and time.monotonic()<saved[0],_local_text('gitflow.process_2'))
        _,seed,original,proof=saved
        p,view=plan(db,s,original,seed)
        check(not view["blockers"] and proof==p["proof"],_local_text('gitflow.process_3'))
        return self.apply(db,s,original,p)

    def apply(self,db,s,req,p):
        task=p["task"]
        action=p["action"]
        r=p.get("repo")
        db.execute("BEGIN IMMEDIATE")
        _auth(db,s)
        d=store.read(db)
        _invariants(db,s,req,d)
        check(p["stamp"]==_stamp(db,action,task),_local_text('gitflow.apply'))
        i=store.item_for(d,task)
        note=ACTIONS[action]+_local_text('gitflow.apply_2')
        if action=="connect":
            if task:
                try:
                    ref=store.binding(db,task)
                except ValueError:
                    pass  # The repository is associated with an unbound task.
                else:
                    r=dict(r,added=db.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0],binding=list(ref))
            d["repos"].append(r)
        elif action=="disconnect":
            d["repos"].remove(r)
        elif action=="branch":
            check(store.binding(db,task)==p["link"],_local_text('gitflow.apply_4'))
            db.commit()
            local=branchbox.create(p["key"],r["slug"],p["base"],p["head"])
            db.execute("BEGIN IMMEDIATE")
            _auth(db,s)
            check(store.read(db)["revision"]==d["revision"] and store.binding(db,task)==p["link"]
                  and p["stamp"]==_stamp(db,action,task),
                  _local_text('gitflow.apply_5'))
            i=store.fresh_item(task,s.owner,r,p["base"],p["head"],p["key"],p["link"],local)
            i["scope"]=p["scope"]
            d["items"].append(i)
            note=_local_text('gitflow.apply_3')
        elif action=="stop":
            store.halt(i,_local_text('gitflow.apply_6'))
        elif action=="link":
            i["number"]=p["number"]
            _track(db,d,i,_remote(i))
        elif action in ("watch","fix"):
            if p["auto"]:
                _check_working(db,s,i)
            store.begin_watch(i,p["auto"],p["budget"])
            i.update(permitSha=p["sha"],once=action=="fix",next=int(time.time())+1,
                     guard=ledger.meta(db,"settings-revision"))
            if action=="fix":
                i["events"]=[]
                i["manualHash"]=p["prHash"]
                note=_local_text('gitflow.apply_7')
        else:
            if action!="review":
                _check_working(db,s,i)
            # Reserve durably before any remote write. Do not replay after a
            # crash. Only a user-triggered remote read can clear uncertainty.
            i.update(attempt=action,note=_local_text('gitflow.apply_9'))
            _save(db,d)
            db.execute("BEGIN IMMEDIATE")
            _auth(db,s)
            store.ensure_bound(db,s.owner,i)
            check(store.read(db)["revision"]==d["revision"] and p["stamp"]==_stamp(db,action,task),
                  _local_text('gitflow.apply_8'))
            try:
                note=self.remote(db,d,i,p)
                i["attempt"]=""
                if not i["watch"]:
                    i["note"]=note
            except (ValueError,OSError) as e:
                pending=isinstance(e,(forge.Unknown,branchbox.Unknown,OSError))
                if not pending and action not in ("create","merge"):
                    i["attempt"]=""
                safe=str(e) if isinstance(e,ValueError) else _local_text('gitflow.apply_10')
                store.halt(i,safe+_local_text('gitflow.apply_11'))
                store.mark_incident(i,e)
                store.alerts(db,i,i["note"],"errors")
                _save(db,d)
                raise ValueError(i["note"]) from None
        if i and action not in ("connect","disconnect"):
            i["revision"]+=1
            ledger.event(db,task,"GitHub "+ACTIONS[action]+" · "+i["slug"]+" · "+i["head"])
        _save(db,d)
        return dict(task=task,notice=note)

    @staticmethod
    def remote(db,d,i,p):
        action=p["action"]
        name=i["slug"]
        if action in ("create","push"):
            expected=p["local"]["sha"]
            tip=branchbox.publish(*coords(i),expected,p["remote"])
            check(tip==expected,_local_text('gitflow.remote_7'))
            i.update(sha=tip,remoteSha=tip,permitSha=tip)
            if action=="push":
                if i["number"]:
                    _track(db,d,i,_remote(i))
                return _local_text('gitflow.remote_9')+tip[:12]
            i["number"]=forge.create(name,i["head"],i["base"],p["title"],p["body"],p["draft"])
            pr=_remote(i)
            check(pr["sha"]==expected,_local_text('gitflow.remote_8'))
            _track(db,d,i,pr)
            if p["watch"] and pr["state"]=="open":
                store.begin_watch(i,p["auto"],p["budget"])
                i.update(once=False,guard=ledger.meta(db,"settings-revision"))
            return _local_text('gitflow.remote').format(i['number'])
        # The review and merge API accept a head SHA. Recheck the base and CI
        # immediately before the call as well; GitHub enforces branch rules.
        pr=_remote(i)
        check(store.fingerprint(pr)==p["prHash"],_local_text('gitflow.remote_2'))
        if action=="review":
            forge.review(name,i["number"],p["sha"],p["event"],p["body"])
            return _local_text('gitflow.remote_3')
        check(action=="merge" and not store.obstacles(pr),_local_text('gitflow.remote_4'))
        result=forge.merge(name,i["number"],p["sha"],p["method"])
        fresh=_remote(i)
        check(result.get("merged") and fresh["state"]=="merged" and fresh["sha"]==p["sha"],
              _local_text('gitflow.remote_5'))
        _track(db,d,i,fresh)
        return _local_text('gitflow.remote_6')+result["sha"][:12]

