"""GitHub.com only. Bounded reads, no redirect, retry, local secret store or shell.

Only the transport and the ephemeral Git authentication helper need credentials().
Never include credentials, raw API errors or CLI output in a project snapshot.
"""
from desk_catalog import native as _local_text
from http.client import HTTPSConnection, HTTPException
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
from urllib.parse import urlencode


class Unknown(ValueError):
    """GitHub may already have performed a write. Reconcile before proceeding."""


_HOST = "api.github.com"
_JSON = "application/vnd.github+json"
_DIFF = "application/vnd.github.diff"
_NO_AUTH = _local_text('forge.labels')
_VERIFY = _local_text('forge.labels_2')
_FORBIDDEN = _local_text('forge.labels_3')
_NOT_FOUND = _local_text('forge.labels_4')
_LIMIT = _local_text('forge.labels_5')
_SSO = _local_text('forge.labels_6')
_INVALID = _local_text('forge.labels_7')
_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}")
_SHA = re.compile(r"[0-9a-f]{40}")
_QUEUE = "isInMergeQueue isMergeQueueEnabled autoMergeRequest { enabledAt }"
_PROBLEMS = {
    "signin": _local_text('forge.labels_8'),
    "sso": _SSO, "rate-limit": _LIMIT, "not-found": _NOT_FOUND, "forbidden": _FORBIDDEN,
    "unavailable": _local_text('forge.labels_9'),
    "renamed": _local_text('forge.labels_10'),
    "empty": _local_text('forge.labels_11'),
}
_GRAPH_CODES = {
    "FORBIDDEN": "forbidden", "NOT_FOUND": "not-found", "RATE_LIMITED": "rate-limit",
    "UNAUTHORIZED": "signin", "UNAUTHENTICATED": "signin", "SAML_SSO_REQUIRED": "sso",
    "SERVICE_UNAVAILABLE": "unavailable", "INTERNAL": "unavailable",
    "INTERNAL_SERVER_ERROR": "unavailable",
}


def _problem(code, message=None):
    # Keep the panel's exact ValueError type and its safe localized message.
    error = ValueError(message or _PROBLEMS[code])
    error.github_code = code
    return error


class _NoQueueAccess(ValueError):
    """Only queue metadata was denied. A reduced read is still useful."""


def _queue_denied(error):
    if not isinstance(error, dict) or error.get("type") != "FORBIDDEN":
        return False
    path = error.get("path")
    return (isinstance(path, list) and len(path) >= 3 and path[:2] == ["repository", "pullRequest"]
            and path[2] in ("autoMergeRequest", "isInMergeQueue", "isMergeQueueEnabled"))


def _cli():
    path = shutil.which("gh")
    if path and Path(path).is_absolute() and Path.cwd() not in Path(path).resolve().parents:
        return path
    return None


def auth_status():
    """Presence only. Calling this on a snapshot must not invoke gh or the network."""
    for source in ("GH_TOKEN", "GITHUB_TOKEN"):
        if os.environ.get(source):
            return dict(available=True, source=source, detail=_local_text('forge.auth_status_2'))
    if _cli():
        return dict(available=True, source="gh", detail=_local_text('forge.auth_status'))
    return dict(available=False, source="", detail=_NO_AUTH)


def credentials():
    value = os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN")
    if not value:
        cli = _cli()
        if not cli:
            raise _problem("signin", _NO_AUTH)
        try:
            proc = subprocess.run([cli, "auth", "token", "--hostname", "github.com"],
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.DEVNULL, timeout=5, check=True,
                                  env=dict(os.environ, GH_PROMPT_DISABLED="1", GH_HOST="github.com"))
            value = proc.stdout.decode("ascii").strip()
        except (OSError, UnicodeError, subprocess.SubprocessError):
            raise _problem("signin", _local_text('forge.credentials_2')) from None
    if not re.fullmatch(r"[!-~]{1,8192}", value):
        raise _problem("signin", _local_text('forge.credentials'))
    return value


def _fail(code, sso=False, limited=False):
    if code == 429 or limited:
        raise _problem("rate-limit")
    if code == 408 or code >= 500:
        raise _problem("unavailable")
    if code == 401:
        raise _problem("signin")
    if sso:
        raise _problem("sso")
    if code == 404:
        raise _problem("not-found")
    if code == 403:
        raise _problem("forbidden")
    if code in (405, 409):
        raise ValueError(_local_text('forge.fail_2'))
    if code == 422:
        raise ValueError(_local_text('forge.fail_3'))
    if 300 <= code < 400:
        raise ValueError(_local_text('forge.fail_4'))
    raise ValueError(_local_text('forge.fail'))


def _request(path, method="GET", payload=None, accept=_JSON):
    # A fixed HTTPSConnection does not follow redirects or trust any URL in
    # a GitHub response. GraphQL here contains only fixed, read-only queries.
    writing = method != "GET" and path != "/graphql"
    headers = {"Accept": accept, "User-Agent": "Project-Desk", "Authorization": "Bearer " + credentials()}
    if path != "/graphql":
        headers["X-GitHub-Api-Version"] = "2026-03-10"
    if payload is not None:
        headers["Content-Type"] = "application/json"
    body = json.dumps(payload).encode("ascii") if payload is not None else None
    conn = HTTPSConnection(_HOST, timeout=10)
    try:
        conn.request(method, path, body=body, headers=headers)
        response = conn.getresponse()
        code = response.status
        if code not in (200, 201):
            if writing and (code < 300 or code >= 500 or code == 408):
                raise Unknown(_VERIFY)
            _fail(code, bool(response.getheader("X-GitHub-SSO")),
                  code == 403 and (response.getheader("X-RateLimit-Remaining") == "0"
                                   or bool(response.getheader("Retry-After"))))
        if not writing and response.getheader("X-GitHub-SSO"):
            # A 200 with partial results must not confirm repository access.
            raise _problem("sso")
        limit = 512 * 1024 if accept == _DIFF else 4 * 1024 * 1024
        data = response.read(limit + 1)
        if len(data) > limit:
            if writing:
                raise Unknown(_VERIFY)
            raise ValueError(_local_text('forge.request') if accept == _DIFF else
                             _local_text('forge.request_2'))
        if accept == _DIFF:
            return data.decode("utf8", "replace")
        return json.loads(data.decode("utf8"))
    except (HTTPException, OSError, UnicodeError, json.JSONDecodeError, RecursionError):
        if writing:
            raise Unknown(_VERIFY) from None
        raise _problem("unavailable") from None
    finally:
        conn.close()


def _slug(value):
    if (not isinstance(value, str) or not _NAME.fullmatch(value)
            or value.split("/")[1] in (".", "..")):
        raise ValueError(_local_text('forge.slug'))
    return value


def _number(value):
    if type(value) is not int or not 0 < value < 2**31:
        raise ValueError(_local_text('forge.number'))
    return value


def _branch(ref):
    if (not isinstance(ref, str) or not ref or ref.startswith(("-", "/")) or ref.endswith(("/", "."))
            or any(x in ref for x in ("..", "//", "@{")) or ref == "@"
            or any(c.startswith(".") or c.endswith(".lock") for c in ref.split("/"))
            or re.search(r"[\x00-\x20\x7f~^:?*\[\\]", ref)):
        raise ValueError(_local_text('forge.branch'))
    return ref


def _default_branch(item):
    # A missing/invisible ref alone cannot prove the repository is empty.
    ref = item["defaultBranchRef"]
    if type(item["isEmpty"]) is not bool or item["isEmpty"] != (ref is None):
        raise ValueError(_local_text('forge.default_branch'))
    return "" if ref is None else _branch(ref["name"])


def _sha(value):
    if not isinstance(value, str) or not _SHA.fullmatch(value):
        raise ValueError(_local_text('forge.sha'))
    return value


def _graph_error(error):
    if not isinstance(error, dict):
        return None
    extensions = error.get("extensions")
    kind = error.get("type")
    if kind is None and isinstance(extensions, dict):
        kind = extensions.get("code")
    return _GRAPH_CODES.get(kind) if isinstance(kind, str) else None


def _graph(slug, query, **variables):
    owner, name = _slug(slug).split("/")
    variables.update(owner=owner, name=name)
    data = _request("/graphql", "POST", dict(query=query, variables=variables))
    if not isinstance(data, dict) or not isinstance(data.get("errors", []), list):
        raise ValueError(_INVALID)
    if data.get("errors"):
        # Partial data must not authorize actions. Never echo server payloads.
        if _QUEUE in query and all(_queue_denied(e) for e in data["errors"]):
            raise _NoQueueAccess(_FORBIDDEN)
        codes = {_graph_error(e) for e in data["errors"]}
        if len(codes) == 1 and None not in codes:
            raise _problem(codes.pop())
        raise ValueError(_INVALID)
    try:
        viewer = data["data"]["viewer"]["login"]
        item = data["data"]["repository"]
        if item is None:
            raise _problem("not-found")
        if (not isinstance(viewer, str) or not viewer.strip()
                or type(item["databaseId"]) is not int or item["databaseId"] <= 0):
            raise ValueError(_INVALID)
        if _slug(item["nameWithOwner"]).lower() != slug.lower():
            raise _problem("renamed")
        return item, viewer
    except (KeyError, TypeError, AttributeError):
        raise ValueError(_INVALID) from None


_ACCESS = """
query ProjectRepositoryAccess($owner:String!, $name:String!) {
  viewer { login }
  repository(owner:$owner, name:$name) {
    databaseId nameWithOwner isArchived isEmpty viewerPermission defaultBranchRef { name }
  }
}
"""


def access(old):
    """Compare one live repository metadata read to its original association."""
    try:
        item, viewer = _graph(old["slug"], _ACCESS)
        if item["databaseId"] != old["id"]:
            return "replaced"
        if viewer != old["viewer"]:
            return "account"
        role = item["viewerPermission"]
        if (role not in ("READ", "TRIAGE", "WRITE", "MAINTAIN", "ADMIN")
                or type(item["isArchived"]) is not bool):
            return "unknown"
        branch = _default_branch(item)
        if item["isArchived"]:
            return "archived"
        if not branch:
            return "empty"
        return "readonly" if role in ("READ", "TRIAGE") else "ok"
    except ValueError as exc:
        code = getattr(exc, "github_code", None)
        return code if code in _PROBLEMS else "unknown"
    except (KeyError, TypeError):
        return "unknown"


_REPO = """
query ProjectRepository($owner:String!, $name:String!) {
  viewer { login }
  repository(owner:$owner, name:$name) {
    databaseId nameWithOwner isPrivate isArchived isEmpty viewerPermission defaultBranchRef { name }
    mergeCommitAllowed squashMergeAllowed rebaseMergeAllowed
  }
}
"""


def repo(slug):
    item, viewer = _graph(slug, _REPO)
    try:
        branch = _default_branch(item)
        methods = [method for method, field in (("squash", "squashMergeAllowed"),
                                                ("merge", "mergeCommitAllowed"),
                                                ("rebase", "rebaseMergeAllowed")) if item[field] is True]
        result = dict(slug=item["nameWithOwner"], id=item["databaseId"], viewer=viewer,
                      defaultBranch=branch, private=item["isPrivate"] is not False,
                      archived=item["isArchived"] is not False,
                      push=item["viewerPermission"] in ("ADMIN", "MAINTAIN", "WRITE"), methods=methods)
        if not branch:
            result["empty"] = True
        return result
    except (KeyError, TypeError):
        raise ValueError(_INVALID) from None


def _pulls(slug):
    return "/repos/" + _slug(slug) + "/pulls"


def _identity(value, slug, head, base):
    return all(value[k]["ref"] == branch and value[k]["repo"]["full_name"].lower() == slug.lower()
               for k, branch in (("head", head), ("base", base)))


def find(slug, head, base):
    path = _pulls(slug)
    query = urlencode(dict(state="open", head=slug.split("/")[0] + ":" + _branch(head),
                           base=_branch(base), per_page=100))
    values = _request(path + "?" + query)
    if not isinstance(values, list) or len(values) >= 100:
        raise ValueError(_INVALID)
    try:
        matches = [_number(v["number"]) for v in values if v["state"] == "open" and _identity(v, slug, head, base)]
        if len(matches) > 1:
            raise ValueError(_local_text('forge.find'))
        return matches[0] if matches else None
    except (KeyError, TypeError, AttributeError):
        raise ValueError(_INVALID) from None


def create(slug, head, base, title, body, draft):
    if not isinstance(title, str) or not title.strip() or not isinstance(body, str) or type(draft) is not bool:
        raise ValueError(_local_text('forge.create'))
    if _branch(head) == _branch(base):
        raise ValueError(_local_text('forge.create_2'))
    value = _request(_pulls(slug), "POST", dict(head=head, base=base, title=title, body=body, draft=draft))
    try:
        if _identity(value, slug, head, base) and value["state"] == "open":
            return _number(value["number"])
    except (KeyError, TypeError, AttributeError, ValueError):
        pass
    raise Unknown(_VERIFY)


def diff(slug, number):
    return _request(f"{_pulls(slug)}/{_number(number)}", accept=_DIFF)


def review(slug, number, sha, event, body):
    expected = {"COMMENT": "COMMENTED", "REQUEST_CHANGES": "CHANGES_REQUESTED", "APPROVE": "APPROVED"}
    if (not isinstance(event, str) or event not in expected or not isinstance(body, str)
            or (event != "APPROVE" and not body.strip())):
        raise ValueError(_local_text('forge.review'))
    value = _request(f"{_pulls(slug)}/{_number(number)}/reviews", "POST",
                     dict(commit_id=_sha(sha), event=event, body=body))
    if (not isinstance(value, dict) or not value.get("id") or value.get("commit_id") != sha
            or str(value.get("state")).upper() != expected[event]):
        raise Unknown(_VERIFY)


def merge(slug, number, sha, method):
    if method not in ("merge", "rebase", "squash"):
        raise ValueError(_local_text('forge.merge'))
    value = _request(f"{_pulls(slug)}/{_number(number)}/merge", "PUT",
                     dict(sha=_sha(sha), merge_method=method))
    if (not isinstance(value, dict) or value.get("merged") is not True
            or not _SHA.fullmatch(str(value.get("sha")))):
        raise Unknown(_VERIFY)
    return dict(merged=True, sha=value["sha"])


# Read the tip and its checks together. A single oversized connection or a
# stale commit is *not* evidence of a green PR. No remote links are followed.
_STATUS = """
query ProjectPull($owner:String!, $name:String!, $number:Int!) {
  viewer { login }
  repository(owner:$owner, name:$name) {
    databaseId nameWithOwner
    pullRequest(number:$number) {
      number title state isDraft baseRefName baseRefOid headRefName headRefOid
      author { login } headRepository { nameWithOwner databaseId }
      isInMergeQueue isMergeQueueEnabled autoMergeRequest { enabledAt }
      reviewDecision mergeable mergeStateStatus additions deletions
      commits(last:1) {
        nodes { commit { oid statusCheckRollup {
          state contexts(first:100) {
            pageInfo { hasNextPage }
            nodes {
              __typename
              ... on CheckRun { id name status conclusion summary }
              ... on StatusContext { id context state description }
            }
          }
        } } }
      }
      latestOpinionatedReviews(first:50) {
        pageInfo { hasNextPage }
        nodes { ...Review }
      }
      reviews(first:50, states:[COMMENTED]) {
        pageInfo { hasNextPage }
        nodes { ...Review }
      }
      reviewThreads(first:50) {
        pageInfo { hasNextPage }
        nodes {
          path isResolved isOutdated
          comments(first:10) {
            pageInfo { hasNextPage }
            nodes { id author { login } authorAssociation body commit { oid } }
          }
        }
      }
    }
  }
}
fragment Review on PullRequestReview {
  id author { login } authorAssociation state body commit { oid }
}
"""


def _author(item):
    return (item.get("author") or {}).get("login") or ""


def _check(item):
    kind = item["__typename"]
    if kind == "CheckRun":
        name, text = item["name"], item["summary"]
        status = item["conclusion"] if item["status"] == "COMPLETED" else item["status"]
    elif kind == "StatusContext":
        name, text, status = item["context"], item["description"], item["state"]
    else:
        raise ValueError(_INVALID)
    return dict(id=item["id"], name=name[:200], state=check_state(status), detail=(text or "")[:1200])


def check_state(status):
    """Normalize one check run or commit status without retaining its output."""
    if status == "SUCCESS":
        state = "success"
    elif status in ("NEUTRAL", "SKIPPED"):
        state = "neutral"
    elif status in ("EXPECTED", "PENDING", "REQUESTED", "WAITING", "QUEUED", "IN_PROGRESS"):
        state = "pending"
    elif status in ("ACTION_REQUIRED", "CANCELLED", "ERROR", "FAILURE", "STARTUP_FAILURE", "TIMED_OUT", "STALE"):
        state = "failure"
    else:
        state = "unknown"
    return state


def _feedback(item):
    return dict(id=item["id"], author=_author(item), association=item["authorAssociation"],
                body=(item["body"] or "")[:2400], sha=(item.get("commit") or {}).get("oid", ""))


def _status(item, viewer, number):
    pr = item["pullRequest"]
    if pr is None:
        raise _problem("not-found")
    if pr["number"] != number or pr["state"] not in ("OPEN", "CLOSED", "MERGED"):
        raise ValueError(_INVALID)
    head = pr["headRepository"] or {}
    head_slug = _slug(head["nameWithOwner"]) if head else ""
    tip = _sha(pr["headRefOid"])
    complete = bool(head_slug and type(head.get("databaseId")) is int and _author(pr))

    def nodes(connection):
        nonlocal complete
        if not connection or not isinstance(connection.get("nodes"), list):
            complete = False
            return []
        if connection["pageInfo"]["hasNextPage"] is not False or None in connection["nodes"]:
            complete = False
        return [n for n in connection["nodes"] if n is not None]

    checks, reviews, comments = [], [], []
    commit = pr["commits"]["nodes"][0]["commit"]
    if commit["oid"] != tip:
        complete = False
    elif commit["statusCheckRollup"] is not None:
        rollup = commit["statusCheckRollup"]
        checks = [_check(c) for c in nodes(rollup["contexts"])]
        # Also respect the rollup if GitHub reports a required status that
        # has not yet posted its individual context on this commit.
        state = rollup["state"]
        if state != "SUCCESS":
            overall = _check(dict(id="rollup", context="GitHub", __typename="StatusContext",
                                  description="", state=state))
            if not any(c["state"] == overall["state"] for c in checks):
                checks.append(overall)
        if any(c["state"] == "unknown" for c in checks):
            complete = False
    for key in ("latestOpinionatedReviews", "reviews"):
        for opinion in nodes(pr[key]):
            if opinion["state"] in ("CHANGES_REQUESTED", "APPROVED", "COMMENTED"):
                reviews.append(dict(_feedback(opinion), state=opinion["state"]))
    for thread in nodes(pr["reviewThreads"]):
        if thread["isResolved"] or thread["isOutdated"]:
            continue
        for comment in nodes(thread["comments"]):
            comments.append(dict(_feedback(comment), path=thread["path"][:500]))
    decision = pr["reviewDecision"] or ""
    if not decision and any(r["state"] == "CHANGES_REQUESTED" for r in reviews):
        decision = "CHANGES_REQUESTED"
    if decision not in ("APPROVED", "CHANGES_REQUESTED", "REVIEW_REQUIRED", ""):
        decision, complete = "UNKNOWN", False
    mergeable = {"MERGEABLE": True, "CONFLICTING": False}.get(pr["mergeable"])
    queue_known = (type(pr.get("isInMergeQueue")) is bool and type(pr.get("isMergeQueueEnabled")) is bool
                   and "autoMergeRequest" in pr)
    auto_merge = pr.get("autoMergeRequest") is not None
    landing = pr.get("isInMergeQueue") or (auto_merge and decision == "APPROVED")
    return dict(number=number, title=pr["title"][:300],
                url=f"https://github.com/{item['nameWithOwner']}/pull/{number}",
                state=pr["state"].lower(), draft=pr["isDraft"], author=_author(pr), viewer=viewer,
                base=_branch(pr["baseRefName"]), baseSha=_sha(pr["baseRefOid"]), head=_branch(pr["headRefName"]),
                sha=tip, headSlug=head_slug, repoId=item["databaseId"], headRepoId=head.get("databaseId"),
                checks=checks, reviews=reviews, comments=comments, reviewDecision=decision,
                autoMerge=auto_merge, landing=bool(landing), queueEnabled=bool(pr.get("isMergeQueueEnabled")),
                queueKnown=queue_known, mergeable=mergeable, mergeState=pr["mergeStateStatus"],
                complete=complete and queue_known,
                additions=pr["additions"], deletions=pr["deletions"])


def status(slug, number):
    try:
        item, viewer = _graph(slug, _STATUS, number=_number(number))
    except _NoQueueAccess:
        # Non-null queue fields may null the whole pullRequest on permission
        # failure. Limit this fallback to that exact GraphQL field denial.
        item, viewer = _graph(slug, _STATUS.replace(_QUEUE, ""), number=number)
    try:
        return _status(item, viewer, number)
    except (KeyError, TypeError, AttributeError, IndexError):
        raise ValueError(_INVALID) from None
