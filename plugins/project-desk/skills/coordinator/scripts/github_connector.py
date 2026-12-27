"""Read repository metadata with the user's connected GitHub app.

Use only fixed read tools. The temporary Codex session never starts a turn.
Connector metadata is not a Git credential or authorization to push.
"""
from desk_catalog import native as _local_text
from contextlib import closing
import json
from pathlib import Path
import re

import channel
import forge
import gitdesk
import threads

SOURCE = "codex-github"
_READS = {"github.get_profile", "github.get_repo", "github.search_branches", "github.fetch_commit",
          "github.get_commit_combined_status", "github.fetch_commit_workflow_runs",
          "github.search_prs", "github.get_pr_info", "github.list_pull_request_reviews"}
_UNAVAILABLE = _local_text('github_connector.labels')


def _session(pipe):
    cwd = str(Path.cwd())
    result = pipe.call("thread/start", dict(cwd=cwd, ephemeral=True, sandbox="read-only",
                       config=dict(project_doc_max_bytes=0, features=dict(hooks=False))))
    thread = result["thread"]
    if (not threads.THREAD_ID.fullmatch(thread["id"]) or thread["ephemeral"] is not True
            or thread.get("attachedToThreadId") or thread.get("archived")
            or thread["cwd"] != cwd or result["cwd"] != cwd or thread["status"]["type"] != "idle"
            or result["sandbox"]["type"] != "readOnly" or result["sandbox"].get("networkAccess")):
        raise ValueError
    params = dict(threadId=thread["id"], detail="toolsAndAuthOnly", limit=100)
    for _ in range(8):
        page = pipe.call("mcpServerStatus/list", params)
        for server in page["data"]:
            if server["name"] == "codex_apps":
                return thread["id"], server["tools"]
        if not page.get("nextCursor"):
            break
        params["cursor"] = page["nextCursor"]
    raise ValueError


def _read(pipe, session, tool, **arguments):
    tid, tools = session
    if tool not in _READS or tools[tool]["_meta"]["connector_name"].lower() != "github":
        raise ValueError
    result = pipe.call("mcpServer/tool/call", dict(threadId=tid, server="codex_apps",
                                                tool=tool, arguments=arguments))
    if result.get("isError", False) is not False:
        # Do not expose provider responses, even in the local panel's error text.
        if result["isError"] is not True or len(result.get("content", [])) != 1:
            raise ValueError
        for part in result.get("content", []):
            if part.get("type") != "text":
                raise ValueError
            match = re.fullmatch(r"GitHub API error (\d{3}): (.*)", part.get("text", ""), re.S)
            if not match:
                continue
            code = int(match[1])
            if code == 409 and tool == "github.fetch_commit":
                body = json.loads(match[2])
                if body.get("message") == "Git Repository is empty." and str(body.get("status")) == "409":
                    return None
            if code in (401,403,404,408,429) or code >= 500:
                forge._fail(code)
        raise ValueError
    data = result["structuredContent"]
    if not isinstance(data, dict):
        raise ValueError
    return data


def _metadata(pipe, slug, session=None):
    session = session or _session(pipe)
    viewer = _read(pipe, session, "github.get_profile")["nickname"]
    data = _read(pipe, session, "github.get_repo", repository_full_name=slug)
    name = gitdesk.slug(data["repository_full_name"])
    if name.lower() != slug.lower():
        raise forge._problem("renamed")
    owner, repo_name = name.split("/")
    if (not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9-]{0,38}", viewer)
            or not re.fullmatch(r"[1-9]\d{0,18}", str(data["id"]))
            or data["owner"]["login"] != owner or data["name"] != repo_name
            or type(data["size"]) is not int or data["size"] < 0
            or type(data["archived"]) is not bool or data["permissions"]["pull"] is not True
            or data["visibility"] not in ("private","public","internal")):
        raise ValueError
    branch = forge._branch(data["default_branch"])
    role = data["permissions"].get("push")
    result = dict(source=SOURCE, slug=name, id=int(data["id"]), viewer=viewer,
                  private=data["visibility"]!="public", archived=data["archived"],
                  defaultBranch=branch, methods=[], push=False, roleWrite=role if type(role) is bool else None)
    # A nominal default branch and a zero size are both common for newly
    # initialized repositories. Require positive evidence before marking empty.
    if data.get("size") == 0:
        refs = _read(pipe, session, "github.search_branches", owner=owner, repo_name=repo_name,
                     query="", page_size=1)
        if not isinstance(refs["branches"], list):
            raise ValueError
        if refs["branches"]:
            forge._branch(refs["branches"][0]["branch"])
        elif refs.get("cursor"):
            raise ValueError
        else:
            head = _read(pipe, session, "github.fetch_commit", repo_full_name=name, commit_sha=branch)
            if head is None:
                result.update(empty=True, defaultBranch="")
            else:
                forge._sha(head["commit"]["sha"])
    return result


def repo(slug):
    name = gitdesk.slug(slug)
    try:
        with closing(channel.Pipe(lambda event: None, lambda: None)) as pipe:
            return _metadata(pipe, name)
    except (KeyError, AttributeError, TypeError, OSError, ValueError, RuntimeError) as exc:
        code = getattr(exc, "github_code", None)
        if code in forge._PROBLEMS:
            raise forge._problem(code) from None
        raise forge._problem("unavailable", _UNAVAILABLE) from None

