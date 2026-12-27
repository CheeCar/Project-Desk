"""Bind one wake subscription to its original project, files, owner and scope."""
import json
import re

import ledger
import lifecycle
import operations
import thread_pair

BASE = {"board", "serial", "project", "after", "owner"}


def digest(*parts):
    return operations.identity(json.dumps(parts, sort_keys=True))


def _proof(db, name, row, board):
    fields = {k: v for k, v in row.items() if k not in ("proof", "format", "board")}
    return thread_pair.board_proof(db, board, [name, ledger.meta(db, "coordinator-tenure"), fields])


def seal(db, name, fields):
    board = lifecycle._board(db)
    value = dict(fields, board=list(board))
    proof = _proof(db, name, fields, board)
    if proof:
        value.update(format=1, proof=proof)
    return value


def bound(db, name, row, fields):
    """No device fallback without evidence captured on the original board."""
    old = row["board"]
    current = lifecycle._board(db)
    if (not isinstance(old, list) or len(old) != 4 or any(type(n) is not int for n in old)
            or not old[1] or not old[3] or not isinstance(row["project"], str)
            or not re.fullmatch("[0-9a-f]{64}", row["project"])):
        return False
    if row.keys() == fields:
        return tuple(old) == current
    return (row.keys() == fields | {"format", "proof"} and type(row["format"]) is int
            and row["format"] == 1 and isinstance(row["proof"], str)
            and old[0] == old[2] and current[1::2] == tuple(old[1::2])
            and _proof(db, name, row, current) == row["proof"])


def original(db, raw, owner, serial):
    value = json.loads(raw, object_pairs_hook=thread_pair._unique)
    if (not isinstance(value, dict) or type(value.get("serial")) is not int
            or serial <= 0 or value["serial"] != serial
            or value.get("owner") != operations.identity(owner)
            or not isinstance(value.get("after"), list) or len(value["after"]) not in (2, 3)
            or not all(type(n) is int and 0 <= n < 2**63 for n in value["after"])):
        raise ValueError
    return value


def renewal(db, value):
    """Only an otherwise intact legacy record can offer an explicit fresh grant."""
    old = value["board"]
    current = lifecycle._board(db)
    if (value.keys() == BASE and isinstance(old, list) and len(old) == 4
            and all(type(n) is int for n in old) and tuple(old[1::2]) == current[1::2]
            and old[0] == old[2] and current[0] == current[2] and old[0] != current[0]
            and isinstance(value["project"], str) and re.fullmatch("[0-9a-f]{64}", value["project"])):
        return dict(decisions=len(value["after"]) == 3,
                    ref=digest("renew", value, current, ledger.meta(db, "root"),
                               ledger.meta(db, "project-revision"), ledger.meta(db, "coordinator-tenure")))
