"""Single-writer Coordinator succession for one local project.

The panel owns the confirmation ticket and rechecks the native directory, the
two conversations and the reviewed reply first. No RPC runs under the SQLite
write lock here. The project's authority and its confirmation receipt must
commit together. Reverting to a previous owner uses exactly the same checks.
"""
from desk_catalog import native as _local_text
import hashlib
import json
import secrets

import batch
import gitdesk
import ledger
import lifecycle
import operations
import quiesce
import relay
import settings
import sidebar
import timetable
import threads


def previous(db):
    ledger.check_root(db)
    old = ledger.meta(db, "previous-lead")
    if (old and threads.THREAD_ID.fullmatch(old) and ledger.former_coordinator(db, old)
            and not ledger.was_deleted(db, old) and old != ledger.meta(db, "coordinator")):
        return old
    return None


def _ready(db, server):
    gate = server.lifecycle
    if gate.retired:
        raise ValueError(_local_text('lead_transfer.ready'))
    gate._admin(db, server, True)
    ledger.require_dispatch(db)
    hub = server.chats.hub
    with hub.lock:
        runs = list(hub.by_id.values())
    for run in runs:
        state = run.summary()
        if state["active"] or state["pending"]:
            raise ValueError(_local_text('lead_transfer.ready_9'))
    side = getattr(server, "sidechat", None)
    if side:
        with side.lock:
            if side.current and side.current.view()["state"] in ("starting", "running"):
                raise ValueError(_local_text('lead_transfer.ready_10'))
    watcher = getattr(getattr(server, "git", None), "worker", None)
    git = gitdesk.read(db)
    if (watcher and watcher.is_alive()) or any(i["busy"] for i in git["items"]):
        raise ValueError(_local_text('lead_transfer.ready_2'))
    if operations.present(db) and db.execute("""SELECT 1 FROM desk_activity WHERE owner=?
            AND (state IN ('running','queued') OR retry='dispatch')""",
            (operations.identity(server.owner),)).fetchone():
        raise ValueError(_local_text('lead_transfer.ready_3'))
    if settings._exists(db, "desk_successors") and db.execute(
            "SELECT 1 FROM desk_successors WHERE state IN ('unknown','pending')").fetchone():
        raise ValueError(_local_text('lead_transfer.ready_4'))
    if settings._exists(db, "desk_manual_launches") and db.execute(
            "SELECT 1 FROM desk_manual_launches WHERE stage IN ('creating','created','sending')").fetchone():
        raise ValueError(_local_text('lead_transfer.ready_5'))
    if relay.exists(db) and db.execute("""SELECT 1 FROM desk_messages m JOIN tasks t ON m.task=t.id
            WHERE m.kind='handoff' AND m.state IN ('pending','read') AND t.state!='done'""").fetchone():
        raise ValueError(_local_text('lead_transfer.ready_6'))
    if batch._exists(db) and db.execute("""SELECT 1 FROM desk_batch_items i
            JOIN desk_batches b ON i.batch=b.id WHERE b.owner=? AND i.state='starting'""",
            (server.owner,)).fetchone():
        raise ValueError(_local_text('lead_transfer.ready_7'))
    if timetable._exists(db) and db.execute("""SELECT 1 FROM desk_schedule_runs r
            JOIN desk_schedules s ON s.id=r.job WHERE s.owner=? AND r.status IN ('reserved','sent')""",
            (server.owner,)).fetchone():
        raise ValueError(_local_text('lead_transfer.ready_8'))
    return git["revision"]


def fingerprint(db, server):
    """Detect changes since review without retaining prompts, memory or user text."""
    owns_read = not db.in_transaction
    if owns_read:
        db.execute("BEGIN")
    try:
        git_revision = _ready(db, server)
        rows = [
            lifecycle._board(db), server.owner, previous(db), server.wake.serial, git_revision,
            getattr(getattr(server, "lead_wake", None), "serial", 0), ledger.meta(db, "report-wake-epoch"),
            settings._revision(db), settings.memory_revision(db), operations.policy(db),
            quiesce.counts(db, server.owner),
            [ledger.meta(db, key) for key in ("project-revision", "intake-generation",
                                               "library-generation", "model-defaults", "worker-question-epoch", sidebar.LINK)],
            [tuple(r) for r in db.execute("""SELECT name,value FROM desk_meta
                        WHERE name LIKE 'context-policy%' ORDER BY name""")],
            db.execute("SELECT coalesce(max(rowid),0) FROM events").fetchone()[0],
            [tuple(r) for r in db.execute("SELECT id,revision FROM tasks ORDER BY id")],
            [tuple(r) for r in db.execute("SELECT id,revision FROM workers ORDER BY id")],
            [tuple(r) for r in db.execute("SELECT task,worker FROM task_links WHERE ended IS NULL ORDER BY task")],
        ]
        for table, columns in (
                ("desk_messages", "id,state,reminder"), ("desk_proposals", "id,status"),
                ("desk_memory_proposals", "id,utc"),
                ("desk_activity", "id,state,retry"), ("desk_batches", "id,mode"),
                ("desk_batch_items", "task,state"), ("desk_schedules", "id,revision")):
            if settings._exists(db, table):
                rows.append([table, [tuple(r) for r in db.execute(
                    f"SELECT {columns} FROM {table} ORDER BY 1")]])
        return hashlib.sha256(json.dumps(rows, sort_keys=True).encode()).hexdigest()
    finally:
        if owns_read:
            db.rollback()


def _candidate(db, owner, target, verified):
    if (not isinstance(target, str) or not threads.THREAD_ID.fullmatch(target)
            or target.lower() == owner.lower() or not isinstance(verified, dict)
            or owner not in verified or target not in verified or ledger.was_deleted(db, target)
            or ledger.former_coordinator(db, target) and target != previous(db)):
        raise ValueError(_local_text('lead_transfer.candidate'))
    if db.execute("SELECT 1 FROM workers WHERE id=? COLLATE NOCASE", (target,)).fetchone():
        raise ValueError(_local_text('lead_transfer.candidate_2'))


def _preserve(db, owner, target):
    # Migrate project records after revoking scheduling authority. Historical
    # thread IDs never become a standing permission, even on a later rollback.
    import lead_wake
    import thread_pair
    thread_pair.revoke(db)
    import thread_lifecycle
    thread_lifecycle.revoke(db)
    import review_batches
    review_batches.clear(db)
    lead_wake.revoke(db)
    lead_wake.lead_reports.revoke(db)
    quiesce.freeze(db, owner)
    if batch._exists(db):
        db.execute("UPDATE desk_batches SET owner=? WHERE owner=?", (target, owner))
    if timetable._exists(db):
        db.execute("UPDATE desk_schedules SET owner=?,enabled=0,next=NULL,revision=revision+1,\n                    notes=CASE WHEN state='paused' THEN '{}' ELSE notes END\n                    WHERE owner=?".format(_local_text('lead_transfer.preserve').replace("'", "''")), (target, owner))
    old_key, new_key = operations.identity(owner), operations.identity(target)
    git = gitdesk.read(db)
    changed = False
    for item in git["items"]:
        if item["state"] in ("closed", "merged"):
            continue
        try:
            gitdesk.ensure_bound(db, owner, item)
        except ValueError:
            continue  # Never reactivate a detached or stale branch binding.
        gitdesk.halt(item, _local_text('lead_transfer.preserve_2'))
        item.update(owner=new_key, guard="", once=False)
        changed = True
    if changed:
        gitdesk.save(db, git)
    if operations.present(db):
        db.execute("""UPDATE desk_activity SET owner=?,automatic=0 WHERE owner=?""", (new_key, old_key))
    if settings._exists(db, "desk_successors"):
        db.execute("UPDATE desk_successors SET owner=? WHERE owner=?", (new_key, old_key))
    if settings._exists(db, "desk_member_checks"):
        db.execute("DELETE FROM desk_member_checks")
    if relay.exists(db):
        db.execute("""UPDATE desk_messages SET recipient=? WHERE recipient=? AND state IN ('pending','read')""",
                   (target, owner))
        db.execute("""UPDATE desk_messages SET state='cancelled' WHERE sender=? AND state IN ('pending','read')""",
                   (owner,))
    raw = ledger.meta(db, sidebar.LINK)
    if raw:
        link = json.loads(raw)
        if link["owner"] != owner:
            raise ValueError(_local_text('lead_transfer.preserve_3'))
        ledger.put(db, sidebar.LINK, json.dumps(dict(link, owner=target)))
    policy = operations.policy(db)
    ledger.put(db, "execution-policy", json.dumps(dict(policy, auto=False, revision=policy["revision"] + 1)))
    ledger.put(db, "execution-owner", target)


def transfer(db, server, target, verified, expected, *, editor, config=None, finish=None):
    """Accept only a server-verified candidate and a fresh, approved preview."""
    if editor is not True or db.in_transaction:
        raise ValueError(_local_text('lead_transfer.transfer_2'))
    owner = server.owner
    # A CLI sidebar move releases its DB transaction while waiting for a
    # receipt, but retains the file lock across both transactions.
    with server.lifecycle.admission("lead-transfer"), sidebar._exclusive():
        with db:
            db.execute("BEGIN IMMEDIATE")
            sidebar.guard_moves(db)
            if fingerprint(db, server) != expected:
                raise ValueError(_local_text('lead_transfer.transfer_4'))
            _candidate(db, owner, target, verified)
            ledger.seal_lead(db)
            _preserve(db, owner, target)
            settings.invalidate(db,target)
            revision = int(ledger.meta(db, "project-revision") or 0) + 1
            ledger.put(db, "project-revision", str(revision))
            ledger.put(db, "settings-revision", str(settings._revision(db) + 1))
            ledger.put(db, "previous-lead", owner)
            # Returning to an earlier Coordinator starts a new tenure, too.
            ledger.put(db, "coordinator-tenure", secrets.token_hex(16))
            db.execute("DELETE FROM desk_meta WHERE name='protected-backup'")
            ledger.put(db, "former-lead/" + operations.identity(owner.lower()), "1")
            if db.execute("UPDATE desk_meta SET value=? WHERE name='coordinator' AND value=?",
                          (target, owner)).rowcount != 1:
                raise ValueError(_local_text('lead_transfer.transfer_5'))
            if config is not None:
                import contextdesk
                contextdesk.remember(db, target, config, role="coordinator")
            ledger.event(db, None, _local_text('lead_transfer.transfer_3').format(owner[-6:], target[-6:]))
            if finish is not None:
                finish(db)
            server.lifecycle.check_board(db)
        # The old HTTP handler must still deliver its final receipt. Never
        # retire the serving instance until SQLite has committed successfully.
        server.lifecycle.retire_reason = _local_text('lead_transfer.transfer')
        lifecycle.stop_lead_wake(server)
        server.lifecycle.retired = True
    return dict(coordinator=target, previous=owner, revision=revision)
