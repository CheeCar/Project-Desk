"""Content-free notification windows for an authorized Overview."""
import json

import away
import lead_handoff
import ledger
import operations
import settings

CATEGORIES = tuple(settings.DEFAULTS) + operations.EXTRA
STALE = "Refresh Overview to verify notification access."
TABLES = ("desk_alerts", "desk_notices", "desk_reviews")
AFTER = "system-events-after/"


def _position(db):
    return [operations.maximum(db, table) for table in TABLES]


def start_window(db, categories=CATEGORIES):
    """Record the boundary in the same transaction as resume or unmute.

    Tabs can miss both transitions. Never infer the time of either transition
    from polling, wall-clock timestamps, or differences between row IDs.
    """
    if not db.in_transaction:
        raise ValueError(STALE)
    if categories:
        position = json.dumps(_position(db))
        for category in categories:
            ledger.put(db, AFTER + category, position)


def _position_valid(value):
    return (isinstance(value, list) and len(value) == len(TABLES)
            and all(type(n) is int and 0 <= n < 2**53 for n in value))


def _windows(db, heads, old, categories):
    windows = {}
    for category in categories:
        raw = ledger.meta(db, AFTER + category)
        if raw is None:
            # Without a known boundary keep the conservative legacy behavior.
            if category in old:
                windows[category] = heads
            continue
        try:
            start = json.loads(raw)
        except (TypeError, ValueError, RecursionError):
            raise ValueError(STALE) from None
        if not _position_valid(start):
            raise ValueError(STALE)
        windows[category] = [max(n, h) for n, h in zip(start, heads)]
    return windows


def _changes(db, owner, members, heads, windows):
    if not windows:
        return False
    if operations.present(db):
        visible = {operations.identity(w) for w in members | {owner}}
        for number, category, sender in db.execute("""SELECT id,category,worker FROM desk_alerts
                WHERE id>? AND seen=0 ORDER BY id DESC LIMIT 200""", (heads[0],)):
            if (category in windows and number > windows[category][0]
                    and (sender == "" or sender in visible)):
                return True
    # Limit after filtering, so a full page of inaccessible rows cannot
    # conceal an eligible notice. Bound both query parameters and results.
    notices = "messages" in windows and settings._exists(db, "desk_notices")
    reviews = "tasks" in windows and settings._exists(db, "desk_reviews")
    people = tuple(members)
    for index in range(0, len(people), 100):
        group = people[index:index+100]
        slots = ",".join("?" for _ in group)
        if notices and db.execute(f"""SELECT 1 FROM desk_notices WHERE recipient=? AND id>?
                AND received IS NULL AND sender IN ({slots}) LIMIT 1""",
                (owner, windows["messages"][1], *group)).fetchone():
            return True
        if reviews:
            for sender, in db.execute(f"""SELECT DISTINCT sender FROM desk_reviews WHERE state='pending'
                    AND id>? AND sender IN ({slots})""", (windows["tasks"][2], *group)):
                try:
                    ledger.check_handover(db, sender)
                    return True
                except ValueError:
                    continue
    return False


def poll(db, server, request):
    """Advance only the browser's opaque position, never a board receipt."""
    head = request.get("heads")
    old = request.get("categories")
    if (set(request) - {"revision"} != {"op", "scope", "heads", "categories"} or not isinstance(old, list)
            or "revision" in request and (type(request["revision"]) is not int or not 0 <= request["revision"] < 2**53)
            or len(old) > len(CATEGORIES) or any(k not in CATEGORIES for k in old)
            or head is not None and not _position_valid(head)):
        raise ValueError(STALE)
    owner = server.owner

    def current():
        server.lifecycle._admin(db, server, True)
        if request["scope"] != away.scope(db, owner, True):
            raise ValueError(STALE)

    current()
    # An idle tab never launches an app server just to poll an empty feed.
    check = head is not None and any(n > h for n,h in zip(_position(db),head))
    verified = server.directory.read(force=True) if check else None
    db.execute("BEGIN")
    current()
    end = _position(db)
    if head is not None:
        end = [max(n,h) for n,h in zip(end,head)]
    prefs = settings._preferences(db)["notifications"]
    paused = ledger.project_state(db) != "active" or bool(lead_handoff.pending(db))
    categories = [] if paused else [k for k in CATEGORIES if prefs.get(k,True) is True]
    result = dict(scope=request["scope"], heads=end, categories=categories, notify=False, paused=paused)
    if "revision" in request:
        result["revision"] = int(ledger.meta(db, "project-revision") or 0)
        if result["revision"] < request["revision"]:
            raise ValueError(STALE)
    if head is None or end == head or paused:
        return result
    # If a write raced the preliminary read, keep the cursor until we can
    # verify the directory. No stale membership is enough to send an alert.
    if not verified or owner not in verified:
        return dict(result, heads=head, unavailable=True)
    members = {w["id"] for w in ledger.members(db) if not w["resolved"] and w["id"] in verified}
    result["notify"] = _changes(db, owner, members, head, _windows(db, head, old, categories))
    return result
