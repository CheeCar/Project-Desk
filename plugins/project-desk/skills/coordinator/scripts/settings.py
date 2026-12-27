"""Project preferences and immutable instruction releases. No worktree writes."""
from desk_catalog import native as _local_text
import difflib
import hashlib
import json
import os
from pathlib import Path
import unicodedata

import desk_memory
import intake
import ledger
import library_fs
import relay
import operations

ICONS = ("folder", "plan", "chat", "working", "chain", "flag", "book", "star")
DEFAULTS = dict(messages=True, requests=True, finished=True)
RULE_LIMIT = 16000
SPLIT = _local_text('settings.labels')


def _exists(db, name):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (name,)).fetchone()


def _prepare(db):
    db.execute("""CREATE TABLE IF NOT EXISTS desk_rules(
        version INTEGER PRIMARY KEY, text TEXT NOT NULL, author TEXT NOT NULL,
        utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")
    db.execute("""CREATE TABLE IF NOT EXISTS desk_proposals(
        id INTEGER PRIMARY KEY, member TEXT NOT NULL, base INTEGER NOT NULL,
        text TEXT NOT NULL, reason TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
        utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, reply TEXT NOT NULL DEFAULT '',
        reviewed TEXT, reviewer TEXT)""")


def _number(value):
    if type(value) is not int or not 0 <= value < 2**63:
        raise ValueError(_local_text('settings.number'))
    return value


def _text(value, limit, empty=False):
    if (not isinstance(value, str) or not empty and not value.strip() or len(value) > limit
            or any(unicodedata.category(c) in ("Cc", "Cs") and c not in "\t\n\r" for c in value)):
        raise ValueError(_local_text('settings.text').format(limit))
    if intake.sensitive_text(unicodedata.normalize("NFKC", value)):
        raise ValueError(_local_text('settings.text_2'))
    return value


def _hash(tid):
    return hashlib.sha256(tid.encode()).hexdigest()


def _revision(db):
    return int(ledger.meta(db, "settings-revision") or "0")


def _current(db):
    if _exists(db, "desk_rules"):
        row = db.execute("SELECT version,text FROM desk_rules ORDER BY version DESC LIMIT 1").fetchone()
        if row:
            return dict(version=row["version"], text=row["text"], source="Project Instructions")
    return dict(version=0, text="", source=_local_text('settings.current'))


def _draft(db):
    # A workspace file can be edited by any contributor. It must never be promoted implicitly.
    try:
        item = library_fs.stat_entry(db, 0, "AGENTS.md")
        if item["folder"] or item["size"] > 4 * RULE_LIMIT:
            return ""
        raw = library_fs.read(db, 0, "AGENTS.md", item["stamp"])
        return _text(raw.decode("utf-8-sig"), RULE_LIMIT)
    except (ValueError, OSError):
        return ""


def _admin(db, owner):
    ledger.check_root(db)
    ledger.require_lead(db)
    if not db.in_transaction or owner != ledger.actor():
        raise ValueError(_local_text('settings.admin'))


def _preferences(db):
    return dict(name=ledger.meta(db, "settings-name") or db.execute("SELECT goal FROM project").fetchone()[0],
                icon=ledger.meta(db, "settings-icon") or "folder",
                notifications=json.loads(ledger.meta(db, "settings-notifications") or "{}") or DEFAULTS,
                revision=_revision(db))


def panel_summary(db, can_edit):
    ledger.check_root(db)
    rules = _current(db)
    pending = 0
    if can_edit and _exists(db, "desk_proposals"):
        pending = db.execute("SELECT count(*) FROM desk_proposals WHERE status='pending'").fetchone()[0]
    memory_pending = 0
    if can_edit and _exists(db, "desk_memory_proposals"):
        memory_pending = db.execute("""SELECT count(*) FROM desk_memory_proposals
                WHERE (SELECT enabled FROM desk_memory WHERE id=1)=1""").fetchone()[0]
    return dict(_preferences(db), version=rules["version"], excerpt=rules["text"][:300],
                pending=pending, canEdit=can_edit, memoryRevision=memory_revision(db),
                memoryPending=memory_pending)


def _suggestions(db, who=None):
    if not _exists(db, "desk_proposals"):
        return []
    sql = """SELECT id,member,base,text,reason,status,utc,reply,reviewed,reviewer FROM desk_proposals"""
    # Public presentation never persists a copy of a worker ID or title.
    names = {_hash(row["id"]): row["label"]+" · "+row["id"][-6:] for row in ledger.members(db)}
    result = ledger.rows(db, sql + (" WHERE member=?" if who else "") +
                         " ORDER BY status='pending' DESC,id DESC LIMIT 80", (_hash(who),) if who else ())
    for item in result:
        item["author"] = names.get(item.pop("member"), _local_text('settings.suggestions'))
    return result


def _details(db, can_edit):
    rules = _current(db)
    rules["history"] = []
    if can_edit and rules["version"]:
        rules["history"] = ledger.rows(db, "SELECT * FROM desk_rules ORDER BY version DESC")
    if not rules["version"] and can_edit:
        draft = _draft(db)
        if draft:
            rules.update(text=draft, source="AGENTS.md")
    memory = desk_memory.summary(db)
    drafts = []
    if can_edit:
        drafts = memory_proposals(db)
        memory["proposalRevision"] = max((d["id"] for d in drafts), default=0)
    else:
        memory["notes"] = [n for n in memory["notes"] if n["id"] == 0 or memory["enabled"] and n["active"]]
        if not memory["enabled"] or not memory["notes"][0]["active"]:
            memory["notes"][0] = dict(memory["notes"][0], text="", source="")
        if not memory["enabled"]:
            memory["goal"] = ""
    return dict(_preferences(db), canEdit=can_edit, instructions=rules,controls=operations.policy(db),
                proposals=_suggestions(db) if can_edit else [], memory=memory,
                memoryProposals=drafts,
                deliveries=deliveries(db) if can_edit else [])


def _publish(db, owner, text):
    _admin(db, owner)
    _text(text, RULE_LIMIT, empty=True)
    current = _current(db)
    if text == current["text"]:
        raise ValueError(_local_text('settings.publish'))
    _prepare(db)
    db.execute("INSERT INTO desk_rules(version,text,author) VALUES(?,?,?)",
               (current["version"] + 1, text, "Coordinator · "+owner[-6:]))


def _save(db, owner, req):
    if "controls" in req:
        operations.configure(db,req["controls"])
    if "name" in req:
        name = _text(req["name"], 120).strip()
        if len(name.splitlines()) != 1:
            raise ValueError(_local_text('settings.save'))
        ledger.put(db, "settings-name", name)
    if "icon" in req:
        if req["icon"] not in ICONS:
            raise ValueError(_local_text('settings.save_2'))
        ledger.put(db, "settings-icon", req["icon"])
    if "notifications" in req:
        values = req["notifications"]
        if not isinstance(values, dict) or values.keys() not in (DEFAULTS.keys(),set(DEFAULTS)|set(operations.EXTRA)) or any(
                type(v) is not bool for v in values.values()):
            raise ValueError(_local_text('settings.save_3'))
        import system_events
        previous = _preferences(db)["notifications"]
        system_events.start_window(db, [k for k in system_events.CATEGORIES
                                        if not previous.get(k, True) and values.get(k, True)])
        ledger.put(db, "settings-notifications", json.dumps(values))
    if "text" in req and req["text"] != _current(db)["text"]:
        _publish(db, owner, req["text"])


def _contributor(db, who, verified):
    if not db.in_transaction or who == ledger.meta(db, "coordinator"):
        raise ValueError(_local_text('settings.contributor'))
    relay.active(db, who, verified)
    if not db.execute("""SELECT 1 FROM task_links l JOIN tasks t ON t.id=l.task
                         WHERE l.worker=? AND l.ended IS NULL AND t.archived=0""", (who,)).fetchone():
        raise ValueError(_local_text('settings.contributor_2'))


def _memory_member(db, who, verified):
    ledger.require_active(db)
    if not db.in_transaction:
        raise ValueError(_local_text('settings.memory_member'))
    if who == ledger.meta(db, "coordinator"):
        relay.active(db, who, verified)
    else:
        _contributor(db, who, verified)
        ledger.check_handover(db, tid=who)


def _target_digest(note):
    # Retain no copy of the old note. Unrelated edits do not invalidate a proposal.
    return _hash(json.dumps(note, sort_keys=True)) if note else ""


def _memory_draft(memory, action, target, name, text):
    if action == "remember" and target is None:
        note = None
    elif action in ("correct", "forget") and target is not None:
        number = _number(target)
        note = next((n for n in memory["notes"] if n["id"] == number and n["active"]), None)
        if not note:
            raise ValueError(_local_text('settings.memory_draft_5'))
        if name == "":
            name = note["name"]
    else:
        raise ValueError(_local_text('settings.memory_draft'))
    if action == "forget":
        if text != "" or name != note["name"]:
            raise ValueError(_local_text('settings.memory_draft_2'))
        if target == 0 and not note["text"]:
            raise ValueError(_local_text('settings.memory_draft_3'))
    else:
        name, text, _, _ = desk_memory.fields(
            dict(name=name, text=text, active=True), memory["notes"], target)
        if not text.strip() or note and name == note["name"] and text == note["text"]:
            raise ValueError(_local_text('settings.memory_draft_4'))
    return name, _target_digest(note)


def _prepare_memory_proposals(db):
    db.execute("""CREATE TABLE IF NOT EXISTS desk_memory_proposals(
        id INTEGER PRIMARY KEY AUTOINCREMENT, member TEXT NOT NULL, base INTEGER NOT NULL,
        action TEXT NOT NULL, target INTEGER, digest TEXT NOT NULL, name TEXT NOT NULL,
        text TEXT NOT NULL, reason TEXT NOT NULL, utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)""")


def propose_memory(db, verified, *, action, base, target=None, name="", text="", reason=""):
    """Add a private review item without changing the deployed memory revision."""
    ledger.check_root(db)
    who = ledger.actor()
    _memory_member(db, who, verified)
    memory = desk_memory.summary(db)
    if not memory["enabled"]:
        raise ValueError(_local_text('settings.propose_memory'))
    if _number(base) != memory["revision"]:
        raise ValueError(_local_text('settings.propose_memory_2'))
    _text(reason, 2000, empty=True)
    name, digest = _memory_draft(memory, action, target, name, text)
    _prepare_memory_proposals(db)
    values = (_hash(who), action, target, digest, name, text, reason)
    found = db.execute("""SELECT id FROM desk_memory_proposals WHERE member=? AND action=?
                        AND target IS ? AND digest=? AND name=? AND text=? AND reason=?""", values).fetchone()
    if found:
        return found[0]
    if db.execute("SELECT count(*) FROM desk_memory_proposals").fetchone()[0] >= 40:
        raise ValueError(_local_text('settings.propose_memory_3'))
    return db.execute("""INSERT INTO desk_memory_proposals(member,action,target,digest,name,text,reason,base)
                         VALUES(?,?,?,?,?,?,?,?)""", (*values, base)).lastrowid


def memory_proposals(db, who=None):
    ledger.check_root(db)
    if who != ledger.actor():
        ledger.require_lead(db)
    if not _exists(db, "desk_memory_proposals"):
        return []
    memory = desk_memory.summary(db)
    if not memory["enabled"]:
        return []
    rows = ledger.rows(db, "SELECT * FROM desk_memory_proposals" +
                       (" WHERE member=?" if who else "") + " ORDER BY id DESC",
                       (_hash(who),) if who else ())
    authors = {_hash(row["id"]): row["label"] + " · " + row["id"][-6:] for row in db.execute(
        """SELECT id,label FROM workers WHERE resolved=0 AND id IN
           (SELECT worker FROM task_links l JOIN tasks t ON l.task=t.id
            WHERE l.ended IS NULL AND t.archived=0)""")}
    authors[_hash(ledger.meta(db, "coordinator"))] = "Coordinator"
    for item in rows:
        member, digest = item.pop("member"), item.pop("digest")
        item["author"] = authors.get(member, _local_text('settings.memory_proposals'))
        try:
            _, current = _memory_draft(memory, item["action"], item["target"], item["name"], item["text"])
            item["stale"] = member not in authors or current != digest
        except ValueError:
            item["stale"] = True
    return rows


def _review_memory(db, req, verified):
    # Delete reviewed text and publish within the same secure savepoint. A failed
    # validation (including a new sibling proposal) leaves the original queue intact.
    with desk_memory._write(db):
        memory = desk_memory.summary(db)
        if not memory["enabled"]:
            raise ValueError(_local_text('settings.review_memory_2'))
        if _number(req.get("revision")) != memory["revision"]:
            raise ValueError(_local_text('settings.review_memory_3'))
        if type(req.get("accept")) is not bool or not _exists(db, "desk_memory_proposals"):
            raise ValueError(_local_text('settings.review_memory_4'))
        proposal = db.execute("SELECT * FROM desk_memory_proposals WHERE id=?",
                              (_number(req.get("id")),)).fetchone()
        if not proposal:
            raise ValueError(_local_text('settings.review_memory_5'))
        db.execute("DELETE FROM desk_memory_proposals WHERE id=?", (proposal["id"],))
        if not req["accept"]:
            return
        who = next((tid for tid in verified if _hash(tid) == proposal["member"]), None)
        if not who:
            raise ValueError(_local_text('settings.review_memory_6'))
        _memory_member(db, who, verified)
        target = proposal["target"]
        _, digest = _memory_draft(memory, proposal["action"], target, proposal["name"], proposal["text"])
        if digest != proposal["digest"]:
            raise ValueError(_local_text('settings.review_memory_7'))
        source = _local_text('settings.review_memory') if who == ledger.actor() else _local_text('settings.review_memory_8') + who[-6:]
        desk_memory.process(db, dict(op="settings-memory", revision=memory["revision"],
            action="forget" if proposal["action"] == "forget" else "save", id=target, active=True,
            source=_local_text('settings.review_memory_9').format(source, proposal['id']), name=proposal["name"], text=proposal["text"],
            proposalRevision=req.get("proposalRevision")),proposal=proposal)


def propose(db, verified, base, text, reason):
    ledger.check_root(db)
    who = ledger.actor()
    _contributor(db, who, verified)
    current = _current(db)
    if _number(base) != current["version"]:
        raise ValueError(_local_text('settings.propose'))
    _text(text, RULE_LIMIT)
    _text(reason, 2000)
    if text == current["text"]:
        raise ValueError(_local_text('settings.propose_2'))
    _prepare(db)
    params = (_hash(who), base, text, reason)
    existing = db.execute("""SELECT id FROM desk_proposals WHERE member=? AND base=?
        AND text=? AND reason=? AND status='pending'""", params).fetchone()
    if existing:
        return existing[0]
    if db.execute("SELECT count(*) FROM desk_proposals WHERE status='pending'").fetchone()[0] >= 40:
        raise ValueError(_local_text('settings.propose_3'))
    return db.execute("INSERT INTO desk_proposals(member,base,text,reason) VALUES(?,?,?,?)", params).lastrowid


def _review(db, owner, req, verified):
    if type(req.get("accept")) is not bool or not _exists(db, "desk_proposals"):
        raise ValueError(_local_text('settings.review'))
    row = db.execute("SELECT * FROM desk_proposals WHERE id=? AND status='pending'",
                     (_number(req["id"]),)).fetchone()
    if not row:
        raise ValueError(_local_text('settings.review_2'))
    reply = _text(req.get("reply", ""), 2000, empty=True)
    if req["accept"]:
        if row["base"] != _current(db)["version"]:
            raise ValueError(_local_text('settings.review_3'))
        member = next((tid for tid in verified if _hash(tid) == row["member"]), None)
        if not member or member == owner:
            raise ValueError(_local_text('settings.review_4'))
        _contributor(db, member, verified)
        _publish(db, owner, row["text"])
    db.execute("""UPDATE desk_proposals SET status=?,reply=?,reviewer=?,reviewed=CURRENT_TIMESTAMP WHERE id=?""",
               ("accepted" if req["accept"] else "rejected", reply, "Coordinator · "+owner[-6:], row["id"]))


def process(db, req, owner, *, editor=False, verified=None):
    """Session authority comes from the transport, never the request body."""
    op = req["op"]
    db.execute("BEGIN" if op in ("settings-read", "settings-preview") else "BEGIN IMMEDIATE")
    ledger.check_root(db)
    if not owner or owner != ledger.meta(db, "coordinator"):
        raise ValueError(_local_text('settings.process'))
    allowed = editor is True and os.getenv("CODEX_THREAD_ID") == owner
    if op == "settings-read":
        return _details(db, allowed)
    if not allowed:
        raise ValueError(_local_text('settings.process_2'))
    _admin(db, owner)
    ledger.require_active(db)
    if not verified or owner not in verified:
        raise ValueError(_local_text('settings.process_3'))
    if op == "settings-memory":
        if req.get("action") == "review":
            _review_memory(db, req, verified)
        else:
            desk_memory.process(db, req)
        return _details(db, True)
    if _number(req.get("revision")) != _revision(db):
        raise ValueError(_local_text('settings.process_4'))
    if op == "settings-preview":
        old = _current(db)["text"]
        new = _text(req["text"], RULE_LIMIT, empty=True)
        return dict(diff="\n".join(difflib.unified_diff(old.split("\n"), new.split("\n"),
                         fromfile=_local_text('settings.process_6'), tofile=_local_text('settings.process_7'), lineterm="")))
    if op == "settings-save":
        _save(db, owner, req)
    elif op == "settings-review":
        _review(db, owner, req, verified)
    else:
        raise ValueError(_local_text('settings.process_5'))
    ledger.put(db, "settings-revision", str(_revision(db) + 1))
    return _details(db, True)



def memory_revision(db):
    if _exists(db, "desk_memory"):
        return db.execute("SELECT revision FROM desk_memory WHERE id=1").fetchone()[0]
    return 0


def reading(db):
    ledger.check_root(db)
    result = dict(_current(db), revision=_revision(db), memory=None)
    mem = desk_memory.summary(db)
    if mem["enabled"]:
        notes = [n for n in mem["notes"] if n["active"]]
        result["memory"] = dict(revision=mem["revision"], goal=mem["goal"],
                                index=next((n["text"] for n in notes if not n["id"]), ""),
                                topics=[dict(id=n["id"], name=n["name"]) for n in notes if n["id"]])
    return result


def _delivery_key(tid):
    return "sent-context-"+_hash(tid)


def delivery(db, tid):
    """Private receipt. Store only digests, versions, flags and event cursors."""
    try:
        value = json.loads(ledger.meta(db, _delivery_key(tid)) or "null")
        if not isinstance(value, dict):
            return None
        # Reject partial, damaged, cross-thread and pre-receipt records. At
        # most retain a hint to revoke context previously present in history.
        checksum = value.pop("checksum", None)
        if value.get("format") == 2 and checksum == _digest([tid, value]):
            return value
        return dict(reset=True, memoryEnabled=value.get("memoryEnabled") is True,
                    version=bool(value.get("version")), git=bool(value.get("git")),
                    goal="refresh" if value.get("goal") else "")
    except (ValueError, TypeError, RecursionError):
        return None


def _store_delivery(db, tid, row):
    if row:
        row = dict(row, checksum=_digest([tid, row]))
    ledger.put(db, _delivery_key(tid), json.dumps(row))


def applied(db, tid):
    row = delivery(db, tid)
    if row and row.get("format") == 2 and not row.get("reset") and (row.get("turn") or row.get("queued")):
        return {k:row[k] for k in ("version","memoryRevision","memoryEnabled","queued","utc")}


def deliveries(db):
    rows = ledger.members(db)
    return [dict(item, label=row["label"]+" · "+row["id"][-6:])
            for row in rows if (item := applied(db, row["id"]))]


def invalidate(db, tid, marker=None):
    """Keep enough history to explicitly clear old instructions or memory."""
    row = delivery(db, tid)
    if row and not row.get("reset") and (not marker or row.get("marks", {}).get("event") != marker):
        _store_delivery(db, tid, dict(row, reset=True))


def _digest(value):
    return _hash(json.dumps(value, ensure_ascii=False, sort_keys=True))


def plan_turn(db, tid, text, *, marks=None, fresh=False, worker=True, separate=True, direct=True, private=True):
    """Plan references independently of input. Never decorate the user's text."""
    import gitdesk
    info = reading(db)
    mem = info["memory"]
    git = gitdesk.context(db, tid)
    prior = delivery(db, tid) or {}
    marks = {k:v for k,v in (marks or {}).items() if v}
    old_marks = prior.get("marks") or {}
    # Legacy entries were written before sending. A queue receipt also only
    # proves admission, not that this context is present in native history.
    full = (fresh or prior.get("format") != 2 or prior.get("queued") is not False
            or not prior.get("turn") or prior.get("reset") or prior.get("deferred") == "full" or
            any(old_marks.get(k) != v for k,v in marks.items()))
    rules = _digest([info["version"], info["text"]])
    visible = mem and any(mem[k] for k in ("goal","index","topics"))
    memory = {k:_digest(mem[k]) for k in ("goal", "index", "topics")} if visible else {}
    git_hash = _hash(git) if git else ""
    revision = memory_revision(db)
    # An enabled release may have reached the model even when its receipt
    # rolled back. A newer revision returning to empty must revoke it once.
    possible_reversion = prior.get("format")==2 and revision-prior["memoryRevision"]>1
    parts = []
    if ((info["version"] or prior.get("version")) and
            (full or prior.get("rules") != rules)):
        parts.append("Project Instructions v{}\n{}".format(info["version"],
                     info["text"] or _local_text('settings.plan_turn_8')))
    old_memory = prior.get("memory", {})
    if visible:
        first = full or not old_memory
        changes = [k for k in memory if first or old_memory.get(k) != memory[k]]
        changed = {k:mem[k] for k in changes if mem[k]}
        for k,label in (("goal",_local_text('settings.plan_turn_3')),("index",_local_text('settings.plan_turn_4')),("topics",_local_text('settings.plan_turn_5'))):
            if k in changes and not mem[k] and k in old_memory and old_memory[k] != memory[k]:
                parts.append(label+_local_text('settings.plan_turn_13'))
        if changed:
            parts.append(_local_text('settings.plan_turn_9')+
                         json.dumps(dict(revision=mem["revision"], **changed), ensure_ascii=False))
            if first:
                import shlex
                script = shlex.quote(str(Path(__file__).with_name("desk.py").resolve()))
                parts.append(_local_text('settings.plan_turn_10').format(script))
    elif mem and (old_memory or possible_reversion
                  or prior.get("memoryEnabled") and prior.get("format") != 2):
        parts.append(_local_text('settings.plan_turn_6'))
    elif not mem and (prior.get("memoryEnabled") or possible_reversion):
        parts.append(_local_text('settings.plan_turn_11'))
    if git and (full or prior.get("git") != git_hash):
        parts.append(git.lstrip())
    elif not git and prior.get("git"):
        parts.append(_local_text('settings.plan_turn_7'))
    # A temporary assignment never advances, clears or replaces the standing
    # goal. In particular do not send it to read-only reviews or scheduled jobs.
    goal_digest = prior.get("goal", "")
    if worker and direct:
        import thread_goal
        goal = thread_goal.context(db, tid, include_cleared=True)
        digest = _digest(goal) if goal else ""
        if goal and "cleared" in goal:
            if full or digest != goal_digest:
                parts.append(_local_text('settings.plan_turn_12'))
        elif goal and (full or digest != goal_digest):
            parts.append(_local_text('settings.plan_turn_14') + json.dumps(goal, ensure_ascii=False))
        elif not goal and goal_digest:
            parts.append(_local_text('settings.plan_turn_12'))
        goal_digest = digest
    elif full and goal_digest:
        # A post-compaction review or automated turn may be first to refresh
        # the rules. Still send (or explicitly revoke) the plan on direct use.
        goal_digest = "refresh"
    keep = prior.get("keep")
    if worker and direct and private:
        import keep_list
        update, keep = keep_list.background(db, tid, keep, full)
        if update:
            parts.append(update)
    elif full and keep:
        keep = "refresh"
    if not parts:
        return None if separate else text, None
    if not db.in_transaction:
        raise ValueError(_local_text('settings.plan_turn'))
    if full and worker and tid != ledger.meta(db,"coordinator") and tid != ledger.pending_coordinator(db):
        parts.insert(0, _local_text('settings.plan_turn_2'))
    scope = dict(format=2, version=info["version"], rules=rules, memoryRevision=revision,
                 memoryEnabled=mem is not None, memory=memory, git=git_hash, marks={**old_marks, **marks})
    scope["goal"] = goal_digest
    if keep:
        scope["keep"] = keep
    payload = "\n".join(parts)
    return payload, scope


def prepare_turn(db, tid, text, *, queued=False, record=False):
    """Preview only, including callers using the older keyword arguments."""
    return plan_turn(db, tid, text)[0] or text


def note_queue(db, tid, scope, proof):
    """Queue admission confirms only input. Preserve the last live baseline.

    Keep the old cursor if a change is due. A compaction signal may disappear
    after restart, so remember the need for a full replay separately. Nothing
    here stores the references or marks their planned versions as delivered.
    """
    if not db.in_transaction:
        raise ValueError(_local_text('settings.note_queue'))
    prior = delivery(db, tid) or {}
    if not scope and not prior.get("deferred"):
        if proof and prior.get("turn") and not prior.get("reset"):
            _store_delivery(db, tid, dict(prior, pending=proof))
        return False
    if prior.get("format") != 2:
        prior.update(format=2, reset=True, memoryRevision=memory_revision(db))
    if prior.get("queued"):
        prior["reset"] = True
    if (not prior.get("turn") or prior.get("reset") or prior.get("deferred") == "full"
            or scope and scope["marks"] != prior.get("marks", {})):
        prior["deferred"] = "full"
    else:
        prior["deferred"] = "delta"
    prior.pop("proof", None)
    prior.pop("pending", None)
    _store_delivery(db, tid, prior)
    return True


def deferred(db, tid):
    return bool((delivery(db, tid) or {}).get("deferred"))


def confirm(db, tid, scope, turn=None):
    if not db.in_transaction or not isinstance(turn,str) or not turn.strip():
        raise ValueError(_local_text('settings.confirm'))
    if not scope:
        # Advance the history cursor on plain turns too. This keeps the
        # fallback scan bounded even through a long run of unchanged sends.
        prior = delivery(db,tid)
        if prior and (prior.get("deferred") or prior.get("turn") and not prior.get("reset")):
            prior.pop("pending",None)
            prior.pop("deferred",None)
            if prior.get("turn") and not prior.get("reset"):
                prior["cursor"] = _hash(turn)
            _store_delivery(db,tid,prior)
        return
    record = dict(scope, queued=False, utc=db.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0])
    record.pop("proof", None)
    record["turn"] = _hash(turn)
    _store_delivery(db,tid,record)


def begin(db, run, text, *, marks=None, fresh=False, options=None):
    worker = not (getattr(run,"review_only",False) or getattr(run,"read_only_turn",False))
    context, scope = plan_turn(db, run.tid, text, marks=marks, fresh=fresh,worker=worker,
                              separate=True,direct=not getattr(run,"automatic",False),
                              private=not getattr(run,"basic_session",False))
    if options is not None:
        if options.batch is not None:
            options.batch.retain()
        result = run.begin(text, options, context=context)
    else:
        result = run.begin(text, context=context)
    if (isinstance(result,dict) and result.get("status") not in ("failed","interrupted","lost")
            and result.get("turn") == getattr(run,"turn",result.get("turn"))):
        confirm(db, run.tid, scope, result.get("turn"))
    return result


def settle_context(db, tid, proof, turn, state):
    row = delivery(db, tid)
    # New queues never carry context. Only legacy queues with exact proof
    # can promote an old inline receipt below.
    if row and row.get("deferred"):
        return
    if row and proof and row.get("pending")==proof:
        row.pop("pending")
        if turn and state=="completed":
            row["cursor"]=_hash(turn)
        _store_delivery(db,tid,row)
        return
    if (not row or row.get("format") != 2 or not row.get("queued") or row.get("reset")
            or row.get("proof") != proof):
        return
    if proof and turn and state == "completed":
        confirm(db, tid, row, turn)
    else:
        invalidate(db, tid)


def restore_withdrawn(db, tid, previous):
    if not db.in_transaction:
        raise ValueError(_local_text('settings.restore_withdrawn'))
    row=delivery(db, tid) or {}
    if row.get("queued") or row.get("pending") or row.get("deferred"):
        _store_delivery(db,tid,previous)

