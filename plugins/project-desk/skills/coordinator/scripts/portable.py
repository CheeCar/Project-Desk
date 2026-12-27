"""Manual, text-only task handover between independently initialized boards.

The panel owns the preview ticket, Coordinator session and write transaction.
Only the selected task definitions cross the boundary. All destination work is
queued without a worker, schedule, grant, dependency, or inherited project rule.
"""
from desk_catalog import native as _local_text
from collections import Counter
import hashlib
import json
import re
import time
import unicodedata

import intake
import ledger


FORMAT = "project-desk/tasks-v1"
TARGETED = "project-desk/tasks-v2"
MAX_TASKS = 100
MAX_BYTES = 64 * 1024
_STATES = set(ledger.STATES) - {"done"}
_FORMAT_ERROR = _local_text('portable.labels')
_SENSITIVE = re.compile(
    ('[a-f\\d]{8}(?:-[a-f\\d]{4}){3}-[a-f\\d]{12}|(?:^|[^\\w.-])(?:/[^/\\s]|~/|[a-z]:[/\\\\]|\\\\\\\\)|/(?:Users|home|private|var|Volumes|tmp|mnt|root|opt|etc)/|://|(?<![a-z\\d])(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-)\\S{8,}|(?:authorization|bearer|credentials?|access[ _.-]?key|cookie)\\s*[\\"\']?\\s*[:=]\\s*\\S|\\b(?:AKIA|ASIA)[A-Z\\d]{16}\\b|\\beyJ[\\w-]+\\.[\\w-]+\\.[\\w-]+|\\b[A-Za-z\\d_-]{40,}\\b'), re.IGNORECASE)


def _field(value, limit, multiline=False):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(_local_text('portable.field'))
    allowed = "\n\r\t" if multiline else ""
    if any(unicodedata.category(c) in ("Cc", "Cs", "Cf") and c not in allowed for c in value):
        raise ValueError(_local_text('portable.field_2'))
    normalized = unicodedata.normalize("NFKC", value)
    if intake.sensitive_text(normalized) or _SENSITIVE.search(normalized):
        raise ValueError(_local_text('portable.field_3'))
    return value.strip()


def _project(db):
    ledger.check_root(db)
    ledger.require_lead(db)
    name = ledger.meta(db, "settings-name") or db.execute("SELECT goal FROM project").fetchone()[0]
    return unicodedata.normalize("NFC", _field(name, 120))


def _item(obj, *, original=False):
    if (not isinstance(obj, dict) or set(obj) != {"title", "acceptance", "state"}
            or not isinstance(obj["state"], str) or obj["state"] not in _STATES):
        raise ValueError(_FORMAT_ERROR)
    clean = dict(title=_field(obj["title"], 120), acceptance=_field(obj["acceptance"], 2000, True),
                 state=obj["state"])
    return dict(obj) if original else clean


def export_board(db):
    project = _project(db)
    state = ledger.project_state(db)
    package = dict(format=FORMAT, project=project, sourceState=state, tasks=[])
    skipped = 0
    # Do not even fetch notes, links, attachments, project memory or event text.
    rows = db.execute("""SELECT title,acceptance,state FROM tasks
                         WHERE archived=0 AND state!='done' ORDER BY id""")
    for row in rows:
        if len(package["tasks"]) >= MAX_TASKS:
            skipped += 1
            continue
        try:
            item = _item(dict(row))
        except ValueError:
            skipped += 1
            continue
        package["tasks"].append(item)
        if len(json.dumps(package, ensure_ascii=False, indent=2).encode()) > MAX_BYTES:
            package["tasks"].pop()
            skipped += 1
    notice = _local_text('portable.export_board')
    if skipped:
        notice += _local_text('portable.export_board_2').format(skipped)
    return dict(project=project, sourceState=state, text=json.dumps(package, ensure_ascii=False, indent=2),
                count=len(package["tasks"]), skipped=skipped, notice=notice)


def _unique(pairs):
    result = dict(pairs)
    if len(result) != len(pairs):
        raise ValueError(_FORMAT_ERROR)
    return result


def _digest(value):
    # A comparison reference for manual transfer, never an authentication token.
    raw = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()[:24]


def code(value):
    return isinstance(value, str) and bool(re.fullmatch("[a-f0-9]{24}", value))


def _choice(row, context):
    item = _item({k:row[k] for k in ("title", "acceptance", "state")}, original=True)
    return dict(item, id=row["id"], ref=_digest([context, row["id"], row["revision"], item]))


def choices(db, origin, after=0):
    if type(after) is not int or not 0 <= after < 2**53:
        raise ValueError(_FORMAT_ERROR)
    context = [origin, _project(db), ledger.project_state(db)]
    rows = db.execute("""SELECT id,revision,title,acceptance,state FROM tasks
        WHERE archived=0 AND state!='done' AND id>? ORDER BY id LIMIT 101""", (after,)).fetchall()
    items = []
    for row in rows[:MAX_TASKS]:
        try:
            items.append(_choice(row, context))
        except ValueError:
            continue
    return dict(project=context[1], sourceState=context[2], origin=origin, items=items,
                skipped=min(len(rows), MAX_TASKS)-len(items),
                after=rows[MAX_TASKS-1]["id"] if len(rows)>MAX_TASKS else None)


def export_selection(db, origin, target, selected):
    if target is not None and (not code(target) or origin == target):
        raise ValueError(_local_text("portable.target"))
    if not isinstance(selected, list) or not 1 <= len(selected) <= MAX_TASKS:
        raise ValueError(_local_text("portable.limit"))
    context = [origin, _project(db), ledger.project_state(db)]
    rows = {}
    titles = set()
    for item in selected:
        if (not isinstance(item, dict) or set(item) != {"id","ref"} or type(item["id"]) is not int
                or not 0 < item["id"] < 2**53 or item["id"] in rows):
            raise ValueError(_FORMAT_ERROR)
        row = db.execute("""SELECT id,revision,title,acceptance,state FROM tasks
            WHERE id=? AND archived=0 AND state!='done'""", (item["id"],)).fetchone()
        if not row or _choice(row, context)["ref"] != item["ref"]:
            raise ValueError(_local_text("portable.stale"))
        title = _key(row["title"])
        if title in titles:
            raise ValueError(_local_text("portable.preview_4"))
        titles.add(title)
        rows[item["id"]] = {k:row[k] for k in ("title","acceptance","state")}
    doc = dict(format=FORMAT, project=context[1], sourceState=context[2],
               tasks=[rows[i] for i in sorted(rows)])
    if target:
        doc.update(format=TARGETED, origin=origin, target=target, issued=int(time.time()))
    reference = _digest(doc)
    if target:
        doc["reference"] = reference
    text = json.dumps(doc, ensure_ascii=False, indent=2)
    if len(text.encode()) > MAX_BYTES:
        raise ValueError(_local_text("portable.limit"))
    return dict(project=context[1], sourceState=context[2], count=len(rows), text=text, origin=origin,
                target=target, issued=doc.get("issued"), reference=reference, notice=_local_text("portable.selection"))


def has_receipts(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_task_receipts'").fetchone()


def intact(db, row):
    task = db.execute("SELECT title,acceptance FROM tasks WHERE id=?", (row["task"],)).fetchone()
    return bool(task and _digest(list(task)) == row["content"])


def _parse(payload, project, target):
    if not isinstance(payload, dict) or set(payload) - {"text", "selected"}:
        raise ValueError(_FORMAT_ERROR)
    text = payload.get("text")
    if not isinstance(text, str) or len(text) > MAX_BYTES:
        raise ValueError(_local_text('portable.parse'))
    try:
        if len(text.encode()) > MAX_BYTES:
            raise ValueError
        obj = json.loads(text, object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        raise ValueError(_FORMAT_ERROR) from None
    targeted = isinstance(obj, dict) and obj.get("format") == TARGETED
    fields = {"format", "project", "sourceState", "tasks"}
    if targeted:
        fields.update(("origin", "target", "issued", "reference"))
    if (not isinstance(obj, dict) or set(obj) != fields
            or obj["format"] not in (FORMAT, TARGETED) or obj["sourceState"] not in ("active", "paused", "archived")
            or not isinstance(obj["tasks"], list) or len(obj["tasks"]) > MAX_TASKS):
        raise ValueError(_FORMAT_ERROR)
    if unicodedata.normalize("NFC", _field(obj["project"], 120)) != project:
        raise ValueError(_local_text('portable.parse_2'))
    if targeted:
        claimed = obj.pop("reference")
        if (not code(obj["origin"]) or not code(obj["target"]) or type(obj["issued"]) is not int
                or not 0 < obj["issued"] <= time.time() + 300 or claimed != _digest(obj)):
            raise ValueError(_local_text("portable.changed"))
        if obj["target"] != target or obj["origin"] == target:
            raise ValueError(_local_text("portable.destination"))
    items = [_item(t, original=targeted) for t in obj["tasks"]]
    selected = payload.get("selected", [])
    if (not isinstance(selected, list) or len(selected) > len(items)
            or any(type(i) is not int or not 0 <= i < len(items) for i in selected)
            or len(set(selected)) != len(selected)):
        raise ValueError(_local_text('portable.parse_3'))
    return obj, items, sorted(selected)


def _key(title):
    return " ".join(unicodedata.normalize("NFKC", title).casefold().split())


def preview(db, payload, *, target=None):
    project = _project(db)
    obj, items, selected = _parse(payload, project, target)
    reference = _digest(obj)
    received = {}
    if has_receipts(db):
        received = {r["position"]:r for r in db.execute(
            "SELECT * FROM desk_task_receipts WHERE package=?", (reference,))}
    # Include completed and archived tasks. No replay can reopen old work.
    local = {_key(title) for title, in db.execute("SELECT title FROM tasks") if title}
    titles = Counter(_key(t["title"]) for t in items)
    for index, item in enumerate(items):
        key = _key(item["title"])
        reason = ""
        if index in received:
            row = received[index]
            reason = _local_text("portable.received")
            if row["target"] == target and intact(db, row):
                item.update(received=row["task"], receivedAt=row["utc"])
        elif key in local:
            reason = _local_text('portable.preview')
        elif titles[key] > 1:
            reason = _local_text('portable.preview_4')
        item.update(index=index, eligible=not reason, reason=reason)
    if any(not items[i]["eligible"] for i in selected):
        raise ValueError(_local_text('portable.preview_2'))
    return dict(project=project, sourceState=obj["sourceState"], items=items, selected=selected,
                reference=reference, origin=obj.get("origin"), target=target, issued=obj.get("issued"),
                available=sum(t["eligible"] for t in items),
                notice=_local_text('portable.preview_3'))


def restore(db, payload, *, target=None):
    if not db.in_transaction:
        raise ValueError(_local_text('portable.restore'))
    ledger.require_active(db)
    report = preview(db, payload, target=target)
    if not report["selected"]:
        raise ValueError(_local_text('portable.restore_2'))
    if target:
        db.execute("""CREATE TABLE IF NOT EXISTS desk_task_receipts(
            id INTEGER PRIMARY KEY, package TEXT NOT NULL, position INTEGER NOT NULL,
            origin TEXT, target TEXT NOT NULL, task INTEGER NOT NULL, content TEXT NOT NULL,
            utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(package,position))""")
    numbers = []
    for index in report["selected"]:
        item = report["items"][index]
        number = ledger.add(db, item["title"], item["acceptance"])
        ledger.event(db, number, _local_text('portable.restore_4') + ledger.STATES[item["state"]] + ".")
        if target:
            db.execute("""INSERT INTO desk_task_receipts(package,position,origin,target,task,content)
                VALUES(?,?,?,?,?,?)""", (report["reference"], index, report["origin"], target,
                                         number, _digest([item["title"], item["acceptance"]])))
        numbers.append(number)
    return dict(created=len(numbers), tasks=numbers, reference=report["reference"], target=target,
                notice=_local_text('portable.restore_3').format(len(numbers)))
