"""Manage only Project Desk's enabled flag at the current board root."""
from desk_catalog import native as _local_text
from contextlib import closing
import hashlib
import io
import os
from pathlib import Path
import re
import secrets
import sqlite3
import stat
import sys

import ledger
import lifecycle
import threads

PLUGIN = "project-desk@desk-local"
FOLDER, FILE = Path(".codex"), "config.toml"
LIMIT = 1024 * 1024
DIR = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
INVALID = _local_text('plugin_scope.labels')
UNSAFE = _local_text('plugin_scope.labels_2')
STALE = _local_text('plugin_scope.labels_3')
TRUST = _local_text('plugin_scope.labels_4')
HEADER = re.compile(r"""^[ \t]*\[[ \t]*(?:plugins|'plugins'|"plugins")[ \t]*\.[ \t]*(['"])project-desk@desk-local\1[ \t]*\][ \t]*(?:#.*)?$""")
FLAG = re.compile(r"""^[ \t]*(?:enabled|'enabled'|"enabled")[ \t]*=[ \t]*(true|false)[ \t]*(?:#.*)?$""")


def _snapshot():
    """No mkdir on read. Reject redirects, including hard links and Codex home."""
    target = FOLDER.absolute()
    if (Path.cwd() == Path.home().resolve() or
            target == Path(os.environ.get("CODEX_HOME") or Path.home() / FOLDER).resolve()):
        raise ValueError(UNSAFE)
    try:
        folder = os.open(FOLDER, DIR)
    except FileNotFoundError:
        return None, None, b""
    try:
        info = os.fstat(folder)
        if info.st_uid != os.getuid() or info.st_mode & 0o022:
            raise ValueError(UNSAFE)
        directory = info.st_dev, info.st_ino
        try:
            entry = os.stat(FILE, dir_fd=folder, follow_symlinks=False)
        except FileNotFoundError:
            return directory, None, b""
        if (not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1 or entry.st_size > LIMIT
                or entry.st_uid != os.getuid() or stat.S_IMODE(entry.st_mode) & 0o7022):
            raise ValueError(UNSAFE)
        with os.fdopen(os.open(FILE, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder), "rb") as source:
            if not os.path.samestat(os.fstat(source.fileno()), entry):
                raise ValueError(STALE)
            data = source.read(LIMIT + 1)
            if len(data) != entry.st_size:
                raise ValueError(STALE)
        return directory, (entry.st_ino, entry.st_ctime_ns, stat.S_IMODE(entry.st_mode)), data
    finally:
        os.close(folder)


def _native(owner, has_folder):
    """Verify the actor and expose only this plugin’s project table and personal flag."""
    root = Path.cwd()
    try:
        with threads.connection(experimental=True) as send:
            verified = threads._list(send, root, only=owner, owner=owner)
            if owner not in verified:
                raise ValueError
            reply = send("config/read", dict(cwd=str(root), includeLayers=True), 246)
        default = None
        for source in reply["layers"]:
            if source["name"]["type"] == "user" and source.get("disabledReason") is None:
                flag = source["config"].get("plugins", {}).get(PLUGIN, {}).get("enabled")
                if type(flag) is bool:
                    default = flag
        layers = [layer for layer in reply["layers"] if layer["name"]["type"] == "project"
                  and layer["name"]["dotCodexFolder"] == str(root / FOLDER)]
        if not has_folder:
            if layers or reply["config"]["projects"][str(root)]["trust_level"] != "trusted":
                raise ValueError
            return None, default, verified
        layer, = layers
        if layer.get("disabledReason") is not None:
            raise ValueError
        plugins = layer["config"].get("plugins", {})
        if not isinstance(plugins, dict):
            raise ValueError
        return plugins.get(PLUGIN), default, verified
    except (ValueError, OSError, EOFError, TypeError, KeyError, AttributeError):
        raise ValueError(TRUST) from None


def _edit(raw, table, enabled):
    # Codex verified TOML syntax. Edit only an ordinary table and a literal
    # boolean, never a lookalike in a multiline string, inline map or comment.
    source = raw.decode("utf-8")
    if (source.startswith("\ufeff") or '"""' in source or "'''" in source or "\0" in source or
            re.search(r"""(?m)^[ \t]*(?:(?:plugins|'plugins'|"plugins")[ \t]*=|"[^"\n]*\\)""", source)):
        raise ValueError(UNSAFE)
    if table is not None and (not isinstance(table, dict) or
                              "enabled" in table and type(table["enabled"]) is not bool):
        raise ValueError(UNSAFE)
    newline = "\r\n" if "\r\n" in source else "\n"
    position = span = None
    offset = 0
    inside = False
    # TOML uses LF/CRLF only. Unicode line separators can occur in comments.
    for line in io.StringIO(source):
        body = line.rstrip("\r\n")
        if body.lstrip(" \t").startswith("["):
            inside = HEADER.fullmatch(body) is not None
            if inside:
                if position is not None:
                    raise ValueError(UNSAFE)
                position = offset + len(line)
        elif inside:
            flag = FLAG.fullmatch(body)
            if flag:
                if span is not None:
                    raise ValueError(UNSAFE)
                span = offset + flag.start(1), offset + flag.end(1)
        offset += len(line)
    current = (table or {}).get("enabled")
    if ((position is None) != (table is None) or
            (span is not None) != (current is not None) or
            span and (source[slice(*span)] == "true") is not current):
        raise ValueError(UNSAFE)
    if enabled is None or current is enabled:
        return current, raw
    value = "true" if enabled else "false"
    if span:
        result = source[:span[0]] + value + source[span[1]:]
    else:
        if position is None:
            position = len(source)
        prefix, suffix = source[:position], source[position:]
        if prefix and not prefix.endswith("\n"):
            prefix += newline
        if table is None:
            prefix += f'[plugins."{PLUGIN}"]' + newline
        result = prefix + "enabled = " + value + newline + suffix
    data = result.encode("utf-8")
    if len(data) > LIMIT:
        raise ValueError(UNSAFE)
    return current, data


def _write(before, data):
    directory, entry, old = before
    if entry and not entry[2] & stat.S_IWUSR:
        raise ValueError(UNSAFE)
    if directory is None:
        FOLDER.mkdir(mode=0o700)
    folder = os.open(FOLDER, DIR)
    try:
        info = os.fstat(folder)
        identity = info.st_dev, info.st_ino
        if directory is not None and identity != directory:
            raise ValueError(STALE)
        tmp = ".desk-" + secrets.token_hex(16)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600, dir_fd=folder)
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
                f.flush()
                if entry:
                    os.fchmod(fd, entry[2])
                os.fsync(fd)
                staged = os.fstat(fd)
            if (_snapshot() != (identity, entry, old) or staged.st_nlink != 1 or
                    not os.path.samestat(staged, os.stat(tmp, dir_fd=folder, follow_symlinks=False))):
                raise ValueError(STALE)
            if entry:
                os.replace(tmp, FILE, src_dir_fd=folder, dst_dir_fd=folder)
                tmp = None
            else:
                # Publish a new file only if the destination is still absent.
                os.link(tmp, FILE, src_dir_fd=folder, dst_dir_fd=folder, follow_symlinks=False)
        finally:
            if tmp is not None:
                os.unlink(tmp, dir_fd=folder)
    finally:
        os.close(folder)
    after = _snapshot()
    if after[0] != identity or after[2] != data:
        raise ValueError(STALE)
    return after


def _guard(db, server, editor):
    if server is not None:
        server.lifecycle._admin(db, server, editor)
    else:
        ledger.check_root(db)
        if os.getenv("CODEX_THREAD_ID"):
            ledger.require_lead(db)
    ledger.require_active(db)
    owner = ledger.meta(db, "coordinator")
    if not owner or not threads.THREAD_ID.fullmatch(owner):
        raise ValueError(TRUST)
    return owner, lifecycle._board(db), ledger.meta(db, "project-revision")


def _revision(board, snapshot):
    return hashlib.sha256(repr((board, snapshot[:2])).encode() + snapshot[2]).hexdigest()


def _run(db, server, editor, enabled, revision):
    board = _guard(db, server, editor)
    try:
        before = _snapshot()
        token = _revision(board, before)
        if revision is not None and revision != token:
            raise ValueError(STALE)
        table, default, _ = _native(board[0], before[0] is not None)
        current, data = _edit(before[2], table, enabled)
        # Serialize panel and recovery writes without a DB lock during native RPC.
        db.execute("BEGIN" if enabled is None else "BEGIN IMMEDIATE")
        if _guard(db, server, editor) != board or _snapshot() != before:
            raise ValueError(STALE)
        if data != before[2]:
            token = _revision(board, _write(before, data))
            current = enabled
        return dict(enabled=current, revision=token, globalEnabled=default)
    except (OSError, UnicodeError, RuntimeError):
        raise ValueError(UNSAFE) from None


def process(db, request, server, editor):
    if server is None or not editor:
        raise ValueError(INVALID)
    if request == {"op": "plugin-scope-read"}:
        return _run(db, server, editor, None, None)
    if (request.get("op") != "plugin-scope-save" or set(request) != {"op", "enabled", "revision"}
            or type(request["enabled"]) is not bool or not isinstance(request["revision"], str)):
        raise ValueError(INVALID)
    return _run(db, server, editor, request["enabled"], request["revision"])


def main():
    if sys.argv[1:] != ["enable"]:
        raise SystemExit("Usage: python3 -B plugin_scope.py enable")
    try:
        with closing(ledger.connect()) as db, db:
            _run(db, None, False, True, None)
    except (OSError, sqlite3.Error, ValueError) as exc:
        raise SystemExit(str(exc) if isinstance(exc, ValueError) else UNSAFE) from None
    print(_local_text('plugin_scope.main'))


if __name__ == "__main__":
    main()
