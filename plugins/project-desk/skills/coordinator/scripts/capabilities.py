"""Explicit, ephemeral local runtime inspection. Never start or resume a thread."""
from desk_catalog import combine, native as _local_text
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import signal
import sqlite3
import subprocess
import threading

import diagnostics
import forge
import gitdesk
import ledger
import threads

_TIMEOUT = 4
_FAILURES = (ValueError, KeyError, IndexError, AttributeError, TypeError, OSError,
             sqlite3.Error, EOFError, StopIteration, RuntimeError, subprocess.SubprocessError)
_UNKNOWN = ("unknown", _local_text('capabilities.labels'), _local_text('capabilities.labels_2'), _local_text('capabilities.labels_3'))
_DENIED = ("warn", _local_text('capabilities.labels_4'), _local_text('capabilities.labels_5'), _local_text('capabilities.labels_6'))
_VERSION = re.compile(r"(?<![\d.])\d{1,4}\.\d{1,4}\.\d{1,5}(?![\d.])")


def _account(data):
    account = data["account"]
    if isinstance(account, dict) and account.get("type"):
        return "ok", _local_text('capabilities.account'), _local_text('capabilities.account_2'), ""
    if account is None and data["requiresOpenaiAuth"] is True:
        return "warn", _local_text('capabilities.account_3'), _local_text('capabilities.account_4'), _local_text('capabilities.account_5')
    if account is None and data["requiresOpenaiAuth"] is False:
        return "ok", _local_text('capabilities.account_6'), _local_text('capabilities.account_7'), ""
    return _UNKNOWN


def _policy(data):
    policy = data["requirements"]
    if policy is None:
        return "ok", _local_text('capabilities.policy_3'), _local_text('capabilities.policy_4'), ""
    if not isinstance(policy, dict):
        return _UNKNOWN
    parts = []
    for key, name in (("allowedSandboxModes", _local_text('capabilities.policy_5')), ("allowedApprovalPolicies", _local_text('capabilities.policy_6'))):
        values = policy.get(key)
        if isinstance(values, list):
            parts.append(_local_text('capabilities.policy_10').format(name, len(values)))
    if isinstance(policy.get("featureRequirements"), dict):
        parts.append(_local_text('capabilities.policy_7').format(len(policy['featureRequirements'])))
    if policy.get("network") is not None:
        parts.append(_local_text('capabilities.policy_8'))
    text = combine(*parts, separator=", ") or _local_text('capabilities.policy')
    return "ok", _local_text('capabilities.policy_2'), combine(text, _local_text('capabilities.policy_9')), ""


def _discover(data, key):
    rows = data["data"]
    if not isinstance(rows, list) or len(rows) != 1 or rows[0]["cwd"] != str(Path.cwd()):
        return _UNKNOWN
    row = rows[0]
    entries, errors = row[key], row["errors"]
    if not isinstance(entries, list) or not isinstance(errors, list):
        return _UNKNOWN
    if key == "skills":
        if any(type(s.get("enabled")) is not bool for s in entries):
            return _UNKNOWN
        enabled = sum(s["enabled"] for s in entries)
        plugins = len({s.get("pluginId") for s in entries if s.get("pluginId")})
        text = _local_text('capabilities.discover').format(len(entries), enabled, plugins)
    else:
        text = _local_text('capabilities.discover_2').format(len(entries))
    if errors or row.get("warnings"):
        return "warn", _local_text('capabilities.discover_4'), text, _local_text('capabilities.discover_5')
    if key == "hooks":
        # Only report this plugin's notification pair. Other plugins, command lines,
        # trust hashes and paths must never be included in the diagnostic report.
        events = {"permissionRequest", "preModelRequest"}
        notices = [h for h in entries if isinstance(h, dict)
                   and h.get("pluginId") == "project-desk@desk-local"
                   and h.get("eventName") in events]
        if notices:
            ready = {h["eventName"] for h in notices
                     if h.get("enabled") is True and h.get("trustStatus") == "trusted"}
            if ready != events:
                return ("warn", _local_text('capabilities.discover_7'), _local_text('capabilities.discover_8'),
                        _local_text('capabilities.discover_9'))
            text = combine(text, _local_text('capabilities.discover_6'))
    return "ok", _local_text('capabilities.discover_3'), text, ""


def _tools(data):
    apps = data["apps"]
    if not isinstance(apps, list) or any(type(a.get("enabled")) is not bool or
            type(a.get("callable")) is not bool or a["callable"] and not a["enabled"] for a in apps):
        return _UNKNOWN
    enabled = sum(a["enabled"] for a in apps)
    callable_count = sum(a["callable"] for a in apps)
    text = _local_text('capabilities.tools').format(len(apps), enabled)
    return "ok", _local_text('capabilities.tools_2').format(callable_count), text, ""


def _binary():
    path = Path(shutil.which("codex") or threads.MAC_CLI)
    root = Path.cwd()
    if not path.is_absolute() or root in path.parents or root in path.resolve().parents:
        return None
    return path if path.is_file() and os.access(path, os.X_OK) else None


def _runtime():
    cwd = str(Path.cwd())
    requests = [
        ("account", "account/read", dict(refreshToken=False), _account),
        ("policy", "configRequirements/read", {}, _policy),
        ("skills", "skills/list", dict(cwds=[cwd], forceReload=True), lambda d: _discover(d, "skills")),
        ("hooks", "hooks/list", dict(cwds=[cwd]), lambda d: _discover(d, "hooks")),
        ("tools", "app/installed", dict(forceRefresh=False), _tools),
    ]
    result = {}
    try:
        binary = _binary()
        if not binary:
            result["cli"] = ("error", _local_text('capabilities.runtime_4'), _local_text('capabilities.runtime_5'), _local_text('capabilities.runtime_6'))
            return result
        result["cli"] = ("warn", _local_text('capabilities.runtime'), _local_text('capabilities.runtime_2'), _local_text('capabilities.runtime_3'))
        with subprocess.Popen([str(binary), "app-server", "--stdio"], env=threads.client_env(),
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              start_new_session=True) as child:
            # Limit the entire probe, including startup and malformed, silent peers.
            def expire():
                try:
                    os.killpg(child.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass

            watchdog = threading.Timer(_TIMEOUT, expire)
            watchdog.start()
            try:
                answers = threads._responses(child)

                def call(method, params, seq=None):
                    message = dict(method=method, params=params)
                    if seq is not None:
                        message["id"] = seq
                    child.stdin.write((json.dumps(message) + "\n").encode())
                    child.stdin.flush()
                    if seq is not None:
                        reply = next(answers)
                        if reply["id"] != seq:
                            raise ValueError
                        return reply

                init = call("initialize", dict(clientInfo=dict(name="project_desk", title="Project Desk",
                            version="0.50.0"), capabilities=dict(experimentalApi=True)), 1)
                if "error" in init:
                    return result
                agent = init["result"]["userAgent"]
                version = _VERSION.search(agent)
                call("initialized", {})
                label = "Codex " + version.group() if version else "Codex"
                result["cli"] = ("ok", _local_text('capabilities.runtime_7'), combine(label, _local_text('capabilities.runtime_8')), "")
                for seq, (key, method, params, summarize) in enumerate(requests, 2):
                    reply = call(method, params, seq)
                    try:
                        if "error" in reply:
                            if reply["error"].get("code") in (401, 403):
                                result[key] = _DENIED
                        else:
                            result[key] = summarize(reply["result"])
                    except _FAILURES:
                        result[key] = _UNKNOWN
            finally:
                watchdog.cancel()
                watchdog.join()
                if child.poll() is None:
                    child.terminate()
                    try:
                        child.wait(timeout=0.3)
                    except subprocess.TimeoutExpired:
                        expire()
    except _FAILURES:
        pass
    return result


def _directory(db):
    if not os.access(".", os.R_OK | os.X_OK):
        return _DENIED
    text = _local_text('capabilities.directory')
    return "ok", _local_text('capabilities.directory_2'), text, ""


def _rules(db):
    version = 0
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_rules'").fetchone():
        version = int(db.execute("SELECT coalesce(max(version),0) FROM desk_rules").fetchone()[0])
    memory = False
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_memory'").fetchone():
        memory = db.execute("SELECT enabled FROM desk_memory WHERE id=1").fetchone()[0] == 1
    file = Path("AGENTS.md")
    available = not file.is_symlink() and file.is_file() and os.access(file, os.R_OK)
    text = combine(_local_text('capabilities.rules') if available else _local_text('capabilities.rules_2'),
                   _local_text('capabilities.rules_3') if memory else _local_text('capabilities.rules_4'))
    return "ok", _local_text('capabilities.rules_5').format(version) if version else _local_text('capabilities.rules_6'), combine(text, _local_text('capabilities.rules_7')), ""


def _git(db):
    try:
        run = subprocess.run(["/usr/bin/git", "--version"], env=dict(PATH="/usr/bin:/bin", LC_ALL="C",
                             GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null"), timeout=1,
                             stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True)
    except (OSError, subprocess.SubprocessError):
        return "warn", _local_text('capabilities.git_5'), _local_text('capabilities.git_6'), _local_text('capabilities.git_7')
    version = _VERSION.search(run.stdout.decode("ascii", "replace"))
    if not version:
        return _UNKNOWN
    marker = Path(".git")
    source = _local_text('capabilities.git')
    if not marker.is_symlink() and (marker.is_dir() or marker.is_file()):
        source = _local_text('capabilities.git_2')
    elif marker.is_symlink():
        source = _local_text('capabilities.git_4')
    count = len(gitdesk.read(db)["items"])
    return "ok", "Git " + version.group(), _local_text('capabilities.git_3').format(source, count), ""


def _github(db):
    repos = gitdesk.read(db)["repos"]
    count = len(repos)
    text = _local_text('capabilities.github').format(count)
    if forge.auth_status()["available"]:
        return "ok", _local_text('capabilities.github_4'), combine(text, _local_text('capabilities.github_8')), ""
    if any(r.get("source")=="codex-github" for r in repos):
        return "warn", _local_text('capabilities.github_5'), combine(text, _local_text('capabilities.github_9')), _local_text('capabilities.github_6')
    return "warn", _local_text('capabilities.github_2'), combine(text, _local_text('capabilities.github_7')), _local_text('capabilities.github_3')


def inspect_runtime(db, server):
    """Read-only. Caller also checks the panel's editor credential."""
    diagnostics._scope(db)
    ledger.require_lead(db)
    if server.owner != ledger.actor():
        raise ValueError(_local_text('capabilities.inspect_runtime_2'))
    checks = []

    def append(key, title, item):
        level, status, detail, advice = item
        checks.append(dict(id=key, title=title, level=level, status=status, detail=detail, advice=advice))

    native = _runtime()
    for key, title in (("cli", "Codex CLI"), ("account", _local_text('capabilities.inspect_runtime_3')), ("policy", _local_text('capabilities.inspect_runtime_4')),
                       ("skills", _local_text('capabilities.inspect_runtime_5')), ("hooks", _local_text('capabilities.inspect_runtime_6')), ("tools", _local_text('capabilities.inspect_runtime_7'))):
        append(key, title, native.get(key, _UNKNOWN))
    for key, title, check in (("directory", _local_text('capabilities.inspect_runtime_8'), _directory), ("rules", _local_text('capabilities.inspect_runtime_9'), _rules),
                              ("git", "Git", _git), ("github", "GitHub", _github)):
        try:
            item = check(db)
        except _FAILURES:
            item = _UNKNOWN
        append(key, title, item)
    utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    lines = [_local_text('capabilities.inspect_runtime').format(utc)]
    for row in checks:
        lines.append(f"{row['title']} · {row['status']}  {row['detail']}")
        if row["advice"]:
            lines.append("  " + row["advice"])
    return dict(utc=utc, checks=checks, report="\n".join(lines))

