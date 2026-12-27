"""Local backup CLI. Only an explicit offline rescue can replace missing/corrupt state."""
from desk_catalog import native as _local_text
import argparse
from contextlib import closing, contextmanager
import fcntl
import json
import os
import sqlite3
import stat

import board_backup as backups
import ledger


@contextmanager
def offline():
    # Use the same lock as launcher.instance. Do not stop a running service.
    if not stat.S_ISDIR(ledger.FOLDER.lstat().st_mode):
        raise ValueError(backups.INVALID)
    path = ledger.FOLDER / "panel.lock"
    fd = os.open(path, os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as lock:
        backups._stamp(path)
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError(_local_text('backup_cli.offline')) from None
        backups._no_journal(ledger.DB)
        yield


def damaged():
    """A wrong root, unsupported format, locked file or wrong owner is never corruption."""
    if not os.path.lexists(ledger.DB):
        return
    stamp = backups._stamp(ledger.DB)
    if not stamp[2]:
        return
    try:
        with backups._connect(ledger.DB, True) as db:
            if db.execute("PRAGMA integrity_check(1)").fetchone()[0] != "ok":
                return
            # A missing external version can prevent a complete safety copy.
            # Require a healthy paused index, the current owner and no work in flight.
            if backups.library_objects.present(db):
                backups._check(db)
                if not backups._blockers(db, None) and backups.library_backup.missing(db):
                    return
    except sqlite3.DatabaseError as exc:
        if isinstance(exc, sqlite3.OperationalError):
            raise
        if not any(s in str(exc).lower() for s in ("not a database", "malformed", "corrupt")):
            raise
        return
    raise ValueError(_local_text('backup_cli.damaged'))


def operation(args, db):
    rescue = db is None
    if args.command.endswith("preview"):
        data, proof = backups.preview(db, args.id)
        if not data["blockers"]:
            data["proof"] = proof
        data["notice"] = (_local_text('backup_cli.operation')
                          if rescue else _local_text('backup_cli.operation_2'))
        return data
    result = backups.restore(db, args.id, args.proof, args.confirm)
    return dict(result, state="paused", rescue=rescue)


def run(args):
    ledger.actor()
    if args.command == "list":
        return backups.listing(limit=None)
    if args.command == "create":
        with closing(ledger.connect()) as db:
            return backups.create(db, "upgrade" if args.upgrade else "manual")
    with offline():
        if args.command.startswith("rescue"):
            damaged()
            return operation(args, None)
        with closing(ledger.connect()) as db:
            return operation(args, db)


def main(argv):
    parser = argparse.ArgumentParser(prog="desk.py backup", description=_local_text('backup_cli.main'))
    subs = parser.add_subparsers(dest="command", required=True)
    subs.add_parser("list", help=_local_text('backup_cli.main_2'))
    subs.add_parser("create", help=_local_text('backup_cli.main_9')).add_argument("--upgrade", action="store_true", help=_local_text('backup_cli.main_3'))
    for name, detail in (("preview",_local_text('backup_cli.main_4')), ("restore",_local_text('backup_cli.main_5')),
                         ("rescue-preview",_local_text('backup_cli.main_6')), ("rescue",_local_text('backup_cli.main_7'))):
        cmd = subs.add_parser(name, help=detail, allow_abbrev=False)
        cmd.add_argument("id", help=_local_text('backup_cli.main_8'))
        if not name.endswith("preview"):
            cmd.add_argument("--proof", required=True, help=_local_text('backup_cli.main_10'))
            cmd.add_argument("--confirm", required=True, help=_local_text('backup_cli.main_11'))
    try:
        print(json.dumps(run(parser.parse_args(argv)), ensure_ascii=False, indent=2))
    except backups.RestoreUnconfirmed as exc:
        safety = _local_text('backup_cli.main_12') + exc.safety["id"] if exc.safety else ""
        parser.exit(1, str(exc) + safety + "\n")
    except backups.RestoreNotInstalled as exc:
        parser.error(str(exc))
    except backups.ERRORS as exc:
        parser.error(str(exc) if isinstance(exc,ValueError) else _local_text('backup_cli.main_13'))
