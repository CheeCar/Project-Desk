"""A desktop may keep the writer after an idle turn. Queue only a reference.

The desktop chooses its own turn settings. Neither the reference nor the last
known settings authorize a read. Verify the consuming turn and the exact
foreground command before releasing the exchange.
"""
import json
import re
import uuid

from desk_catalog import native as _local_text
import ledger
import operations
import thread_pair


class BoundMail(dict):
    """A one-command roster from the service, scoped to one native turn."""


def _prompt(kind, number, ref):
    import direct
    action = "direct.prompt_9" if kind == "ask" else "direct.prompt_10"
    command = direct._command() + " notify "
    original = str(number) + " --ref " + ref + " --paired"
    show = command + "show " + original
    reply = command + "reply " + str(number) + " ANSWER --ref " + ref + " --paired --key UNIQUE_OPERATION_ID"
    return (_local_text("direct.prompt_8") + _local_text(action) + _local_text("pair_queue.foreground") +
            show + (_local_text("pair_queue.question") + reply if kind == "ask" else
                    _local_text("pair_queue.answer")) + _local_text("pair_queue.stop"))


def parse(row):
    value = row.get("queueProof")
    if row.get("source") != "direct" or not isinstance(value, str):
        raise ValueError
    match = re.fullmatch(r"pair:([1-9][0-9]{0,18}):([0-9a-f]{64}):(user|auto_review):([0-9a-f]{64}:[0-9a-f]{64})", value)
    if not match or int(match[1]) >= 2**63:
        raise ValueError
    return int(match[1]), match[2], match[3], match[4]


def _binding(tid, epoch, baseline, proof):
    return operations.identity(json.dumps([tid, epoch, baseline, proof]))


def enqueue(db, send, owner, tid, baseline, reviewer, validate, verified):
    """The caller durably reserved this notice before trying the live writer."""
    import direct
    validate(verified)
    number, ref = validate.mail_binding
    kind = direct._meta(db, number)["kind"]
    if kind not in ("ask", "answer") or reviewer not in ("user", "auto_review"):
        raise ValueError
    text = _prompt(kind, number, ref)
    client = str(uuid.uuid4())
    parts = [dict(type="text", text=text, text_elements=[])]
    validate.submitted = True
    try:
        receipt = send("thread/queue/add", dict(threadId=tid, clientUserMessageId=client, input=parts), 108)
        entry = receipt["queuedSubmission"]
        native = operations.queue_proof(entry["id"], client, text)
        if (not native or receipt.get("threadId", tid) != tid or entry.get("threadId", tid) != tid
                or entry["clientUserMessageId"] != client
                or entry["input"] != [dict(type="text", text=text, text_elements=[])]):
            raise ValueError
    except (ValueError, OSError, KeyError, TypeError, AttributeError, EOFError):
        # Even a rejected-looking receipt after queue/add may have been consumed.
        raise ValueError(thread_pair.STALE) from None
    proof = f"pair:{number}:{ref}:{reviewer}:{native}"
    operations.record(db, owner, tid, None, "direct", queued=True, baseline=baseline, proof=proof, allow_auto=False)
    epoch = validate.pair["epoch"]
    extra = dict(pairEpoch=epoch, queueBinding=_binding(tid, epoch, baseline, proof))
    if db.execute("""UPDATE desk_direct SET wake='queued',extra=?
                     WHERE id=? AND ref=? AND wake='unknown'""", (json.dumps(extra), number, ref)).rowcount != 1:
        raise ValueError(thread_pair.STALE)
    return dict(queued=True, paired=True)


def _bound(db, row, tid):
    import direct
    number, ref, _, _ = parse(row)
    meta = direct._meta(db, number)
    if (not meta or meta["ref"] != ref or meta["wake"] != "queued" or meta["kind"] not in ("ask", "answer")
            or row["worker"] != operations.identity(tid) or row["state"] != "queued" or not row["queuedStamp"]
            or row["owner"] != operations.identity(ledger.meta(db, "coordinator")) or row["readOnlyTurn"]):
        raise ValueError(thread_pair.STALE)
    extra = json.loads(meta["extra"])
    if (not isinstance(extra, dict) or not extra.get("pairEpoch") or
            extra.get("queueBinding") != _binding(tid, extra["pairEpoch"], row["queuedStamp"], row["queueProof"])):
        raise ValueError(thread_pair.STALE)
    return number, ref, extra


def authorize(db, row, tid, verified, turn, writing, *, service=False):
    """Repeat after native observation and under the worker's transaction."""
    import thread_mail
    ledger.require_dispatch(db)
    number, ref, extra = _bound(db, row, tid)
    pair = thread_pair.active(db, verified) if service else thread_pair.grant(db)
    if (not pair or row.get("turn") or pair["epoch"] != extra["pairEpoch"] or not isinstance(turn, str) or not turn
            or turn == row["queuedStamp"] or not set(pair["threads"]) <= set(verified)):
        raise ValueError(thread_pair.STALE)
    item = thread_mail._item(db, tid, number, thread_mail._members(db, verified))
    if service:
        thread_pair.validate(db, pair, verified, item)
    if (item["recipient"] != tid or {tid, item["sender"]} != set(pair["threads"])
            or item["ref"] != ref or item.get("sourceUnavailable")
            or item["kind"] == "ask" and item["response"] != "pending"
            or item["kind"] == "answer" and item.get("original", {}).get("answerId") != number
            or writing and (item["kind"] != "ask" or extra.get("readTurn") != turn)
            or extra.get("readTurn", turn) != turn):
        raise ValueError(thread_pair.STALE)
    if service:
        return json.dumps(dict(members=sorted({tid, item["sender"], pair["owner"]}),
                               question=[number, ref], slot=row["id"], turn=turn))
    if not writing:
        extra["readTurn"] = turn
        db.execute("UPDATE desk_direct SET extra=? WHERE id=? AND ref=? AND wake='queued'",
                   (json.dumps(extra), number, ref))


def settle(db, row, tid, state, turn):
    """A completed turn only counts when the bound read succeeded in that turn."""
    try:
        number, ref, extra = _bound(db, row, tid)
    except (ValueError, TypeError, KeyError):
        return
    result = "unknown"
    if state == "completed" and turn and extra.get("readTurn") == turn:
        result = "processed"
        extra["wakeTurn"] = turn
    db.execute("UPDATE desk_direct SET wake=?,extra=? WHERE id=? AND ref=? AND wake='queued'",
               (result, json.dumps(extra), number, ref))
