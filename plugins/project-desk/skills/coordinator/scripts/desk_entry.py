"""Explicit current-project activation, recovery, and opening. No automatic discovery."""
from desk_catalog import native as _local_text
from contextlib import closing
import os
from pathlib import Path
import runpy
import sqlite3
import sys

import intake
import ledger
import plugin_scope as scope


def _first_board(actor):
    root = Path.cwd()
    for folder in (root, *root.parents):
        if folder != root and os.path.lexists(folder / ledger.DB):
            raise ValueError(_local_text('desk_entry.first_board_2'))
        if os.path.lexists(folder / ".git"):
            break
    if ledger.FOLDER.exists() and any(ledger.FOLDER.iterdir()):
        raise ValueError(_local_text('desk_entry.first_board'))
    before = scope._snapshot()
    table, _, verified = scope._native(actor, before[0] is not None)
    _, data = scope._edit(before[2], table, True)
    if data != before[2] and before[1] and not before[1][2] & 0o200:
        raise ValueError(scope.UNSAFE)
    new = dict(mode="new", name=root.name[:120])
    new["fingerprint"] = intake.preview(new)["fingerprint"]
    if (scope._snapshot() != before or intake._exists()
            or ledger.FOLDER.exists() and any(ledger.FOLDER.iterdir())):
        raise ValueError(scope.STALE)
    intake.apply(new, actor, verified)


def prepare(action):
    if action not in ("enable", "open", "disable"):
        raise ValueError(scope.INVALID)
    actor = ledger.actor()
    created = not intake._exists()
    if created:
        if action != "enable":
            raise ValueError(_local_text('desk_entry.prepare'))
        _first_board(actor)
    with closing(ledger.connect()) as db, db:
        ledger.require_lead(db)
        if action == "open":
            scope._native(actor, scope._snapshot()[0] is not None)
        else:
            try:
                scope._run(db, None, False, action == "enable", None)
            except (OSError, ValueError, sqlite3.Error):
                if created:
                    raise ValueError(_local_text('desk_entry.prepare_2')) from None
                raise


def main(action):
    try:
        prepare(action)
    except (OSError, ValueError, sqlite3.Error) as error:
        raise SystemExit(str(error) if isinstance(error, ValueError) else scope.UNSAFE) from None
    if action == "disable":
        print(_local_text('desk_entry.main'))
        return
    panel = str(Path(__file__).with_name("panel.py"))
    sys.argv = [panel,"--guard"]
    runpy.run_path(panel, run_name="__main__")
