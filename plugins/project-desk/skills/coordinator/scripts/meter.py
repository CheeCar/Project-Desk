"""On-demand usage for an already verified project roster. No ledger writes."""
from desk_catalog import native as _local_text
from contextlib import ExitStack
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import stat

import threads


FIELDS = ("total", "input", "cached", "output", "reasoning")
LOCAL = ("total_tokens", "input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens")
NATIVE = ("totalTokens", "inputTokens", "cachedInputTokens", "outputTokens", "reasoningOutputTokens")
UNAVAILABLE = (ValueError, OSError, EOFError, KeyError, TypeError, AttributeError, RuntimeError,
               StopIteration, OverflowError)


def _count(n):
    return n if type(n) is int and 0 <= n < 2**63 else None


def _window(data):
    if not isinstance(data, dict) or _count(data.get("usedPercent")) is None:
        return None
    minutes = _count(data.get("windowDurationMins"))
    reset = _count(data.get("resetsAt"))
    return dict(used=data["usedPercent"], minutes=minutes or None,
                reset=reset if reset and reset <= 253402300799 else None)


def _limits(send):
    result = send("account/rateLimits/read", {}, 2)
    if not isinstance(result, dict):
        return None
    groups = result.get("rateLimitsByLimitId")
    snapshot = result.get("rateLimits") or (groups.get("codex") if isinstance(groups, dict) else None)
    if not isinstance(snapshot, dict):
        snapshot = {}
    extra = {}
    credits = snapshot.get("credits")
    if isinstance(credits, dict):
        has, unlimited = credits.get("hasCredits"), credits.get("unlimited")
        if unlimited is True:
            extra["credits"] = "unlimited"
        elif type(has) is bool and (unlimited is None or unlimited is False):
            extra["credits"] = "available" if has else "empty"
    resets = result.get("rateLimitResetCredits")
    if isinstance(resets, dict):
        count = _count(resets.get("availableCount"))
        if count is not None and count < 2**53:
            extra["resetCredits"] = count
    allowed = result.get("ordinaryUsageAllowed")
    primary, secondary = _window(snapshot.get("primary")), _window(snapshot.get("secondary"))
    # Only the backend can authorize ordinary use. A timer or a low percentage cannot.
    if primary or secondary or type(allowed) is bool or extra:
        return dict(primary=primary, secondary=secondary,
                    ordinaryUsageAllowed=allowed if type(allowed) is bool else None, **extra)


def limits():
    """Always ask Codex anew. Never infer a reset from old rollout events."""
    try:
        with threads.connection(experimental=True) as send:
            return _limits(send)
    except UNAVAILABLE:
        return None


def _usage(send, tid, number):
    # The unscoped form of this RPC is account-wide. Never request or use that data.
    usage = send("account/usage/read", {"threadId": tid}, number).get("threadUsage")
    if not usage or usage.get("threadId") != tid or not usage.get("groups"):
        return None
    result = {}
    for key, field in zip(FIELDS, NATIVE):
        counts = [_count(group.get(field)) for group in usage["groups"]]
        result[key] = None if None in counts else _count(sum(counts))
    return result if any(n is not None for n in result.values()) else None


def _rollout(stack, path, tid):
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    relative = Path(path).relative_to(home)
    if not home.is_absolute() or not re.fullmatch(
            r"sessions/[0-9]{4}/[0-9]{2}/[0-9]{2}/rollout-[0-9]{4}-[0-9]{2}-[0-9]{2}T"
            r"[0-9]{2}-[0-9]{2}-[0-9]{2}-" + re.escape(tid) + r"\.jsonl", str(relative)):
        raise ValueError(_local_text('meter.rollout'))
    # Follow only the exact native path. Reject both directory and file symlinks.
    parent = None
    for part in (home, *relative.parts[:-1]):
        parent = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=parent)
        stack.callback(os.close, parent)
    fd = os.open(relative.name, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=parent)
    stack.callback(os.close, fd)
    info = os.fstat(fd)
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid():
        raise ValueError(_local_text('meter.rollout_2'))
    return stack.enter_context(os.fdopen(fd, "rb", closefd=False))


_EVENT_TAG = re.compile(rb'"(?:task_started|task_complete|turn_aborted|turn_context|token_count|session_meta|thread_rolled_back|compacted)"')


def _events(stream, tid):
    # A rollout can contain very large media lines. Skip them in bounded chunks
    # and never deserialize message or tool bodies for statistics.
    first = True
    while True:
        line = stream.readline(4 * 1024 * 1024)
        if not line:
            return
        if not line.endswith(b"\n") and len(line) == 4 * 1024 * 1024:
            if first or b'"session_meta"' in line[:180]:
                raise ValueError(_local_text('meter.events'))
            while line and not line.endswith(b"\n"):
                line = stream.readline(65536)
            continue
        if not first and not _EVENT_TAG.search(line, 0, 256):
            continue
        if not first and b'"compacted"' in line[:256] and re.match(
                rb'^\s*\{(?:\s*"timestamp"\s*:\s*"[^"]+",)?\s*"type"\s*:\s*"compacted"',line[:256]):
            yield "compacted", {}
            continue
        try:
            row = json.loads(line)
        except ValueError:
            if first:
                raise
            continue  # Includes a partially flushed final record in a running thread.
        kind, payload = row.get("type"), row.get("payload") or {}
        if first or kind == "session_meta":
            if (kind != "session_meta" or payload.get("id") != tid
                    or payload.get("cwd") != str(Path.cwd())):
                raise ValueError(_local_text('meter.events_2'))
            first = False
        elif kind == "turn_context":
            if payload.get("cwd", str(Path.cwd())) != str(Path.cwd()):
                raise ValueError(_local_text('meter.events_3'))
            yield kind, payload
        elif kind == "event_msg":
            if payload.get("type")=="token_count":
                payload["_stamp"]=row.get("timestamp")
            yield payload.get("type"), payload


class _Counter:
    """Keep a nondecreasing floor, separate from the reportable total."""
    def __init__(self):
        self.floor = None
        self.missing = False
        self.gap = False

    def update(self, total, last):
        old = self.floor
        new, step = _count(total), _count(last)
        # Missing fields before the first observation also break attribution.
        # Don't flag fields which the session never measures at all.
        if self.missing and (total is not None or last is not None):
            self.gap = True
        if new is not None and (old is None or new >= old):
            self.floor = new
            missing, self.missing = self.missing, False
            if missing:
                # The snapshot closes the gap for future deltas. The increase
                # spans unknown events, so it does not belong to this turn.
                return None
            if old is not None:
                return new - old
            if last is not None and (step is None or step > new):
                self.gap = True
                return None
            return step if step is not None else new
        if total is None and step is not None:
            floor = _count((old or 0) + step)
            if floor is not None:
                self.floor = floor
                # A known local increment cannot repair a previous gap.
                return step
        self.missing = True
        if old is not None or total is not None or last is not None:
            self.gap = True
        return None


def _local(path, tid, *, audit=None, observe=None, stream=None):
    counters = {key: _Counter() for key in FIELDS}
    turns, current = {}, None
    estimated=False
    prior=None
    with ExitStack() as stack:
        for kind, event in _events(stream or _rollout(stack, path, tid), tid):
            if kind in ("task_started", "turn_context"):
                current = event.get("turn_id")
            elif kind in ("turn_aborted", "task_complete", "thread_rolled_back", "compacted"):
                current = None
            elif kind == "token_count" and isinstance(event.get("info"), dict):
                info = event["info"]
                cumulative = info.get("total_token_usage") or {}
                last = info.get("last_token_usage") or {}
                if not isinstance(cumulative, dict):
                    cumulative = {}
                if not isinstance(last, dict):
                    last = {}
                # Replayed token_count snapshots often repeat the previous "last".
                # Count changes to the cumulative total, never both sets of numbers.
                baseline = (counters["total"].floor is None and cumulative.get("total_tokens") is not None
                            and last.get("total_tokens") is None)
                increment = cumulative.get("total_tokens") is None and last.get("total_tokens") is not None
                turn = event.get("turn_id", current)
                stamp=event.get("_stamp")
                # A replayed delta-only event has no moving cumulative counter.
                # Deduplicate only identical timed receipts, not equal amounts.
                receipt=(turn,stamp,cumulative,last)
                if increment and stamp and prior==receipt:
                    continue
                prior=receipt
                if (counters["total"].floor is not None and not counters["total"].missing and
                        _count(cumulative.get("total_tokens"))==counters["total"].floor and
                        all(cumulative.get(field) is None or _count(cumulative[field])==counters[k].floor
                            for k,field in zip(FIELDS,LOCAL))):
                    # Replayed totals can omit individual cumulative fields.
                    # Replaying "last" in their place would inflate the split.
                    continue
                estimated |= increment
                if observe:
                    initial={key for key,field in zip(FIELDS,LOCAL)
                             if counters[key].floor is None and last.get(field) is None}
                delta = {key: counters[key].update(cumulative.get(field), last.get(field))
                         for key, field in zip(FIELDS, LOCAL)}
                if not any(delta.values()) and not any(
                        v is None and counters[k].gap for k,v in delta.items()):
                    continue
                valid=isinstance(turn,str) and threads.THREAD_ID.fullmatch(turn)
                utc=None
                if isinstance(stamp,str) and len(stamp)<=48:
                    try:
                        point=datetime.fromisoformat(stamp.replace("Z","+00:00"))
                        if point.tzinfo is not None:
                            utc=point.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
                    except (ValueError,OverflowError):
                        pass
                if observe:
                    # An initial cumulative reading without a matching last
                    # sample is a floor, never a new turn or a day's usage.
                    observe(turn if valid else None,utc,delta,initial,increment)
                    continue
                if not valid:
                    continue
                seen = turn in turns
                values = turns.setdefault(turn, dict.fromkeys(FIELDS, 0))
                if baseline:
                    values["baseline"]=True
                if increment:
                    values["estimated"]=True
                # A valid first and last stamp cannot prove that an intervening
                # increment belonged to that day. Keep the total intact.
                if seen and (utc or values.get("utc")) and values.get("utc", "")[:10] != (utc or "")[:10]:
                    values["dayUnverified"] = True
                if utc:
                    values.setdefault("utc",utc)
                    values["lastUtc"]=utc
                for key, value in delta.items():
                    values[key] = None if value is None or values[key] is None else values[key] + value
    if audit is not None:
        audit.update(gaps=[k for k,c in counters.items() if c.gap],estimated=estimated,
                     floors={k:c.floor for k,c in counters.items()})
    totals = {k:None if c.missing else c.floor for k,c in counters.items()}
    return totals, [dict(id=t, **values) for t, values in turns.items()]


def _identity(info, tid):
    cwd = Path(info.get("cwd") or "")
    return (info.get("id") == tid and cwd.is_absolute() and cwd.resolve() == Path.cwd()
            and not info.get("archived") and not info.get("ephemeral")
            and not info.get("attachedToThreadId") and not isinstance(info.get("source"), dict)
            and "archived_sessions" not in Path(info.get("path") or "").parts)


def merge_session(row, counts, audit):
    """Prefer scoped account totals. Conflicting session detail stays private."""
    if audit["gaps"]:
        row["gaps"] = audit["gaps"]
    if row["source"] is None and any(n is not None for n in audit["floors"].values()):
        row.update(counts, source="session")
        if audit["estimated"]:
            row["estimated"]=True
    if any(row[k] is not None and (
            (counts[k] is not None and row[k] != counts[k]) or
            row[k] < (audit["floors"][k] or 0)) for k in FIELDS):
        row["conflict"] = True
        return False
    for key, n in counts.items():
        if row[key] is None:
            row[key] = n
    return True


class Meter:
    def report(self, owner, workers):
        """Run on explicit Usage requests, outside the panel snapshot and DB transaction."""
        if not isinstance(owner, str) or not threads.THREAD_ID.fullmatch(owner):
            raise ValueError(_local_text('meter.report'))
        roster = {owner: "Coordinator"}
        for worker in workers:
            tid = worker.get("id")
            if isinstance(tid, str) and threads.THREAD_ID.fullmatch(tid):
                roster.setdefault(tid, worker.get("label") or _local_text('meter.report_2'))
        rows = {tid: dict(id=tid, label=name, source=None, turns=[], **dict.fromkeys(FIELDS))
                for tid, name in roster.items()}
        paths, windows, limits_utc = {}, None, None
        try:
            with threads.connection(experimental=True) as send:
                for i, tid in enumerate(roster, 3):
                    try:
                        info = send("thread/read", dict(threadId=tid, includeTurns=False), i)["thread"]
                        if _identity(info, tid) and (tid==owner or info.get("projectId")==project):
                            if tid==owner:
                                project=info.get("projectId")
                            # Forks may contain copied history from other sessions.
                            paths[tid] = None if info.get("forkedFromId") else info.get("path")
                    except UNAVAILABLE:
                        pass
                    if owner not in paths:
                        raise ValueError(_local_text('meter.report_3'))
                try:
                    windows = _limits(send)
                    if windows:
                        limits_utc = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
                except UNAVAILABLE:
                    pass
                for i, tid in enumerate(paths, len(roster) + 3):
                    try:
                        counts = _usage(send, tid, i)
                        if counts:
                            rows[tid].update(counts, source="account")
                    except UNAVAILABLE:
                        pass
        except UNAVAILABLE:
            pass

        for tid, path in paths.items():
            if not path:
                continue
            try:
                audit = {}
                counts, turns = _local(path, tid, audit=audit)
            except UNAVAILABLE:
                continue
            row = rows[tid]
            if merge_session(row, counts, audit):
                row["turns"] = turns
        return dict(rows=list(rows.values()), limits=windows, limitsUtc=limits_utc,
                    utc=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"))
