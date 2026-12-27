"""Read-only evidence for a linked repository. No credentials or raw results leave this module."""
from desk_catalog import native as _local_text
from contextlib import closing, contextmanager
from datetime import datetime
from pathlib import Path
import re
import shutil

import channel
import forge
import github_connector as connector
import portable
import threads


_HEAD = """
query ProjectTestBranch($owner:String!, $name:String!, $qualified:String!, $selected:Boolean!) {
  viewer { login }
  repository(owner:$owner, name:$name) {
    databaseId nameWithOwner isArchived isEmpty defaultBranchRef { name }
    ref(qualifiedName:$qualified) @include(if:$selected) { name prefix target { __typename oid } }
  }
}"""
_CHECKS = """
query ProjectCommitChecks($owner:String!, $name:String!, $oid:GitObjectID!) {
  viewer { login }
  repository(owner:$owner, name:$name) {
    databaseId nameWithOwner
    object(oid:$oid) { __typename oid ... on Commit {
      statusCheckRollup { state contexts(first:100) {
        totalCount pageInfo { hasNextPage }
        nodes { __typename ... on CheckRun { id status conclusion } ... on StatusContext { id state } }
      } }
    } }
  }
}"""
_REVIEWS = """
query ProjectIndependentReviews($owner:String!, $name:String!, $branch:String!, $base:String!) {
  viewer { login }
  repository(owner:$owner, name:$name) {
    databaseId nameWithOwner
    pullRequests(first:10,states:[OPEN],headRefName:$branch,baseRefName:$base) {
      pageInfo { hasNextPage }
      nodes {
        number state isDraft headRefName headRefOid baseRefName
        headRepository { databaseId nameWithOwner }
        author { __typename login }
        latestOpinionatedReviews(first:50) {
          pageInfo { hasNextPage }
          nodes { state author { __typename login } commit { oid } }
        }
      }
    }
  }
}"""
_ERRORS = (KeyError, ValueError, TypeError, AttributeError, IndexError, OSError, RuntimeError, OverflowError)


class _Changed(ValueError):
    """A mismatched account, repository or head invalidates the entire result."""


def _require(condition):
    if not condition:
        raise ValueError


def branch_name(value):
    if value == "":
        return value
    try:
        _require(isinstance(value, str) and value == value.strip() and value.upper() != "HEAD"
                 and not value.lower().startswith("refs/") and len(value.encode()) <= 255)
        return forge._branch(portable._field(value, 200))
    except (ValueError, TypeError):
        raise ValueError(_local_text('repo_readiness.branch_name')) from None


def _sha(value):
    _require(value != "0"*40)
    return forge._sha(value)


def _identity(old, name, number, viewer):
    if not isinstance(name,str) or name.lower() != old["slug"].lower():
        raise _Changed("renamed")
    if type(number) is not int or number != old["id"]:
        raise _Changed("replaced")
    if viewer != old["viewer"]:
        raise _Changed("account")


def _graph(old, document, **variables):
    repo, viewer = forge._graph(old["slug"], document, **variables)
    _identity(old,repo["nameWithOwner"],repo["databaseId"],viewer)
    return repo


def _local_head(old, branch):
    repo = _graph(old,_HEAD,qualified="refs/heads/"+branch,selected=bool(branch))
    _require(type(repo["isArchived"]) is bool)
    base = branch_name(forge._default_branch(repo))
    if repo["isArchived"] or not base or not branch or branch == base:
        return repo["isArchived"],base,None
    ref = repo["ref"]
    if ref is None:
        return False,base,None
    if ref["name"]!=branch or ref["prefix"]!="refs/heads/" or ref["target"]["__typename"]!="Commit":
        raise _Changed("changed")
    return False,base,_sha(ref["target"]["oid"])


def _nodes(connection, maximum):
    rows = connection["nodes"]
    _require(isinstance(rows,list) and len(rows)<=maximum)
    if (connection["pageInfo"]["hasNextPage"] is not False or type(connection.get("totalCount",0)) is not int or
            connection.get("totalCount",len(rows)) != len(rows)):
        raise _incomplete()
    return rows


def _incomplete():
    error = ValueError()
    error.github_code = "partial"
    return error


def _totals(values, overall=None):
    counts = {key:values.count(key) for key in ("success","pending","failure","neutral","unknown")}
    if not values and overall in ("unknown","failure","pending"):
        state = "unknown"
    elif not values:
        state = "none"
    elif counts["failure"] or overall=="failure":
        state = "failed"
    elif counts["unknown"] or overall=="unknown":
        state = "unknown"
    elif counts["pending"] or overall=="pending":
        state = "pending"
    elif counts["neutral"] or overall=="neutral":
        state = "inconclusive"
    else:
        state = "passed"
    return dict(state=state, total=len(values), **counts)


def _run(status, conclusion):
    if status == "COMPLETED":
        return forge.check_state(conclusion)
    if status in ("EXPECTED","PENDING","REQUESTED","WAITING","QUEUED","IN_PROGRESS"):
        return "pending"
    return "unknown"


def _local_checks(old,branch,sha):
    commit = _graph(old,_CHECKS,oid=sha)["object"]
    if commit["__typename"]!="Commit" or commit["oid"]!=sha:
        raise _Changed("changed")
    rollup = commit["statusCheckRollup"]
    if rollup is None:
        return _totals([])
    values,seen=[],set()
    for row in _nodes(rollup["contexts"],100):
        _require(isinstance(row["id"],str) and row["id"] and row["id"] not in seen)
        seen.add(row["id"])
        if row["__typename"]=="CheckRun":
            values.append(_run(row["status"],row.get("conclusion")))
        else:
            _require(row["__typename"]=="StatusContext")
            values.append(forge.check_state(row["state"]))
    return _totals(values,forge.check_state(rollup["state"]))


def _login(actor):
    name = actor.get("login") if isinstance(actor,dict) else None
    return name.lower() if isinstance(name,str) and re.fullmatch("[A-Za-z0-9][A-Za-z0-9-]{0,38}",name) else None


def _latest(votes):
    # The plugin returns history, in no guaranteed order. Only conflicting
    # opinions require timestamps. IDs and list order are not chronology.
    states={v["state"] for v in votes}
    if len(states)==1:
        return states.pop()
    dated=[]
    for vote in votes:
        stamp=vote.get("submitted_at") or vote.get("submittedAt")
        if not isinstance(stamp,str) or not re.fullmatch(
                r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d(?:\.\d{1,6})?(?:Z|[+-]\d\d:\d\d)",stamp):
            return None
        try:
            dated.append((datetime.fromisoformat(stamp.replace("Z","+00:00")),vote["state"]))
        except ValueError:
            return None
    last=max(t for t,_ in dated)
    latest={state for t,state in dated if t==last}
    return latest.pop() if len(latest)==1 else None


def _opinions(old, author, rows, sha, number):
    # Only an actual opinion on this exact head by a separate human counts.
    # Neither repository roles, requests for review nor a previous head suffice.
    author = _login(author)
    _require(author)
    by_user={}
    uncertain=False
    for review in rows:
        state=review["state"].upper()
        if state not in ("APPROVED","CHANGES_REQUESTED","DISMISSED"):
            continue
        user=review.get("author") or review.get("user") or {}
        oid=(review.get("commit") or {}).get("oid") or review.get("commit_id")
        login=_login(user)
        if oid and _sha(oid)!=sha:
            continue
        if login in (author,old["viewer"].lower()) or user.get("__typename",user.get("type"))=="Bot":
            continue
        if not oid or not login or user.get("__typename",user.get("type"))!="User":
            uncertain=True
            continue
        by_user.setdefault(login,[]).append(dict(review,state=state))
    current=[state for votes in by_user.values() if (state:=_latest(votes))!="DISMISSED"]
    if "CHANGES_REQUESTED" in current:
        state="changes"
    elif uncertain or None in current:
        return dict(state="unknown",reason="opinions",pr=number)
    else:
        state="reviewed" if current else "none"
    return dict(state=state, pr=number, count=sum(v is not None for v in current))


def _local_reviews(old, branch, base, sha):
    repo = _graph(old,_REVIEWS,branch=branch,base=base)
    records = _nodes(repo["pullRequests"],10)
    if not records:
        return dict(state="no-pr")
    pr, = records
    source = pr["headRepository"]
    if (pr["headRefName"]!=branch or pr["baseRefName"]!=base or pr["headRefOid"]!=sha or
            source["databaseId"]!=old["id"] or source["nameWithOwner"].lower()!=old["slug"].lower()
            or pr["state"]!="OPEN"):
        raise _Changed("changed")
    number=forge._number(pr["number"])
    if pr["isDraft"] is True:
        return dict(state="draft",pr=number)
    _require(pr["isDraft"] is False)
    return _opinions(old,pr["author"],_nodes(pr["latestOpinionatedReviews"],50),sha,number)


def _failure(exc):
    code = getattr(exc,"github_code",None)
    return code if code in {*forge._PROBLEMS,"partial","unsupported"} else "unknown"


def _evidence(fn,*args):
    try:
        return fn(*args)
    except _Changed:
        raise
    except _ERRORS as exc:
        if _failure(exc)=="renamed":
            raise _Changed("renamed") from None
        return dict(state="unknown",reason=_failure(exc))


def _inspect(old,branch,head,checks,reviews):
    before=head(old,branch)
    archived,base,sha=before
    if archived:
        return dict(code="archived")
    if not base:
        return dict(code="empty")
    if not branch or branch==base or not sha:
        code="choose" if not branch else "default" if branch==base else "missing"
        return dict(code=code,defaultBranch=base)
    ci=_evidence(checks,old,branch,sha)
    review=_evidence(reviews,old,branch,base,sha)
    if head(old,branch)!=before:
        raise _Changed("changed")
    return dict(code="verified",defaultBranch=base,sha=sha,checks=ci,review=review)


def _plugin_head(read, metadata, old, branch):
    repo=metadata()
    _identity(old,repo["slug"],repo["id"],repo["viewer"])
    base=branch_name(repo["defaultBranch"])
    if repo["archived"] or repo.get("empty") or not branch or branch==base:
        return repo["archived"],base,None
    owner,name=old["slug"].split("/")
    matches=read("github.search_branches",owner=owner,repo_name=name,query=branch,page_size=50)
    _require(isinstance(matches["branches"],list) and len(matches["branches"])<=50)
    if not any(r["branch"]==branch for r in matches["branches"]):
        if matches.get("cursor"):
            raise _incomplete()
        return False,base,None
    # Branch search is fuzzy and returns names only. Resolve a heads ref,
    # never a same-name tag, a prefix search hit or an arbitrary Git expression.
    commit=read("github.fetch_commit",repo_full_name=old["slug"],
                commit_sha="refs/heads/"+branch)["commit"]
    sha=_sha(commit["sha"])
    urls=(f'https://api.github.com/repos/{old["slug"]}/commits/{sha}'.lower(),
          f'https://github.com/{old["slug"]}/commit/{sha}'.lower())
    if "url" in commit and commit["url"].lower() not in urls:
        raise _Changed("changed")
    return False,base,sha


def _rows(data,key):
    rows=data[key]
    _require(isinstance(rows,list))
    if len(rows)>=100 or data.get("cursor") or data.get("hasNextPage") or data.get("total_count",len(rows))!=len(rows):
        raise _incomplete()
    return rows


def _workflow(old, row, branch, sha, event):
    # Some app versions return only the run ID and the two Actions API URLs.
    # In that case the event and commit are filters, not fields on the run.
    for key, expected in (("head_sha",sha),("event",event),("head_branch",branch)):
        if key in row and row[key]!=expected:
            raise _Changed("changed")
    for key in ("repository","head_repository"):
        if key in row:
            repo=row[key]
            _identity(old,repo["full_name"],repo["id"],old["viewer"])
    ident=row.get("id")
    if "id" in row:
        _require(type(ident) is int and 0<ident<2**53)
    slug=old["slug"].lower()
    urls={"jobs_url":f"https://api.github.com/repos/{slug}/actions/runs/{ident}/jobs",
          "logs_url":f"https://api.github.com/repos/{slug}/actions/runs/{ident}/logs",
          "url":f"https://api.github.com/repos/{slug}/actions/runs/{ident}",
          "html_url":f"https://github.com/{slug}/actions/runs/{ident}"}
    for key, expected in urls.items():
        if key in row and (not ident or not isinstance(row[key],str) or row[key].lower()!=expected):
            raise _Changed("changed")
    filtered=not all(k in row for k in ("repository","head_sha","event","head_branch"))
    _require(not filtered or ident and "jobs_url" in row and "logs_url" in row)
    name=row.get("name")
    safe_name=name if isinstance(name,str) and name.isprintable() and len(name)<=120 else ""
    return dict(id=ident,event=event,name=safe_name,filtered=filtered,
                state=_run(row["status"].upper(),(row.get("conclusion") or "").upper()))


def _status(old,result,row,sha):
    expected=f'https://api.github.com/repos/{old["slug"]}/statuses/{sha}'
    if row.get("sha",sha)!=sha or "url" in row and row["url"].lower()!=expected.lower():
        raise _Changed("changed")
    _require(row.get("sha")==sha or row.get("url") or result.get("sha")==sha)
    return forge.check_state(row["state"].upper())


def _plugin_checks(read, old, branch, sha, *, details=False):
    # The connected app exposes commit statuses and separate Actions runs.
    # Report the observed scope only. This is not a branch protection check.
    args=dict(repo_full_name=old["slug"],commit_sha=sha)
    values,runs,seen=[],[],set()
    incomplete=None
    for event in (None,"push","pull_request"):
        try:
            result=(read("github.fetch_commit_workflow_runs",event=event,**args) if event else
                    read("github.get_commit_combined_status",**args))
            if result.get("sha",sha)!=sha:
                raise _Changed("changed")
            key="workflow_runs" if event else "statuses"
            try:
                rows=_rows(result,key)
            except ValueError as exc:
                if not details or _failure(exc)!="partial":
                    raise
                rows=result[key][:100]
                incomplete="partial"
        except _Changed:
            raise
        except _ERRORS as exc:
            if not details or _failure(exc)=="renamed":
                raise
            incomplete=_failure(exc)
            continue
        for row in rows:
            try:
                if event:
                    run=_workflow(old,row,branch,sha,event)
                    if run["id"]:
                        if run["id"] in seen:
                            raise _Changed("changed")
                        seen.add(run["id"])
                    runs.append(run)
                    values.append(run["state"])
                else:
                    values.append(_status(old,result,row,sha))
            except _Changed:
                raise
            except _ERRORS as exc:
                if not details:
                    raise
                incomplete=incomplete or _failure(exc)
    totals=_totals(values,"unknown" if incomplete else None)
    if details:
        totals.update(runs=runs)
        if incomplete:
            totals["reason"]=incomplete
    return totals


def _plugin_reviews(read, old, branch, base, sha):
    slug=old["slug"]
    hits=read("github.search_prs",repository_full_name=slug,query=sha,state="open",topn=2)
    matches=_rows(hits,"issues")
    if not matches:
        return dict(state="no-pr")
    hit,=matches
    number=forge._number(hit.get("issue_number",hit.get("number")))
    if "number" in hit and forge._number(hit["number"])!=number:
        raise _Changed("changed")
    pr=read("github.get_pr_info",repository_full_name=slug,pr_number=number)
    urls=(f"https://github.com/{slug}/pull/{number}".lower(),
          f"https://api.github.com/repos/{slug}/pulls/{number}".lower())
    if (pr["url"].lower() not in urls or forge._number(pr["number"])!=number or pr["state"].lower()!="open"
            or pr["merged"] is not False or pr["head"]!=branch or pr["head_sha"]!=sha):
        raise _Changed("changed")
    _identity(old,pr["head_repo_full_name"],pr["head_repo_id"],old["viewer"])
    if pr["base"]!=base:
        target=branch_name(pr["base"])
        if not target or target==branch:
            raise _Changed("changed")
        return dict(state="other-base",pr=number,base=target)
    if pr["draft"] is True:
        return dict(state="draft",pr=number)
    _require(pr["draft"] is False)
    rows=_rows(read("github.list_pull_request_reviews",repo_full_name=slug,pr_number=number),"reviews")
    for item in rows:
        if "pull_request_url" in item and item["pull_request_url"].lower() not in urls:
            raise _Changed("changed")
    return _opinions(old,pr["user"],rows,sha,number)


@contextmanager
def plugin_reads(old):
    from functools import partial
    with threads.budget(60), closing(channel.Pipe(lambda event: None,lambda: None)) as pipe:
        session=connector._session(pipe)
        def read(tool, **args):
            if tool not in session[1]:
                error=ValueError()
                error.github_code="unsupported"
                raise error
            return connector._read(pipe,session,tool,**args)
        metadata=partial(connector._metadata,pipe,old["slug"],session)
        yield read,metadata


def _plugin(old, branch):
    from functools import partial
    with plugin_reads(old) as (read,metadata):
        return _inspect(old,branch,partial(_plugin_head,read,metadata),
                        partial(_plugin_checks,read),partial(_plugin_reviews,read))


def inspect(old, branch):
    """No authorization token, local copy, database write or job is created."""
    linked=old.get("source")==connector.SOURCE
    plugin=linked and not forge.auth_status()["available"]
    try:
        if not plugin:
            try:
                result=_inspect(old,branch,_local_head,_local_checks,_local_reviews)
            except ValueError as exc:
                # gh may be installed but signed out. Never change accounts
                # after an identity mismatch or a repository-specific denial.
                if not linked or _failure(exc)!="signin":
                    raise
                plugin=True
        if plugin:
            result=_plugin(old,branch)
    except _Changed as exc:
        result=dict(code=exc.args[0])
    except _ERRORS as exc:
        result=dict(code=_failure(exc))
    git=shutil.which("git")
    result.update(source=connector.SOURCE if plugin else "local",
                  gitDetected=bool(git and Path(git).is_absolute() and Path.cwd() not in Path(git).resolve().parents))
    return result
