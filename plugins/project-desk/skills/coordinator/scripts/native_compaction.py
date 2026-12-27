"""Explicit, project-only Codex compaction defaults. No session or model calls."""
from desk_catalog import native as _local_text
import hashlib
import os
from pathlib import Path
import sqlite3
import stat

import ledger
import plugin_scope as scope
import threads
import window_limits


LIMIT = "model_auto_compact_token_limit"
SCOPE = "model_auto_compact_token_limit_scope"
PERCENT = "model_post_turn_compact_threshold_percent"
KEYS = (LIMIT, SCOPE, PERCENT)
MARK = b"# Project Desk auto-compaction "
END = b"# End Project Desk auto-compaction"
CONFLICT = _local_text('native_compaction.labels')
VERIFY = _local_text('native_compaction.labels_2')
BACKUP = _local_text('native_compaction.labels_3')
RESTORED = _local_text('native_compaction.labels_4')
UNCERTAIN = _local_text('native_compaction.labels_5')
ERRORS = (ValueError, OSError, EOFError, RuntimeError, TypeError, KeyError, AttributeError, sqlite3.Error)


def _values(config):
    # Never send raw native settings, layer names, errors or paths to the UI.
    if not isinstance(config, dict):
        raise ValueError
    result = {}
    for key in KEYS:
        value = config.get(key)
        if value is None:
            continue
        if key == SCOPE:
            if value not in ("total", "body_after_prefix"):
                raise ValueError
        elif type(value) is not int or not 0 <= value < 2**53:
            raise ValueError
        result[key] = value
    return result


def _native(owner, folder):
    """Ask a fresh Codex process, never a writer already holding a thread."""
    root = Path.cwd()
    try:
        with threads.connection(experimental=True) as send:
            members = threads._list(send, root, only=owner, owner=owner)
            if owner not in members:
                raise ValueError
            response = send("config/read", dict(cwd=str(root), includeLayers=True), 245)
        merged = response["config"]
        trust = (merged.get("projects") or {}).get(str(root), {}).get("trust_level")
        if trust is not None and trust != "trusted":
            raise ValueError
        layers = [item for item in response["layers"] if item["name"]["type"] == "project"
                  and item["name"]["dotCodexFolder"] == str(root / scope.FOLDER)]
        if folder:
            layer, = layers
            if layer.get("disabledReason") is not None:
                raise ValueError
            local = _values(layer["config"])
        else:
            if layers or trust != "trusted":
                raise ValueError
            local = {}
        return members.account_project, local, _values(merged), window_limits.facts(merged)
    except ERRORS:
        raise ValueError(VERIFY) from None


def _block(values, newline):
    if not values:
        return b""
    if (set(values) == {LIMIT, SCOPE} and values[SCOPE] == "total"
            and 4096 <= values[LIMIT] <= 2000000):
        lines = [f"{LIMIT} = {values[LIMIT]}", f'{SCOPE} = "total"']
    elif set(values) == {PERCENT} and 10 <= values[PERCENT] <= 99:
        lines = [f"{PERCENT} = {values[PERCENT]}"]
    else:
        raise ValueError(CONFLICT)
    body = newline.join(line.encode("ascii") for line in lines)
    return newline.join((MARK + hashlib.sha256(body).hexdigest().encode(), body, END, b""))


def _split(raw, values):
    # Only replace a canonical prefix that agrees with the native TOML parser.
    # Never search and replace a key inside a table, string or user comment.
    if MARK not in raw and END not in raw:
        return False, raw
    newline = b"\r\n" if raw.partition(b"\n")[0].endswith(b"\r") else b"\n"
    prefix = _block(values, newline)
    if not prefix or not raw.startswith(prefix) or raw.count(MARK) != 1 or raw.count(END) != 1:
        raise ValueError(CONFLICT)
    return True, raw[len(prefix):]


def _snapshot():
    try:
        before = scope._snapshot()
        if before[2].startswith(b"\xef\xbb\xbf") or b"\0" in before[2]:
            raise ValueError
        before[2].decode("utf-8")
        return before
    except (OSError, RuntimeError, UnicodeError, ValueError):
        raise ValueError(scope.UNSAFE) from None


def _inspect(db, server, revision):
    if server is None:
        raise ValueError(VERIFY)
    board = scope._guard(db, server, True)
    before = _snapshot()
    project, local, merged, window = _native(board[0], before[0] is not None)
    if _snapshot() != before or scope._guard(db, server, True) != board:
        raise ValueError(scope.STALE)
    managed, rest = _split(before[2], local)
    fingerprint = scope._revision((board, revision, project, local, merged, window,ledger.meta(db,"model-defaults")), before)
    result = dict(revision=revision, nativeRevision=fingerprint, managed=managed, local=local, effective=merged,
                  windowFacts=window)
    return result, board, project, before, rest


def read(db, server, revision, thread=None):
    """Read on demand, never on a periodic project refresh."""
    result,board,project,before,_=_inspect(db,server,revision)
    result.update(window_limits.lookup(db,board[0],project,result.pop("windowFacts"),thread))
    if scope._guard(db,server,True)!=board or _snapshot()!=before:
        raise ValueError(scope.STALE)
    return result


def _backup(before):
    """Private, content-addressed local copies. Do not put TOML in SQLite."""
    if before[1] is None:
        return
    raw = before[2]
    name = hashlib.sha256(raw).hexdigest() + ".toml"
    try:
        directory = ledger.FOLDER / "context-backups"
        directory.mkdir(mode=0o700, exist_ok=True)
        fd = os.open(directory, scope.DIR)
        try:
            info = os.fstat(fd)
            if info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise ValueError
            try:
                output = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=fd)
            except FileExistsError:
                pass
            else:
                try:
                    with os.fdopen(output, "wb") as stream:
                        stream.write(raw)
                        stream.flush()
                        os.fsync(stream.fileno())
                    os.fsync(fd)
                except OSError:
                    os.unlink(name, dir_fd=fd)
                    raise
            with os.fdopen(os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd), "rb") as copy:
                item = os.fstat(copy.fileno())
                if (not stat.S_ISREG(item.st_mode) or item.st_uid != os.getuid() or item.st_nlink != 1
                        or item.st_mode & 0o077 or copy.read(scope.LIMIT + 1) != raw):
                    raise ValueError
        finally:
            os.close(fd)
    except (OSError, ValueError):
        raise ValueError(BACKUP) from None


def _restore(before, published):
    if _snapshot() != published:
        raise ValueError(scope.STALE)
    if before[1] is not None:
        scope._write(published, before[2])
    else:
        # A failed first installation must not leave a live project override.
        folder = os.open(scope.FOLDER, scope.DIR)
        try:
            entry = os.stat(scope.FILE, dir_fd=folder, follow_symlinks=False)
            if ((entry.st_dev, entry.st_ino) != (published[0][0], published[1][0])
                    or _snapshot() != published):
                raise ValueError(scope.STALE)
            os.unlink(scope.FILE, dir_fd=folder)
            os.fsync(folder)
        finally:
            os.close(folder)
        if before[0] is None:
            try:
                scope.FOLDER.rmdir()  # Only when still empty.
            except OSError:
                pass


def apply(db, server, revision, fingerprint, target):
    """Commit a staged Desk policy only after verifying the native readback.

    Both the settings revision and the config read must still be current. A
    concurrent editor's changes always win over automatic compensation.
    """
    if not db.in_transaction or not isinstance(fingerprint, str):
        raise ValueError(scope.STALE)
    view, board, project, before, rest = _inspect(db, server, revision)
    if view["nativeRevision"] != fingerprint:
        raise ValueError(scope.STALE)
    if view["local"] and not view["managed"]:
        if view["local"] != target:
            raise ValueError(CONFLICT)
        data = before[2]  # A matching manual setting still belongs to its author.
    else:
        newline = b"\r\n" if b"\r\n" in before[2] else b"\n"
        data = _block(target, newline) + rest
    if len(data) > scope.LIMIT:
        raise ValueError(scope.UNSAFE)
    if data == before[2]:
        if any(view["effective"].get(k) != v for k, v in target.items()):
            raise ValueError(VERIFY)
        return dict(changed=False, backedUp=False, effective=view["effective"])

    if before[1] and not before[1][2] & stat.S_IWUSR:
        raise ValueError(scope.UNSAFE)
    _backup(before)
    if scope._guard(db, server, True) != board or _snapshot() != before:
        raise ValueError(scope.STALE)
    published = None
    try:
        published = scope._write(before, data)
        account, local, merged, window = _native(board[0], True)
        if (account != project or window!=view["windowFacts"] or local != target or any(merged.get(k) != v for k, v in target.items())
                or scope._guard(db, server, True) != board or _snapshot() != published):
            raise ValueError(VERIFY)
        db.commit()
        return dict(changed=True, backedUp=before[1] is not None, effective=merged)
    except ERRORS:
        try:
            if published is not None:
                _restore(before, published)
            elif _snapshot() != before:
                raise ValueError
        except ERRORS:
            raise ValueError(UNCERTAIN) from None
        raise ValueError(RESTORED) from None
