"""Project-local prerequisites and declared write scopes. The caller commits."""
from desk_catalog import combine, error_text, native as _local_text
import os
from pathlib import Path, PureWindowsPath
import stat
import unicodedata

import ledger


def ensure(db):
    """Add the optional coordination tables without migrating existing board data."""
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    ledger.check_root(db)
    db.execute("""CREATE TABLE IF NOT EXISTS desk_dependencies (
        task INTEGER NOT NULL REFERENCES tasks(id),
        prerequisite INTEGER NOT NULL REFERENCES tasks(id),
        PRIMARY KEY(task, prerequisite), CHECK(task<>prerequisite))""")
    db.execute("""CREATE TABLE IF NOT EXISTS desk_write_paths (
        task INTEGER NOT NULL REFERENCES tasks(id), path TEXT NOT NULL,
        PRIMARY KEY(task, path))""")


def _has_table(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()


def _path(value):
    if (not isinstance(value, str) or not value.strip() or value != value.strip()
            or value.startswith(("/", "~")) or PureWindowsPath(value).drive
            or any(c in value for c in "\\*?[]") or any(ord(c) < 32 for c in value)):
        raise ValueError(_local_text('workflow.path'))
    path = Path(value)
    if not path.parts or ".." in path.parts or any(
            p.casefold() in {".project-desk", ".git", ".codex"} for p in path.parts):
        raise ValueError(_local_text('workflow.path_2'))
    current = Path.cwd()
    # Validate existing ancestors, including dangling links. A future file may
    # not exist yet, so repeat these checks at dispatch and acceptance.
    for i, part in enumerate(path.parts):
        current = current / part
        try:
            info = current.lstat()
        except FileNotFoundError:
            break
        except (OSError, UnicodeError):
            raise ValueError(_local_text('workflow.path_5')) from None
        if stat.S_ISLNK(info.st_mode):
            raise ValueError(_local_text('workflow.path_3'))
        if not stat.S_ISDIR(info.st_mode) and (
                i != len(path.parts)-1 or not stat.S_ISREG(info.st_mode) or info.st_nlink != 1):
            raise ValueError(_local_text('workflow.path_4'))
    return path.as_posix()


def _key(path):
    # Default macOS volumes ignore case and equivalent Unicode normalization.
    return unicodedata.normalize("NFC", path).casefold()


def _load(db):
    states = dict(db.execute("SELECT id,state FROM tasks"))
    plans = {n: dict(depends=[], paths=[], blocked=[]) for n in states}
    if _has_table(db, "desk_dependencies"):
        for n, dep in db.execute("SELECT task,prerequisite FROM desk_dependencies ORDER BY task,prerequisite"):
            plans[n]["depends"].append(dep)
    if _has_table(db, "desk_write_paths"):
        for n, path in db.execute("SELECT task,path FROM desk_write_paths ORDER BY task,path"):
            plans[n]["paths"].append(path)
    return states, plans


def _ancestors(plans, task):
    # Iterative traversal also handles very deep dependency chains.
    seen = set()
    todo = list(plans[task]["depends"])
    while todo:
        dep = todo.pop()
        if dep not in seen:
            seen.add(dep)
            if dep in plans:
                todo.extend(plans[dep]["depends"])
    return seen


def _paths(db, task):
    if not _has_table(db, "desk_write_paths"):
        return []
    return [r[0] for r in db.execute("SELECT path FROM desk_write_paths WHERE task=? ORDER BY path", (task,))]


def reserve_paths(db, task, run):
    """Snapshot a reuse run's paths in the transaction that reserves the run."""
    paths = _paths(db, task)
    if paths:
        db.execute("""CREATE TABLE IF NOT EXISTS desk_schedule_paths(
            run INTEGER NOT NULL REFERENCES desk_schedule_runs(id),
            path TEXT NOT NULL, PRIMARY KEY(run, path))""")
        db.executemany("INSERT INTO desk_schedule_paths(run,path) VALUES (?,?)", [(run, p) for p in paths])


def verify_paths(db, task, run):
    snapshot = []
    if _has_table(db, "desk_schedule_paths"):
        snapshot = [r[0] for r in db.execute("SELECT path FROM desk_schedule_paths WHERE run=? ORDER BY path", (run,))]
    if snapshot != _paths(db, task):
        raise ValueError(_local_text('workflow.verify_paths'))


def release_paths(db, run):
    if _has_table(db, "desk_schedule_paths"):
        db.execute("DELETE FROM desk_schedule_paths WHERE run=?", (run,))


def reserved_paths(db):
    """Use existing schedule receipts, never the mutable task state, to free a claim."""
    if not _has_table(db, "desk_schedule_paths"):
        return []
    sql = """SELECT r.task,p.path FROM desk_schedule_paths p
             JOIN desk_schedule_runs r ON r.id=p.run
             WHERE r.status IN ('reserved','sent','uncertain')"""
    if _has_table(db, "desk_activity"):
        # Acknowledging the original incident requires a fresh terminal
        # native turn and an empty queue. Never drop protection on restart.
        sql += """ AND NOT (r.status='uncertain' AND EXISTS (
            SELECT 1 FROM desk_activity a WHERE a.reservation=r.id AND a.retry='reviewed'))"""
    return [(row[0], row[1]) for row in db.execute(sql)]


def _writers(db, states, plans):
    writers = [(n, _key(p)) for n in plans if states[n] == "working" for p in plans[n]["paths"]]
    writers.extend((n, _key(p)) for n, p in reserved_paths(db))
    return writers


def _blocked(task, states, plans, writers, causes=None, prerequisite_text=None):
    reasons = []
    if prerequisite_text is None:
        prerequisite_text = {}
    for dep in sorted(_ancestors(plans, task)):
        if states.get(dep) != "done":
            if dep not in prerequisite_text:
                prerequisite_text[dep] = _local_text('workflow.blocked').format(dep)
            reasons.append(prerequisite_text[dep])
            if causes is not None and dep in states:
                causes.append(dict(kind="prerequisite",task=dep))
    conflicts = set()
    for path in plans[task]["paths"]:
        try:
            key = _key(_path(path))
        except ValueError as exc:
            reasons.append(combine(path, error_text(exc), separator=" · "))
            continue
        for owner, other in writers:
            if owner != task and owner not in conflicts and (
                    key == other or key.startswith(other + "/") or other.startswith(key + "/")):
                conflicts.add(owner)
                reasons.append(_local_text('workflow.blocked_2').format(owner, path))
                if causes is not None:
                    causes.append(dict(kind="writer",task=owner))
    return reasons


def summary(db):
    """A read-only snapshot, including v0.4 boards without either table."""
    ledger.check_root(db)
    states, plans = _load(db)
    writers = _writers(db, states, plans)
    # Immutable display strings can recur thousands of times in a chain.
    # Keep all graph, writer and path checks independent of this local map.
    prerequisite_text = {}
    for task, plan in plans.items():
        if states[task] != "done":
            causes = []
            plan["blocked"] = _blocked(task, states, plans, writers, causes, prerequisite_text)
            if causes:
                plan["causes"] = causes
    return {str(n): plan for n, plan in plans.items()}


def configure(db, task_id, depends, paths):
    """Replace this task's plan. A queued task may wait for a conflicting writer."""
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    ledger.check_root(db)
    if not ledger.meta(db, "coordinator"):
        raise ValueError(_local_text('workflow.configure'))
    if os.getenv("CODEX_THREAD_ID"):
        ledger.require_lead(db)
    if not isinstance(depends, list) or not isinstance(paths, list):
        raise ValueError(_local_text('workflow.configure_2'))
    states, plans = _load(db)
    if type(task_id) is not int or task_id not in plans:
        raise ValueError(_local_text('workflow.configure_3'))
    if ledger.get_task(db, task_id)["state"] == "done":
        raise ValueError(_local_text('workflow.configure_4'))
    if any(type(n) is not int or n not in plans for n in depends):
        raise ValueError(_local_text('workflow.configure_5'))
    unique = {}
    for value in paths:
        path = _path(value)
        unique.setdefault(_key(path), path)
    old = plans[task_id]
    plan = plans[task_id] = dict(depends=sorted(set(depends)), paths=sorted(unique.values()), blocked=[])
    if task_id in _ancestors(plans, task_id):
        raise ValueError(_local_text('workflow.configure_6'))
    reasons = _blocked(task_id, states, plans, _writers(db, states, plans))
    if states[task_id] == "working" and reasons:
        raise ValueError(" · ".join(reasons))
    if old != plan:
        ensure(db)
        db.execute("DELETE FROM desk_dependencies WHERE task=?", (task_id,))
        db.execute("DELETE FROM desk_write_paths WHERE task=?", (task_id,))
        db.executemany("INSERT INTO desk_dependencies(task,prerequisite) VALUES (?,?)",
                       [(task_id, n) for n in plan["depends"]])
        db.executemany("INSERT INTO desk_write_paths(task,path) VALUES (?,?)",
                       [(task_id, path) for path in plan["paths"]])
        db.execute("UPDATE tasks SET revision=revision+1,updated=CURRENT_TIMESTAMP WHERE id=?", (task_id,))
        ledger.event(db, task_id, _local_text('workflow.configure_7').format(len(plan['depends']), len(plan['paths'])))
    plan["blocked"] = reasons
    return plan


def check(db, task_id, state):
    """Check before sending work and again under the ledger's write transaction."""
    ledger.check_root(db)
    if not isinstance(state, str) or state not in ledger.STATES:
        raise ValueError(_local_text('workflow.check'))
    if type(task_id) is not int or not 0 < task_id < 2**63:
        raise ValueError(_local_text('workflow.check_2'))
    ledger.get_task(db, task_id)
    if state not in ("working", "done"):
        return
    if state == "done" and any(n == task_id for n, _ in reserved_paths(db)):
        # A completed task may no longer expose the original failure review.
        raise ValueError(_local_text('workflow.check_3'))
    states, plans = _load(db)
    reasons = _blocked(task_id, states, plans, _writers(db, states, plans))
    if state == "done" and _has_table(db, "desk_messages"):
        pending = db.execute("""SELECT 1 FROM desk_messages WHERE task=? AND (
            (kind='handoff' AND state IN ('pending','accepted','submitted')) OR
            (kind IN ('submit','block') AND state IN ('pending','read'))) LIMIT 1""", (task_id,))
        if pending.fetchone():
            reasons.append(_local_text('workflow.check_4'))
    if reasons:
        raise ValueError(" · ".join(reasons))
