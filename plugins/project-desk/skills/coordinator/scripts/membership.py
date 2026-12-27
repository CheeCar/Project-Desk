"""One-use project membership checks for sandboxed recipients.

The panel checks active turns, exact foreground mail calls, or an exact queued
delivery for specific reads. No message, path, credential or executable request
passes through the membership table.
"""
from desk_catalog import native as _local_text
import json
import secrets
import time

import ledger
import mail_proof
import relay


GOAL_SHOW = -1  # Dedicated to reading this member's own plan. Never a relay ID.
NOTICE_ROSTER = -2  # Active workers only. No notice body or queue-based proof.
SETTINGS_READ = -3  # Published settings and active index only, never proposals or notes.
KEEP_SHOW = -4
KEEP_ACTIVE = -5
MAIL_READ, MAIL_WRITE = -6, -7
_MAIL = (NOTICE_ROSTER, MAIL_READ, MAIL_WRITE)


class QueuedGoalRead(dict):
    """The current submission was matched. This conveys no write permission."""


class QueuedSettingsRead(dict):
    """Only the settings reader can use this one-shot response."""


class QueuedKeepRead(dict):
    """Only the current thread's saved list. Never history or edits."""


_QUEUE_READS = {GOAL_SHOW: QueuedGoalRead, SETTINGS_READ: QueuedSettingsRead, KEEP_SHOW: QueuedKeepRead}


def queued_read(db, owner, actor):
    """Compare this exact submission before requesting proof and again under the reader's lock."""
    import operations
    rows = [row for row, tid in operations.queue_plan(db, owner) if tid == actor]
    if len(rows) == 1 and rows[0].get("queueProof") and rows[0]["source"] in ("thread", "chat"):
        return rows[0]


def _scope(db, who, mid):
    ledger.check_root(db)
    owner=ledger.meta(db,"coordinator")
    if not owner or who==owner:
        raise ValueError(_local_text('membership.scope'))
    peers={who,owner}
    if mid and mid not in _QUEUE_READS and mid not in _MAIL and mid != KEEP_ACTIVE:
        m=relay.get(db,mid)
        task=ledger.get_task(db,m["task"])
        if (m["recipient"]!=who or m["state"] not in ("pending","read","received","answered")
                or m["responsible"]!=task["thread"] or task["state"]=="done"):
            raise ValueError(_local_text('membership.scope_2'))
        peers.update((m["sender"],m["responsible"]))
    # Only currently linked participants. Never accept member IDs from the request.
    return {tid: (ledger.worker(db,tid,peers)["revision"] if tid!=owner else -1)
            for tid in peers}


def request(db, who, args):
    if db.in_transaction or ledger.actor()!=who:
        raise ValueError(_local_text('membership.request_2'))
    if args.command == "notify":
        action = getattr(args, "action", None)
        mid = (MAIL_READ if action in mail_proof.READ else
               MAIL_WRITE if action in mail_proof.WRITE else NOTICE_ROSTER)
    elif args.command == "keep" and args.action in ("show","history","version","save"):
        mid=KEEP_SHOW if args.action=="show" else KEEP_ACTIVE
    elif args.command == "goal" and getattr(args, "action", None) == "show":
        mid=GOAL_SHOW
    elif args.command == "settings" and getattr(args, "action", None) == "read":
        mid=SETTINGS_READ
    elif args.command in ("material", "settings", "review", "goal"):
        mid=0  # Callers separately enforce the operation's scope and permissions.
    elif args.command in ("inbox","reply") and not getattr(args,"file",None):
        mid=relay.identifier(getattr(args,"message",None))
    else:
        raise ValueError(_local_text('membership.request_3'))
    token=secrets.token_hex(24)
    if mid in (MAIL_READ, MAIL_WRITE):
        digest = mail_proof.fingerprint(who, action)
        if digest:
            token += "." + digest
    with db:
        db.execute("BEGIN IMMEDIATE")
        scope=_scope(db,who,mid)
        revision=ledger.meta(db,"project-revision")
        db.execute("""CREATE TABLE IF NOT EXISTS desk_member_checks(
            nonce TEXT PRIMARY KEY, actor TEXT, message INTEGER, created REAL, result INTEGER)""")
        db.execute("DELETE FROM desk_member_checks WHERE created<?",(time.time()-30,))
        created=time.time()
        db.execute("INSERT INTO desk_member_checks VALUES(?,?,?,?,NULL)",(token,who,mid,created))
    try:
        end=time.monotonic()+10
        while time.monotonic()<end:
            time.sleep(min(0.12, max(0, end-time.monotonic())))
            row=db.execute("""SELECT result FROM desk_member_checks
                WHERE nonce=? AND actor=? AND message=?""",(token,who,mid)).fetchone()
            if time.monotonic()>=end or not 0 <= time.time()-created < 10:
                raise ValueError(_local_text("stdio_transport.init"))
            if not row or row[0]==0:
                break
            if row[0] is None:
                continue  # Waiting for the scheduler is not a denial.
            if revision!=ledger.meta(db,"project-revision") or ledger.actor()!=who:
                break
            if mid in _MAIL:
                if not isinstance(row[0],str) or _scope(db,who,mid)!=scope:
                    break
                roster=json.loads(row[0])
                binding=None
                if isinstance(roster,dict):
                    bound = roster.get("question")
                    if (not bound or not isinstance(bound,list) or len(bound)!=2
                            or action not in ("show","reply")
                            or [args.number,args.ref]!=bound):
                        break
                    if "slot" in roster:
                        binding=roster["slot"],roster.get("turn")
                    roster=roster.get("members")
                if not isinstance(roster,list) or not all(isinstance(t,str) for t in roster):
                    break
                allowed=ledger.member_ids(db)|{ledger.meta(db,"coordinator")}
                if not set(scope)<=set(roster):
                    break
                members={tid:"" for tid in roster if tid in allowed}
                if binding:
                    import pair_queue
                    members=pair_queue.BoundMail(members)
                    members.slot,members.turn=binding
                return members
            if row[0]==2 and mid in _QUEUE_READS and _scope(db,who,mid)==scope:
                return _QUEUE_READS[mid]({tid:"" for tid in scope})
            if row[0]==1 and _scope(db,who,mid)==scope:
                return {tid:"" for tid in scope}
    finally:
        with db:
            db.execute("DELETE FROM desk_member_checks WHERE nonce=?",(token,))
    raise ValueError(_local_text('membership.mail_unverified' if mid in _MAIL else 'membership.request'))


def pending(db):
    if not db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_member_checks'").fetchone():
        return []
    return db.execute("""SELECT nonce,actor,message FROM desk_member_checks
        WHERE result IS NULL AND created BETWEEN ? AND ? LIMIT 24""",(time.time()-12,time.time())).fetchall()


def goal_checks(db):
    """Capture the nonce before native observation, never authorize a later request."""
    return {nonce:(who,None) for nonce,who,mid in pending(db) if mid in _QUEUE_READS}


def mail_checks(db, server):
    """Capture a bounded set of ordinary foreground requests before native I/O."""
    import operations
    if not ledger.dispatch_allowed(db) or ledger.project_state(db)!="active":
        return []
    requests = []
    for nonce,who,mid in pending(db):
        if (mid not in (MAIL_READ,MAIL_WRITE) or not isinstance(nonce,str) or len(nonce)!=113
                or nonce[48]!="." or server.chats.hub.active(who)):
            continue
        try:
            _scope(db,who,mid)
            ledger.check_handover(db,who)
            active = [r for r in operations.active(db, server.owner) if r["worker"]==operations.identity(who)]
            if active and (len(active)!=1 or active[0]["state"]!="queued"
                           or active[0]["source"] not in ("thread","chat","direct")):
                continue
            if active and active[0]["source"]=="direct":
                import pair_queue
                pair_queue.parse(active[0])
            row=db.execute("SELECT created FROM desk_member_checks WHERE nonce=?",(nonce,)).fetchone()
            if row:
                requests.append((nonce,who,mid==MAIL_WRITE,row[0],active[0] if active else None))
        except ValueError:
            continue
    return requests


def _roster(db,server,verified,who,run=None):
    import lead_handoff
    ledger.require_active(db)
    ledger.check_handover(db,who)
    if lead_handoff.pending(db):
        raise ValueError
    peers={w["id"] for w in ledger.members(db) if not w["resolved"]}
    members=sorted((peers|{server.owner}).intersection(verified))
    if run and getattr(run,"automatic",False):
        bound=getattr(run,"mail_binding",None)
        if not bound:
            raise ValueError
        import thread_mail
        item=thread_mail._item(db,who,bound[0],thread_mail._members(db,verified))
        meta=thread_mail.direct._meta(db,bound[0])
        extra=json.loads(meta["extra"]) if meta else {}
        if "pairEpoch" in extra:
            pair=thread_mail.direct.thread_pair.active(db,verified)
            if not pair or pair["epoch"]!=extra["pairEpoch"]:
                raise ValueError
        if item.get("ref")!=bound[1] or item["recipient"]!=who or item.get("kind") not in ("ask","answer","choice"):
            raise ValueError
        # An automatic turn can only inspect this notice and reply to its
        # own question. Never give it the whole directory.
        return json.dumps(dict(members=sorted({who,server.owner,item["sender"]}),question=bound))
    return json.dumps(members)


def answer(db,server,verified=None,checks=None,mail=None):
    for nonce,who,mid in pending(db):
        run=server.chats.hub.active(who)
        result=0
        if type(mid) is int and (mid>=0 or mid in _QUEUE_READS or mid in _MAIL or mid==KEEP_ACTIVE):
            try:
                if verified is None:
                    verified=server.directory.read(force=True) or {}
                for tid in _scope(db,who,mid):
                    relay.active(db,tid,verified)
                if server.owner!=ledger.meta(db,"coordinator"):
                    raise ValueError
                if run and run.turn and server.chats.hub.active(who) is run:
                    if mid in (KEEP_ACTIVE, KEEP_SHOW) and (getattr(run,"read_only_turn",False)
                            or getattr(run,"review_only",False) or getattr(run,"automatic",False)
                            or getattr(run,"basic_session",False)):
                        raise ValueError
                    if mid in _MAIL:
                        if (getattr(run,"read_only_turn",False) or getattr(run,"review_only",False)
                                or getattr(run,"basic_session",False) or getattr(run,"sandbox_type",None)=="readOnly"):
                            raise ValueError
                        if mid==MAIL_WRITE:
                            ledger.require_dispatch(db)
                        result=_roster(db,server,verified,who,run)
                    else:
                        result=1
                elif not run and mid in (MAIL_READ,MAIL_WRITE) and mail is not None:
                    if nonce not in mail:
                        continue  # Arrived after the observation began.
                    ledger.require_dispatch(db)
                    ledger.require_lead(db)
                    import operations
                    active=[r for r in operations.active(db,server.owner) if r["worker"]==operations.identity(who)]
                    if mail_proof.current(mail,nonce,who,active):
                        if active and active[0]["source"]=="direct":
                            import pair_queue
                            proof=mail[nonce][1]
                            if len(proof)!=3:
                                raise ValueError
                            result=pair_queue.authorize(db,active[0],who,verified,proof[2],mid==MAIL_WRITE,service=True)
                        else:
                            result=_roster(db,server,verified,who)
                elif mid in _QUEUE_READS and checks is not None and not run:
                    if nonce not in checks:
                        continue  # Arrived while observing. Check on the next cycle.
                    actor,receipt=checks[nonce]
                    if actor==who and receipt and ledger.dispatch_allowed(db):
                        import operations
                        ledger.require_active(db)
                        ledger.check_handover(db, who)
                        if (receipt,who) in operations.queue_plan(db,server.owner):
                            result=2
            except ValueError:
                pass
        with db:
            db.execute("""UPDATE desk_member_checks SET result=? WHERE nonce=? AND actor=?
                       AND message=? AND result IS NULL""",(result,nonce,who,mid))
