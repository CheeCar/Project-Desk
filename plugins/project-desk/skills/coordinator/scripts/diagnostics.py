"""Read-only checks. Only fixed strings, counts and observation times leave this module."""
from desk_catalog import native as _local_text
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
import sqlite3
import time
from typing import Optional

import gitdesk
import ledger
import live
import operations
import threads


_FAILURES = (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError,
             EOFError, StopIteration, sqlite3.Error)
_LABELS = {"ok": (_local_text('diagnostics.labels'), "Healthy"), "warn": (_local_text('diagnostics.labels_2'), "Needs attention"),
           "error": (_local_text('diagnostics.labels_3'), "Error"), "unknown": (_local_text('diagnostics.labels_4'), "Unverified")}
_CHECKS = {
    "root": (_local_text('diagnostics.labels_5'), "Project folder", _local_text('diagnostics.labels_6'), "Registered folder and database location"),
    "database": (_local_text('diagnostics.labels_7'), "Local board", _local_text('diagnostics.labels_8'), "Required tables, quick check and foreign keys"),
    "coordinator": (_local_text('diagnostics.labels_9'), "Coordinator", _local_text('diagnostics.labels_10'), "Registered chat, local service and project directory"),
    "threads": (_local_text('diagnostics.labels_11'), "Work threads", _local_text('diagnostics.labels_12'),
                "All registered workers, including archived threads and threads without tasks"),
    "runtime": (_local_text('diagnostics.labels_13'), "Running turns", _local_text('diagnostics.labels_14'), "Panel runs and a sample of native thread states"),
    "queue": (_local_text('diagnostics.labels_15'), "Desktop queue", _local_text('diagnostics.labels_16'), "Turns submitted by Overview only"),
    "approvals": (_local_text('diagnostics.labels_17'), "Approvals and questions", _local_text('diagnostics.labels_18'), "Live turns controlled by Overview only"),
    "messages": (_local_text('diagnostics.labels_19'), "Coordination", _local_text('diagnostics.labels_20'), "Message and reminder status for open tasks"),
    "schedule": (_local_text('diagnostics.labels_21'), "Schedules", _local_text('diagnostics.labels_22'), "Schedules owned by this Coordinator"),
    "quota": (_local_text('diagnostics.labels_23'), "Quota recovery", _local_text('diagnostics.labels_24'), "Pending retries in this project, without account quota checks"),
    "scheduler": (_local_text('diagnostics.labels_25'), "Background service", _local_text('diagnostics.labels_26'), "Local scheduler and last check"),
    "github": (_local_text('diagnostics.labels_27'), "GitHub recovery", _local_text('diagnostics.labels_28'), "Local task records only. GitHub was not queried."),
    "cloud": (_local_text('diagnostics.labels_29'), "Cloud snapshot", _local_text('diagnostics.labels_30'), "Saved counts and timestamp only. Cloud permissions were not checked."),
}
_SAMPLE_LIMIT = 24
_BUDGET = 5


def _utc():
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _result(checks):
    utc = _utc()

    def report(language):
        title = (_local_text('diagnostics.report'), "Project diagnostics")[language]
        lines = [f"Project Desk · {title} · {utc} UTC"]
        for row in checks:
            text = row["en"] if language else row
            lines.append(f"[{_LABELS[row['level']][language]}] {text['title']} · {row['utc']} UTC")
            lines.extend(("  " + text["scope"], "  " + text["detail"]))
            if text["advice"]:
                lines.append("  " + text["advice"])
        return "\n".join(lines)

    return dict(checks=checks, utc=utc, report=report(0), reportEn=report(1))


def _scope(db):
    ledger.check_root(db)
    main = db.execute("PRAGMA database_list").fetchone()
    if (not main or Path(main[2]) != ledger.DB.absolute() or ledger.FOLDER.is_symlink()
            or ledger.DB.is_symlink() or not ledger.DB.is_file() or ledger.DB.stat().st_nlink != 1):
        raise ValueError


@dataclass
class _Observation:
    # Never serialize this object. It contains native identifiers.
    active: Optional[set] = None
    archived: set = field(default_factory=set)
    busy: set = field(default_factory=set)
    sampled: int = 0
    verified: int = 0
    timed_out: bool = False


def _native(owner, linked):
    """Use one connection. Do not resume, enumerate turns or fetch queued text."""
    result = _Observation()
    deadline = time.monotonic() + _BUDGET

    def check_time():
        if time.monotonic() >= deadline:
            raise TimeoutError

    def bounded(method, params, number):
        check_time()
        reply = send(method, params, number)
        check_time()
        return reply

    try:
        with threads.connection(experimental=True) as send:
            try:
                directory = threads._list(bounded, Path.cwd(), owner=owner)
                result.active = set(directory)
                if owner not in result.active:
                    return result
                if linked - result.active:
                    try:
                        archived = threads._list(bounded, Path.cwd(), archived=True, owner=owner)
                        if archived.account_project != directory.account_project:
                            return _Observation()
                        result.archived = set(archived)
                        conflict = result.active & result.archived
                        result.active -= conflict
                        result.archived -= conflict
                        if owner not in result.active:
                            return result
                    except (TimeoutError, threads.MissingCoordinator):
                        raise
                    except _FAILURES:
                        pass
                for index, tid in enumerate(sorted(linked & result.active)[:_SAMPLE_LIMIT]):
                    check_time()
                    result.sampled += 1
                    try:
                        info = send("thread/read", dict(threadId=tid, includeTurns=False), 500 + index)["thread"]
                        check_time()
                        live.check_identity(info, tid, directory.account_project)
                        status = info["status"]["type"]
                        if status not in ("idle", "notLoaded", "active"):
                            continue
                        if status == "active" or info.get("canAcceptDirectInput") is False:
                            result.busy.add(tid)
                        result.verified += 1
                    except TimeoutError:
                        raise
                    except _FAILURES:
                        continue
            except TimeoutError:
                # threads.connection normalizes OSError subclasses on exit.
                result.timed_out = True
            except threads.MissingCoordinator:
                result.active = set()
    except _FAILURES as exc:
        result.timed_out = isinstance(exc, TimeoutError) or isinstance(exc.__cause__, TimeoutError)
    return result


def _messages(db):
    pending, uncertain, historical = db.execute("""
        WITH inbox AS (
            SELECT m.state, m.reminder, (t.archived=0 AND t.state!='done') AS current
            FROM desk_messages m JOIN tasks t ON m.task=t.id)
        SELECT count(*) FILTER (WHERE current AND state IN ('pending','read')),
               count(*) FILTER (WHERE current AND reminder='unknown'),
               count(*) FILTER (WHERE NOT current AND (state IN ('pending','read') OR reminder='unknown'))
        FROM inbox""").fetchone()
    primary = _local_text('diagnostics.messages').format(pending, uncertain)
    en = f"Pending messages {pending} · Unconfirmed reminders {uncertain}."
    if historical:
        primary += _local_text('diagnostics.messages_2').format(historical)
        en += f" Excluded {historical} records from completed or archived tasks."
    return ("warn" if pending or uncertain else "ok", (primary, en),
            (_local_text('diagnostics.messages_3'),
             "Check the recipient and original chat in Coordination before sending a reminder."))


def _schedules(db, owner):
    counts = dict(db.execute("""SELECT state,count(*) FROM desk_schedules
        WHERE owner=? GROUP BY state""", (owner,)))
    scheduled = counts.get("scheduled", 0) + counts.get("pending", 0)
    running, paused = counts.get("running", 0), counts.get("paused", 0)
    blocked, uncertain = counts.get("blocked", 0), counts.get("uncertain", 0)
    return ("warn" if blocked or uncertain else "ok",
            (_local_text('diagnostics.schedules').format(scheduled, running, paused, blocked, uncertain),
             f"Scheduled {scheduled} · Running {running} · Paused {paused} · Blocked {blocked} · Unconfirmed {uncertain}."),
            (_local_text('diagnostics.schedules_2'),
             "Check the last run, original thread and dependencies in Schedules before dispatching again."))


def _quota(db, owner):
    counts = dict(db.execute("""SELECT retry,count(*) FROM desk_activity WHERE owner=?
        AND retry IN ('waiting','manual','requested','dispatch') GROUP BY retry""",
                             (operations.identity(owner),)))
    manual = counts.get("manual", 0)
    waiting = sum(counts.values()) - manual
    return ("warn" if counts else "ok",
            (_local_text('diagnostics.quota').format(waiting, manual),
             f"Waiting for quota checks {waiting} · Awaiting confirmation {manual}."),
            (_local_text('diagnostics.quota_2'),
             "Check interrupted tasks in Runs and recovery, then check account limits under Usage."))


def _scheduler(server):
    scheduler = server.scheduler
    if scheduler.stop_event.is_set() or not scheduler.thread.is_alive():
        return ("error", (_local_text('diagnostics.scheduler_2'), "The local service has stopped or is shutting down."),
                (_local_text('diagnostics.scheduler_3'), "Reopen Overview from the original Coordinator and check run history."))
    if scheduler.error:
        return ("warn", (_local_text('diagnostics.scheduler_4'), "The last background check did not finish."),
                (_local_text('diagnostics.scheduler_5'),
                 "Check again after refreshing. If the issue persists, review active turns before restarting the service."))
    return "ok", (_local_text('diagnostics.scheduler'), "The local scheduler is online.")


def _github(db, owner):
    data = gitdesk.read(db)
    access = receipts = 0
    for item in data["items"]:
        if item["busy"] or not (item.get("attempt") or item.get("accessIssue")):
            continue
        try:
            gitdesk.ensure_bound(db, owner, item)
        except ValueError:
            continue
        kind = gitdesk.recovery_kind(data, item)
        access += kind == "repo-access"
        receipts += kind == "git-receipt"
    return ("warn" if access or receipts else "ok",
            (_local_text('diagnostics.github').format(access, receipts),
             f"Access checks pending {access} · Unverified writes {receipts}."),
            (_local_text('diagnostics.github_2'),
             "Check original writes in the project inbox, then review repository access and the PR. Avoid duplicate submissions."))


def _cloud(db):
    import environment
    cloud, state = environment.cloud_snapshot(ledger.meta(db, "cloud-status"))
    if not cloud:
        return ("unknown", (_local_text('diagnostics.cloud_3'), "The snapshot or timestamp is invalid."),
                (_local_text('diagnostics.cloud_4'), "Ask the Coordinator to check the cloud list again."))
    total, runnable, linked, utc = (cloud[k] for k in ("total","runnable","linked","utc"))
    return ("unknown" if state == "stale" else "ok",
            (_local_text('diagnostics.cloud').format(utc, total, runnable, linked),
             f"{utc} UTC · Total {total} · Runnable {runnable} · Linked to repositories {linked}."),
            (_local_text('diagnostics.cloud_2'),
             "The snapshot is at least 24 hours old. Verify again before relying on cloud availability."))


def inspect_project(db, server):
    """No write transaction, background triggers, message bodies or diagnostic files."""
    checks = []

    def add(key, level, detail, advice=("", "")):
        primary, en, scope, scope_en = _CHECKS[key]
        if level == "ok":
            advice = ("", "")
        checks.append(dict(id=key, utc=_utc(), level=level, title=primary, scope=scope,
                           detail=detail[0], advice=advice[0],
                           en=dict(title=en, scope=scope_en, detail=detail[1], advice=advice[1])))

    def probe(key, read):
        try:
            add(key, *read())
        except _FAILURES:
            add(key, "unknown", (_local_text('diagnostics.probe'), "This status could not be read."),
                (_local_text('diagnostics.probe_2'), "Refresh and check again. If still unverified, check the local service."))

    try:
        _scope(db)
    except _FAILURES:
        add("root", "error", (_local_text('diagnostics.inspect_project_10'), "Could not verify the folder and board."),
            (_local_text('diagnostics.inspect_project_11'), "Open the existing board in its original folder without reinitializing it."))
        return _result(checks)
    add("root", "ok", (_local_text('diagnostics.inspect_project'), "The current folder matches the registered project."))
    try:
        if (db.execute("PRAGMA quick_check(1)").fetchone()[0] != "ok"
                or db.execute("PRAGMA foreign_key_check").fetchone() is not None):
            raise ValueError
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not {"project", "tasks", "task_links", "workers", "events", "attachments"} <= tables:
            raise ValueError
        linked = ledger.member_ids(db)
        owner = ledger.meta(db, "coordinator")
    except _FAILURES:
        add("database", "error", (_local_text('diagnostics.inspect_project_12'), "Database structure, integrity or link checks failed."),
            (_local_text('diagnostics.inspect_project_13'), "Stop writing, preserve the database and verify the backup before restoring."))
        return _result(checks)
    add("database", "ok", (_local_text('diagnostics.inspect_project_2'), "The database passed quick and foreign key checks."))
    try:
        if server.owner != owner or ledger.actor() != owner or owner in linked:
            raise ValueError
    except _FAILURES:
        add("coordinator", "error", (_local_text('diagnostics.inspect_project_14'), "The service does not match the registered main chat."),
            (_local_text('diagnostics.inspect_project_15'), "Reopen Overview from this project’s original main chat."))
        return _result(checks)

    native = _native(owner, linked)
    verified_owner = native.active is not None and owner in native.active
    candidates = len(linked & native.active) if verified_owner else 0
    archived = len(linked & native.archived) if verified_owner else 0
    unresolved = len(linked) - candidates - archived
    total = len(linked)
    if not verified_owner:
        reason = (_local_text('diagnostics.inspect_project_3'), "The Codex directory check timed out.") if native.timed_out else (
            (_local_text('diagnostics.inspect_project_16'), "The Codex directory is unavailable.") if native.active is None else
            (_local_text('diagnostics.inspect_project_17'), "The Coordinator was not found in this project’s active chats."))
        add("coordinator", "unknown" if native.active is None else "error", reason,
            (_local_text('diagnostics.inspect_project_4'),
             "Check the project and main chat in Codex, verify the local CLI, then refresh."))
        add("threads", "unknown", (_local_text('diagnostics.inspect_project_5').format(total), f"Unverified work threads {total}."),
            (_local_text('diagnostics.inspect_project_6'), "Reconnect the Coordinator and verify thread ownership again."))
    else:
        add("coordinator", "ok", (_local_text('diagnostics.inspect_project_7'), "The main chat matches this project’s Codex directory."))
        add("threads", "warn" if unresolved else "ok",
            (_local_text('diagnostics.inspect_project_8').format(total, candidates, archived, unresolved),
             f"Registered {total} · Available {candidates} · Archived {archived} · Unverified {unresolved}."),
            (_local_text('diagnostics.inspect_project_9'),
             "Refresh Threads and check Archived. Unverified chats may still exist."))

    def runtime():
        running = [r for r in operations.active(db, owner) if r["state"] == "running"]
        registered = {r["worker"]: r["turn"] for r in running}
        managed = {}
        for tid in linked:
            run = server.chats.hub.active(tid)
            if run:
                managed[operations.identity(tid)] = run.turn
        external = sum(operations.identity(tid) not in registered for tid in native.busy)
        remaining = candidates - native.verified + unresolved
        uncertain = not verified_owner or remaining or native.timed_out
        mismatch = registered != managed or len(registered) != len(running)
        level = "warn" if mismatch or external else "unknown" if uncertain else "ok"
        primary = [_local_text('diagnostics.runtime').format(len(running), len(managed)),
              _local_text('diagnostics.runtime_2').format(native.sampled, candidates, native.verified)]
        en = [f"Board runs {len(running)} · Panel-controlled runs {len(managed)}.",
              f"Sampled {native.sampled} of {candidates} available threads. Verified {native.verified}."]
        if remaining:
            primary.append(_local_text('diagnostics.runtime_3').format(remaining))
            en.append(f"Unverified linked thread states {remaining}.")
        if native.timed_out:
            primary.append(_local_text('diagnostics.runtime_4'))
            en.append("The native check timed out.")
        if external:
            primary.append(_local_text('diagnostics.runtime_5').format(external))
            en.append(f"Native threads busy or unavailable for direct input {external}.")
        if mismatch:
            primary.append(_local_text('diagnostics.runtime_6'))
            en.append("Panel runs differ from board records.")
            advice = (_local_text('diagnostics.runtime_7'),
                      "Refresh after a background check and verify results in the original chat before dispatching again.")
        elif native.timed_out or not verified_owner:
            advice = (_local_text('diagnostics.runtime_8'),
                      "Check the local connection and try diagnostics again. Verify the original result before resending.")
        elif remaining:
            advice = (_local_text('diagnostics.runtime_9').format(_SAMPLE_LIMIT),
                      f"Each check samples up to {_SAMPLE_LIMIT} threads. Verify outstanding turns in their original chats before acting.")
        else:
            advice = (_local_text('diagnostics.runtime_10'),
                      "Check the original chat. Overview cannot stop turns from other clients.")
        return level, ("".join(primary), " ".join(en)), advice

    def approvals():
        total = 0
        for tid in linked:
            run = server.chats.hub.active(tid)
            if run:
                pending = run.summary()["pending"]
                if type(pending) is not int or pending < 0:
                    raise ValueError
                total += pending
        return ("warn" if total else "ok",
                (_local_text('diagnostics.approvals').format(total), f"Pending requests in Overview {total}."),
                (_local_text('diagnostics.approvals_2'),
                 "Open the affected thread and review each permission or question before replying."))

    def queue():
        count = sum(r["state"] == "queued" for r in operations.active(db, owner))
        return ("warn" if count else "ok",
                (_local_text('diagnostics.queue').format(count),
                 f"Awaiting desktop confirmation {count}. Check desktop submissions in the original chat."),
                (_local_text('diagnostics.queue_2'), "Verify delivery in the original thread before resending."))

    probe("runtime", runtime)
    probe("queue", queue)
    probe("approvals", approvals)
    for key, table, read in (
            ("messages", "desk_messages", lambda: _messages(db)),
            ("schedule", "desk_schedules", lambda: _schedules(db, owner)),
            ("quota", "desk_activity", lambda: _quota(db, owner))):
        if table in tables:
            probe(key, read)
        else:
            add(key, "ok", (_local_text('diagnostics.inspect_project_18'), "No records yet."))
    probe("scheduler", lambda: _scheduler(server))
    if ledger.meta(db, gitdesk.KEY):
        probe("github", lambda: _github(db, owner))
    if ledger.meta(db, "cloud-status") is not None:
        probe("cloud", lambda: _cloud(db))
    return _result(checks)
