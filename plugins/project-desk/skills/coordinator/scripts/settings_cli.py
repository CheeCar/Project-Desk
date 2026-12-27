"""Verified project membership and CLI surface for settings."""
from desk_catalog import native as _local_text
import argparse
from contextlib import closing
import json
import sqlite3
import sys
from types import SimpleNamespace

import desk_memory
import ledger
import membership
import relay
import settings
import threads


def _memory_parser(choices):
    proposal = choices.add_parser("memory-propose", help=_local_text('settings_cli.memory_parser'))
    actions = proposal.add_subparsers(dest="action", required=True)
    for action in ("remember", "correct", "forget"):
        sub = actions.add_parser(action, allow_abbrev=False)
        sub.set_defaults(target=None, name="", text="")
        sub.add_argument("--base", required=True, type=int, help=_local_text('settings_cli.memory_parser_7'))
        sub.add_argument("--reason", default="", help=_local_text('settings_cli.memory_parser_8'))
        if action != "remember":
            sub.add_argument("--target", required=True, type=int, help=_local_text('settings_cli.memory_parser_9'))
        if action != "forget":
            sub.add_argument("--name", required=action == "remember", help=_local_text('settings_cli.memory_parser_10'))
            source = sub.add_mutually_exclusive_group(required=True)
            source.add_argument("--text", help=_local_text('settings_cli.memory_parser_11'))
            source.add_argument("--stdin", action="store_true", help=_local_text('settings_cli.memory_parser_12'))
    choices.add_parser("memory-proposals", help=_local_text('settings_cli.memory_parser_2'))
    review = choices.add_parser("memory-review", help=_local_text('settings_cli.memory_parser_3'), allow_abbrev=False)
    review.add_argument("id", type=int, help=_local_text('settings_cli.memory_parser_4'))
    review.add_argument("--revision", type=int, required=True, help=_local_text('settings_cli.memory_parser_5'))
    review.add_argument("--proposal-revision", type=int,
                        help=_local_text('settings_cli.memory_parser_6'))
    verdict = review.add_mutually_exclusive_group(required=True)
    verdict.add_argument("--accept", action="store_true")
    verdict.add_argument("--reject", action="store_true")


def parse(argv):
    parser = argparse.ArgumentParser(prog="desk.py settings")
    choices = parser.add_subparsers(dest="op", required=True)
    for action in ("read", "proposals", "note", "propose", "publish", "review"):
        sub = choices.add_parser(action)
        if action in ("note", "review"):
            sub.add_argument("id", type=int)
        if action in ("publish", "review"):
            sub.add_argument("--revision", required=True, type=int)
        if action in ("publish", "propose"):
            source = sub.add_mutually_exclusive_group(required=True)
            source.add_argument("--text")
            source.add_argument("--stdin", action="store_true")
            if action == "publish":
                source.add_argument("--from-agents", action="store_true")
            else:
                source.add_argument("--append")
                sub.add_argument("--base", required=True, type=int)
                sub.add_argument("--reason", required=True)
        if action == "review":
            verdict = sub.add_mutually_exclusive_group(required=True)
            verdict.add_argument("--accept", action="store_true")
            verdict.add_argument("--reject", action="store_true")
            sub.add_argument("--reply", default="")
    _memory_parser(choices)
    return parser.parse_args(argv)


def _independent_chat(db, who, verified):
    """Explain a failed membership check only for a new, eligible local chat."""
    owner = ledger.meta(db, "coordinator")
    return (owner and verified and owner in verified and who in verified
            and who.lower() != owner.lower() and ledger.project_state(db) == "active"
            and not ledger.former_coordinator(db, who)
            and who.lower() != (ledger.pending_coordinator(db) or "").lower()
            and not ledger.was_deleted(db, who)
            and not db.execute("SELECT 1 FROM workers WHERE id=? COLLATE NOCASE", (who,)).fetchone())


def run(db, args):
    ledger.check_root(db)
    who = ledger.actor()
    lead = who == ledger.meta(db, "coordinator")
    if args.op in ("publish", "review", "memory-review"):
        ledger.require_lead(db)
    if args.op == "propose" and lead:
        raise ValueError(_local_text('settings_cli.run'))
    if getattr(args, "stdin", False):
        args.text = sys.stdin.read(settings.RULE_LIMIT + 1)
    try:
        verified = threads.project_threads()
    except (threads.DirectoryConflict, threads.ReplyMismatch):
        raise
    except ValueError:
        if lead:
            raise
        if args.op == "read":
            import lifecycle
            board = lifecycle._board(db)
            owner = ledger.meta(db, "coordinator")
            revision = ledger._linked_worker(db, who)["revision"]
            # The outstanding submission must survive both the native check
            # and the one-use reply. An unrelated later queue is not evidence.
            outstanding = membership.queued_read(db, owner, who)
        verified = membership.request(db, who, SimpleNamespace(command="settings", action=args.op))
        if isinstance(verified, (membership.QueuedSettingsRead, membership.QueuedGoalRead)):
            import lead_handoff
            if args.op != "read" or not isinstance(verified, membership.QueuedSettingsRead):
                raise ValueError(_local_text('settings_cli.run_7'))
            db.execute("BEGIN")
            ledger.check_root(db)
            ledger.require_dispatch(db)
            ledger.check_handover(db, who)
            relay.active(db, who, verified)
            if (ledger.actor() != who or lifecycle._board(db) != board or lead_handoff.pending(db)
                    or ledger.meta(db, "coordinator") != owner or set(verified) != {owner, who}
                    or ledger.worker(db, who, verified)["revision"] != revision
                    or not outstanding or outstanding != membership.queued_read(db, owner, who)):
                raise ValueError(_local_text('settings_cli.run_2'))
            return settings.reading(db)
    if args.op == "memory-review":
        req = dict(op="settings-memory", action="review", revision=args.revision,
                   id=args.id, accept=args.accept)
        if args.proposal_revision is not None:
            req["proposalRevision"] = args.proposal_revision
        result = settings.process(db, req, who, editor=True, verified=verified)
        return dict(id=args.id, status="accepted" if args.accept else "rejected",
                    revision=result["memory"]["revision"])
    if args.op in ("publish", "review"):
        if args.op == "publish":
            text = settings._draft(db) if args.from_agents else args.text
            if args.from_agents and not text:
                raise ValueError(_local_text('settings_cli.run_5'))
            req = dict(op="settings-save", revision=args.revision, text=text)
        else:
            req = dict(op="settings-review", revision=args.revision, id=args.id,
                       accept=args.accept, reply=args.reply)
        result = settings.process(db, req, who, editor=True, verified=verified)
        return dict(revision=result["revision"], version=result["instructions"]["version"])
    proposing = args.op in ("propose", "memory-propose")
    db.execute("BEGIN IMMEDIATE" if proposing else "BEGIN")
    ledger.check_root(db)
    if proposing:
        ledger.require_active(db)
    if lead != (who == ledger.meta(db, "coordinator")):
        raise ValueError(_local_text('settings_cli.run_2'))
    try:
        relay.active(db, who, verified)
    except ValueError:
        if _independent_chat(db, who, verified):
            raise ValueError(_local_text('settings_cli.run_6')) from None
        raise
    if args.op == "read":
        return settings.reading(db)
    if args.op == "proposals":
        return settings._suggestions(db, None if lead else who)
    if args.op == "memory-proposals":
        return settings.memory_proposals(db, None if lead else who)
    if args.op == "memory-propose":
        pending = settings.propose_memory(db, verified, action=args.action, base=args.base,
                                          target=args.target, name=args.name, text=args.text,
                                          reason=args.reason)
        return dict(id=pending, status="pending", base=args.base)
    if args.op == "note":
        memory = desk_memory.summary(db)
        for note in memory["notes"]:
            if memory["enabled"] and note["active"] and note["id"] == args.id:
                return note
        raise ValueError(_local_text('settings_cli.run_3'))
    text = args.text
    if args.append is not None:
        if not args.append.strip():
            raise ValueError(_local_text('settings_cli.run_4'))
        text = (settings._current(db)["text"].rstrip() + "\n\n" + args.append).lstrip("\n")
    pending = settings.propose(db, verified, args.base, text, args.reason)
    return dict(id=pending, status="pending", base=args.base)


def main(argv):
    args = parse(argv)
    try:
        with closing(ledger.connect()) as db, db:
            result = run(db, args)
        print(json.dumps(result, ensure_ascii=False, indent=2))
    except ValueError as exc:
        sys.exit(str(exc))
    except (OSError, sqlite3.Error):
        sys.exit(_local_text('settings_cli.main'))
