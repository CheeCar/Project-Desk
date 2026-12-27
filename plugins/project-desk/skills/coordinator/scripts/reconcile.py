"""Reconcile a *staged copy* of an older board against current authority.

The caller authenticates the backup, checks the native directory, excludes
writers and owns the transaction. No live database, file, or RPC is changed.
"""
from desk_catalog import native as _local_text
import json
import secrets

import desk_memory
import gitdesk
import ledger
import operations
import settings
import sidebar
import takeover


def _has(db, name):
    return db is not None and settings._exists(db, name)


def _links(db):
    if db is None:
        return set()
    links = {tuple(r) for r in db.execute("""SELECT task, worker, rowid, started
        FROM task_links WHERE ended IS NULL""")}
    if len(links) != len({r[0] for r in links}):
        raise ValueError(_local_text('reconcile.links'))
    return links


def _compare(current, saved, verified, archived):
    ledger.check_root(saved)
    owner = ledger.meta(saved, "coordinator")
    if not owner or not ledger.THREAD_ID.fullmatch(owner):
        raise ValueError(_local_text('reconcile.compare'))
    boards = (saved,) if current is None else (current, saved)
    denied = {owner.lower()}
    for db in boards:
        ledger.check_root(db)
        if ledger.meta(db, "coordinator") != owner:
            raise ValueError(_local_text('reconcile.compare_3'))
        denied.add((ledger.pending_coordinator(db) or "").lower())
    latest, old = _links(current), _links(saved)
    # A name in workers can be purely historical. Even for old boards with
    # no member table, require current membership on BOTH sides of the restore.
    common = ledger.member_ids(current) & ledger.member_ids(saved) if current is not None else set()
    active = set(verified or ())
    if active.intersection(archived):
        raise ValueError(_local_text('reconcile.compare_2'))
    members = {tid for tid in common if (tid in active or tid in archived)
               and isinstance(tid, str) and ledger.THREAD_ID.fullmatch(tid)
               and tid.lower() not in denied
               and not any(ledger.was_deleted(db, tid) or ledger.former_coordinator(db, tid)
                           for db in boards)}
    # The row identity and start time distinguish an uninterrupted assignment
    # from an unbind followed by a new assignment of the very same pair.
    # Archived workers can still be managed. Their old task assignments
    # remain detached, including those recorded on both boards.
    keep = {link for link in old & latest if link[1] in members and link[1] in active}
    return keep, old - keep, members


def plan(current, saved, verified, archived=()):
    """Count active task links, not distinct native chats. No initialization."""
    keep, drop, _ = _compare(current, saved, verified, archived)
    return dict(kept=len(keep), detached=len(drop))


def _assignments(current, db, members, drop):
    if current is not None:
        db.executemany("INSERT OR REPLACE INTO desk_meta(name,value) VALUES(?,?)",
                       current.execute("""SELECT name,value FROM desk_meta
                           WHERE name LIKE 'deleted/%' OR name LIKE 'former-lead/%'"""))
    for task, _, rowid, _ in sorted(drop):
        db.execute("UPDATE task_links SET ended=CURRENT_TIMESTAMP WHERE rowid=?", (rowid,))
        ledger.event(db, task, _local_text('reconcile.assignments'))
    # No task is allocated or reassigned to preserve a worker. A legacy
    # snapshot may have just lost its only link to a still-current member.
    remaining = ledger.member_ids(db)
    for tid in remaining - members:
        ledger.unregister(db, tid)
    for tid in members:
        label, resolved, pinned = current.execute(
            "SELECT label,resolved,pinned FROM workers WHERE id=?", (tid,)).fetchone()
        if tid not in remaining:
            ledger._remember_member(db, tid)
        db.execute("UPDATE workers SET label=?,resolved=?,pinned=? WHERE id=?", (label, resolved, pinned, tid))
    import thread_goal
    thread_goal.reconcile(current, db)
    import keep_list
    keep_list.reconcile(current, db)
    # Tombstones also cover historical links, events and coordination messages.
    for tid, in db.execute("SELECT id FROM workers").fetchall():
        if ledger.was_deleted(db, tid):
            ledger.scrub_deleted(db, tid)
    if ledger.member_ids(db) != members:
        raise ValueError(_local_text('reconcile.assignments_2'))
    db.execute("UPDATE tasks SET state='waiting' WHERE state='working' AND archived=0")
    db.execute("DELETE FROM desk_meta WHERE name LIKE 'sidebar-state/%' OR name LIKE 'sent-context-%'")


def _authority(current, db):
    import contextdesk
    contextdesk.restore(current, db)
    # An older board cannot authorize future reminders, even for the same lead.
    import lead_wake
    import thread_pair
    thread_pair.revoke(db)
    import thread_lifecycle
    thread_lifecycle.restore(current, db)
    lead_wake.revoke(db,current)
    lead_wake.lead_reports.revoke(db)
    # Current instructions and memory win, including corrections and erasures.
    # Never promote rules embedded in a disaster-recovery copy.
    if _has(current, "desk_rules"):
        settings._prepare(db)
        db.execute("DELETE FROM desk_rules")
        db.executemany("INSERT INTO desk_rules(version,text,author,utc) VALUES (?,?,?,?)",
                       current.execute("SELECT version,text,author,utc FROM desk_rules"))
    elif settings._current(db)["text"]:
        db.execute("INSERT INTO desk_rules(version,text,author)\n                   SELECT max(version)+1,'','{}' FROM desk_rules".format(_local_text('reconcile.authority_2').replace("'", "''")))
    if _has(db, "desk_proposals"):
        db.execute("UPDATE desk_proposals SET status='rejected',reviewed=CURRENT_TIMESTAMP,\n            reply='{}' WHERE status='pending'".format(_local_text('reconcile.authority').replace("'", "''")))
    if _has(db, "desk_memory_proposals"):
        db.execute("DELETE FROM desk_memory_proposals")
    if _has(db, "desk_memory") or _has(current, "desk_memory"):
        revision = max(settings.memory_revision(b) for b in (db, current) if b is not None) + 1
        desk_memory._ensure(db, "")
        if current is None:
            db.execute("UPDATE desk_memory SET enabled=0,revision=?", (revision,))
        else:
            db.execute("DELETE FROM desk_memory_notes")
            db.execute("UPDATE desk_memory SET enabled=0,goal='',revision=?", (revision,))
            if _has(current, "desk_memory"):
                row = current.execute("SELECT enabled,goal FROM desk_memory WHERE id=1").fetchone()
                db.execute("UPDATE desk_memory SET enabled=?,goal=?", tuple(row))
                db.executemany("""INSERT INTO desk_memory_notes(id,name,text,active,source,utc)
                               VALUES(?,?,?,?,?,?)""",
                               current.execute("SELECT id,name,text,active,source,utc FROM desk_memory_notes"))
    import memory_history
    memory_history.restore(current,db)
    # Never recycle an old source number after restoring a previous board.
    for table in ("desk_memory_proposals","desk_memory_notes"):
        if not _has(current,table):
            continue
        if table=="desk_memory_proposals":
            settings._prepare_memory_proposals(db)
        high=current.execute("SELECT seq FROM sqlite_sequence WHERE name=?",(table,)).fetchone()
        if high and not db.execute("UPDATE sqlite_sequence SET seq=max(seq,?) WHERE name=?",
                                   (high[0],table)).rowcount:
            db.execute("INSERT INTO sqlite_sequence(name,seq) VALUES(?,?)",(table,high[0]))
    if _has(db, "desk_library_roots"):
        db.execute("DELETE FROM desk_library_roots WHERE external=1")
        roots = {0, *(r[0] for r in db.execute("SELECT id FROM desk_library_roots"))}
        pins = json.loads(ledger.meta(db, "library-pins") or "[]")
        ledger.put(db, "library-pins", json.dumps([p for p in pins if p.get("root", 0) in roots]))
    for key in (sidebar.LINK, "previous-lead", "model-defaults", "coordinator-tenure", "protected-backup"):
        db.execute("DELETE FROM desk_meta WHERE name=?", (key,))
        if current is not None and ledger.meta(current, key) is not None:
            ledger.put(db, key, ledger.meta(current, key))


def _receipts(current, db):
    # Never resurrect the authority to unarchive a source based on a stale
    # receipt. Retain the one-copy guard even for tasks newer than this backup.
    live = {}
    if _has(current, "desk_takeovers"):
        takeover._ensure(db)
        live = {r["checkpoint"]: r for r in current.execute(
            "SELECT * FROM desk_takeovers WHERE checkpoint IS NOT NULL")}
    if _has(db, "desk_takeovers"):
        db.execute("UPDATE desk_takeovers SET archive_state='none' WHERE mode='fork'")
        for checkpoint, row in live.items():
            db.execute("""INSERT OR IGNORE INTO desk_takeovers(mode,source,checkpoint,archive_state,utc)
                          VALUES('fork',?,?,'none',?)""", (row["source"], checkpoint, row["utc"]))
            db.execute("""UPDATE desk_takeovers SET archive_state=?
                WHERE checkpoint=? AND task=? AND source=? AND target=?""",
                (row["archive_state"], checkpoint, row["task"], row["source"], row["target"]))


def _git(current, db, keep):
    # Only still-bound current branches can carry uncertain write receipts.
    # A branch or repository unlinked since the backup must stay unlinked.
    db.execute("DELETE FROM desk_meta WHERE name=?", (gitdesk.KEY,))
    if current is None or not ledger.meta(current, gitdesk.KEY):
        return
    links = {task: [rowid, operations.identity(tid)] for task, tid, rowid, _ in keep}
    git = gitdesk.read(current)
    git["repos"] = [r for r in git["repos"] if not r["task"] or
                    (r["task"] in links and r.get("binding") == links[r["task"]])]
    git["items"] = [i for i in git["items"] if links.get(i["task"]) == [i["link"], i["worker"]]]
    for item in git["items"]:
        gitdesk.halt(item, _local_text('reconcile.git'))
        item.update(once=False, guard="", permitSha="")
    gitdesk.save(db, git)


def _stop(current, db):
    # These rows describe a different execution epoch. Nothing from the
    # snapshot may start again just because the user unpauses the project.
    import reviews
    reviews.restore(current, db)
    import thread_mail
    thread_mail.restore(current, db)
    for table in ("desk_member_checks", "desk_lead_review"):
        if _has(db, table):
            db.execute("DELETE FROM " + table)
    if _has(db, "desk_successors"):
        db.execute("""UPDATE desk_successors SET state='cancelled',proof=NULL
                   WHERE state IN ('unknown','pending')""")
    if _has(db, "desk_messages"):
        db.execute("""UPDATE desk_messages SET state='cancelled',reminder=NULL
                   WHERE state IN ('pending','read','received','accepted','submitted')""")
    if _has(db, "desk_batches"):
        db.execute("UPDATE desk_batches SET mode='paused' WHERE mode IN ('first','all')")
        db.execute("UPDATE desk_batch_items SET state='unknown',note='{}'\n                   WHERE state='starting'".format(_local_text('reconcile.stop').replace("'", "''")))
    if _has(db, "desk_schedules"):
        if _has(current, "desk_schedules"):
            db.executemany("""UPDATE desk_schedules SET used=max(used,?),
                    state=CASE WHEN ?='cancelled' THEN 'cancelled' ELSE state END
                    WHERE id=? AND owner=?""", current.execute("SELECT used,state,id,owner FROM desk_schedules"))
        db.execute("UPDATE desk_schedule_runs SET status='uncertain',note='{}'\n                   WHERE status IN ('reserved','sent')".format(_local_text('reconcile.stop_2').replace("'", "''")))
        db.execute("UPDATE desk_schedules SET enabled=0,next=NULL")
        db.execute("UPDATE desk_schedules SET state='paused',notes='{}'\n                   WHERE state IN ('pending','scheduled','running')".format(_local_text('reconcile.stop_3').replace("'", "''")))
    if operations.present(db):
        db.execute("""UPDATE desk_activity SET automatic=0,queuedStamp=NULL,
            state=CASE WHEN state IN ('running','queued') THEN 'lost' ELSE state END,
            retry=CASE WHEN retry='dispatch' THEN 'uncertain'
                WHEN retry IN ('waiting','manual','requested') THEN 'cancelled' ELSE retry END""")
        ledger.put(db, "feed-reviews", json.dumps(operations.reviews(db)))
    policy = operations.policy(current if current is not None else db)
    policy.update(auto=False, revision=max(policy["revision"], operations.policy(db)["revision"]) + 1)
    ledger.put(db, "execution-policy", json.dumps(policy))
    if current is not None:
        ledger.put(db, "dispatch-mode", ledger.meta(current, "dispatch-mode") or "on")
    ledger.put(db, "project-state", "paused")


def reconcile(current, saved, verified, archived=()):
    """Prepare the restored board without committing; return the preview counts."""
    def filename(db):
        return db.execute("PRAGMA database_list").fetchone()[2]
    if current is saved or (current is not None and filename(current) and filename(current) == filename(saved)):
        raise ValueError(_local_text('reconcile.reconcile'))
    if not saved.in_transaction:
        saved.execute("BEGIN IMMEDIATE")
    keep, drop, members = _compare(current, saved, verified, archived)
    _assignments(current, saved, members, drop)
    _authority(current, saved)
    _receipts(current, saved)
    import manual_launch
    manual_launch.reconcile(current, saved)
    import native_entry
    native_entry.reconcile(current, saved)
    _git(current, saved, keep)
    # Stale browser forms and callbacks must not match pre-restore revisions.
    for table in ("tasks", "workers", "desk_schedules", "desk_library"):
        if _has(saved, table):
            revision = max(b.execute("SELECT coalesce(max(revision),0) FROM " + table).fetchone()[0]
                           for b in (saved, current) if _has(b, table))
            saved.execute("UPDATE " + table + " SET revision=?", (revision + 1,))
    for key in ("project-revision", "settings-revision"):
        n = max(int(ledger.meta(b, key) or 0) for b in (saved, current) if b is not None)
        ledger.put(saved, key, str(n + 1))
    for key in ("library-generation", "intake-generation"):
        if ledger.meta(saved, key) is not None:
            ledger.put(saved, key, secrets.token_hex(16))
    sidebar.restore(current, saved)
    _stop(current, saved)
    return dict(kept=len(keep), detached=len(drop))
