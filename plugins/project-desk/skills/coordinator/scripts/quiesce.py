"""Suspend durable dispatch authority. The caller owns the project transaction.

Unpausing the project must never replay old manual requests. A task, schedule
or retry can subsequently be started by its own explicit control. Live turns
and native queue entries are only observed, never inferred to have stopped.
"""
from desk_catalog import native as _local_text
import batch
import ledger
import operations
import relay
import timetable


def counts(db, owner):
    """Read the affected work without initializing any optional feature."""
    ledger.check_root(db)
    if not owner or owner != ledger.meta(db, "coordinator"):
        raise ValueError(_local_text('quiesce.counts'))
    result = dict(schedules=0, batches=0, retries=0, queued=0, running=0, pending=0)
    if timetable._exists(db):
        result["schedules"] = db.execute("""SELECT count(*) FROM desk_schedules
            WHERE owner=? AND (enabled=1 OR state='pending')""", (owner,)).fetchone()[0]
    if batch._exists(db):
        result["batches"] = db.execute("""SELECT count(*) FROM desk_batches
            WHERE owner=? AND mode IN ('first','all')""", (owner,)).fetchone()[0]
    if operations.present(db):
        result["retries"], result["queued"], result["running"] = db.execute("""
            SELECT count(CASE WHEN retry IN ('waiting','manual','requested','dispatch') THEN 1 END),
                   count(CASE WHEN state='queued' THEN 1 END),
                   count(CASE WHEN state='running' THEN 1 END)
            FROM desk_activity WHERE owner=?""", (operations.identity(owner),)).fetchone()
    if relay.exists(db):
        result["pending"] = db.execute("""SELECT count(*) FROM desk_messages m
            JOIN tasks t ON t.id=m.task WHERE m.recipient=? AND m.state IN ('pending','read')
            AND t.archived=0 AND t.state!='done'""", (owner,)).fetchone()[0]
    if operations.side_slot(db,owner):
        result["running"]+=1
    return result


def _schedules(db, owner):
    if not timetable._exists(db):
        return
    db.execute("UPDATE desk_schedules SET enabled=0, next=NULL, state='paused',\n        revision=revision+1, notes='{}'\n        WHERE owner=? AND state IN ('scheduled','pending')".format(_local_text('quiesce.schedules').replace("'", "''")), (owner,))
    # An unacknowledged reservation could be between claim and dispatch,
    # or an external call may already have lost its receipt. Invalidate
    # the old final gate and retain the spent slot pending verification.
    reserved = db.execute("""SELECT r.id FROM desk_schedule_runs r
        JOIN desk_schedules s ON s.id=r.job WHERE s.owner=? AND r.status='reserved'""",
        (owner,)).fetchall()
    for row in reserved:
        timetable.finish(db, owner, row["id"], "uncertain", _local_text('quiesce.schedules_3'))
    # Keep the original revision for a sent turn, including a quota hold.
    # It can still settle or be continued manually, but never re-arm its timer.
    db.execute("UPDATE desk_schedules SET enabled=0, next=NULL,\n        notes='{}'\n        WHERE owner=? AND state='running' AND enabled=1".format(_local_text('quiesce.schedules_2').replace("'", "''")), (owner,))


def _retries(db, owner):
    if not operations.present(db):
        return
    key = operations.identity(owner)
    # A dispatched retry is already beyond the ordinary cancel boundary.
    # Its callback must not close the same reservation a second time.
    dispatching = db.execute("""SELECT * FROM desk_activity WHERE owner=?
        AND retry='dispatch'""", (key,)).fetchall()
    for row in dispatching:
        note = _local_text('quiesce.retries')
        if row["reservation"]:
            timetable.finish(db, owner, row["reservation"], "uncertain", note, row["turn"])
        db.execute("""UPDATE desk_activity SET retry='uncertain', automatic=0,
            reason=? WHERE id=?""", (note, row["id"]))
        operations.alert(db, "errors", note, "retry-blocked/"+str(row["id"]), row["worker"], row["job"])
    # Disable automatic retries for active turns too. Otherwise a late
    # usageLimitExceeded event could restore automatic authority on resume.
    db.execute("""UPDATE desk_activity SET automatic=0
        WHERE owner=? AND state IN ('running','queued')""", (key,))
    db.execute("UPDATE desk_activity SET automatic=0, retry='manual',\n        reason='{}'\n        WHERE owner=? AND retry IN ('waiting','requested')".format(_local_text('quiesce.retries_2').replace("'", "''")), (key,))


def freeze(db, owner):
    """Freeze all project-managed dispatch sources, retaining user policy."""
    operations.check(db, owner)
    ledger.require_lead(db)
    before = counts(db, owner)
    import gitdesk
    gitdesk.suspend(db,_local_text('quiesce.freeze'))
    batch.suspend(db, owner)
    _schedules(db, owner)
    _retries(db, owner)
    return before
