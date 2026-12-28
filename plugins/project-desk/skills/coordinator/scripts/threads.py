"""Short-lived, local history and directory connections."""
from desk_catalog import native as _local_text
from contextlib import contextmanager, ExitStack
import json
import os
from pathlib import Path
import re
import selectors
import shutil
import sqlite3
import stat
import subprocess
import threading
import time

import stdio_transport
from stdio_transport import budget

THREAD_ID = re.compile(r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}", re.I)
MAC_CLI = "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"


def client_env():
    return {k:v for k,v in os.environ.items() if k not in ("GH_TOKEN","GITHUB_TOKEN")}


def _responses(process, deadline=None):
    # Read bytes, rather than selecting buffered text streams with unread lines.
    deadline = deadline or stdio_transport.Deadline(10)
    pending = b""
    with selectors.DefaultSelector() as selector:
        selector.register(process.stdout, selectors.EVENT_READ)
        while True:
            deadline.ready(selector)
            chunk = os.read(process.stdout.fileno(), 65536)
            if not chunk:
                raise EOFError
            pending += chunk
            if len(pending) > 16 * 1024 * 1024:
                raise ValueError(_local_text('threads.responses'))
            while b"\n" in pending:
                deadline.remaining()
                raw, pending = pending.split(b"\n", 1)
                message = json.loads(raw)
                if "id" in message and "method" not in message:
                    yield message


def client(process, experimental=False, deadline=None):
    deadline = deadline or stdio_transport.Deadline(10)
    responses = _responses(process, deadline)
    failed = False

    def send(method, params, number=None):
        nonlocal failed
        if failed:
            raise stdio_transport.Unconfirmed()
        msg = dict(method=method, params=params)
        if number is not None:
            msg["id"] = number
        failed = True
        deadline.remaining()
        stdio_transport.write(process.stdin, (json.dumps(msg) + "\n").encode(), deadline)
        if number is None:
            failed = False
            return
        try:
            answer = next(responses)
        except (EOFError, OSError, StopIteration) as err:
            raise stdio_transport.Unconfirmed() from err
        if answer["id"] != number:
            raise ReplyMismatch()
        failed = False
        if "error" in answer:
            raise ValueError(_local_text('threads.send'))
        return answer["result"]

    send("initialize", {"clientInfo": {"name": "project_desk", "title": "Project Desk",
                        "version": "0.50.1"},
                        "capabilities": {"experimentalApi": experimental}}, 1)
    send("initialized", {})
    return send


class DirectoryConflict(ValueError):
    """A contradictory identity is not a temporary loss of visibility."""


class MissingCoordinator(DirectoryConflict):
    """Directory available, but this account cannot see the designated owner."""


class ReplyMismatch(stdio_transport.Unconfirmed):
    """Do not retry a response for a different request, even on a read."""


class DirectoryBusy(ValueError):
    """The zero-wait owner reader raced a transaction."""


class Directory(dict):
    """The native project used for this check travels with its ID-to-label map."""
    account_project = ...


class _OwnerReader:
    """Reuse zero-wait readers of one file, never the owner or a transaction."""
    def __init__(self):
        self.lock = threading.Lock()
        self.identity = None
        self.header = None
        self.readers = {}

    def close(self):
        for db in self.readers.values():
            db.close()
        self.readers.clear()
        if self.header is not None:
            os.close(self.header)
            self.header = None
        self.identity = None

    def _connection(self, path, mode):
        if mode not in self.readers:
            db = sqlite3.connect(path.as_uri()+"?mode="+mode, uri=True, timeout=0,
                                 isolation_level=None, check_same_thread=False)
            try:
                db.execute("PRAGMA trusted_schema=OFF")
                db.execute("PRAGMA query_only=ON")
                if db.execute("PRAGMA query_only").fetchone() != (1,):
                    raise ValueError(_local_text('threads.connection_2'))
            except Exception:
                db.close()
                raise
            self.readers[mode] = db
        return self.readers[mode]

    def read(self, path, root):
        import ledger
        with self.lock:
            info = path.lstat()
            if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or path.parent.is_symlink()
                    or not os.access(path, os.R_OK)):
                raise DirectoryConflict(_local_text('threads.read'))
            identity = (os.getpid(), path, info.st_dev, info.st_ino)
            if identity != self.identity:
                self.close()
                # Closing an unrelated file descriptor for a live SQLite file
                # can drop POSIX locks. Keep one header descriptor per board.
                self.header = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
                self.identity = identity
            # A checkpointed WAL may have no sidecars. Don't let SQLite
            # create them just to determine the owner.
            header = os.pread(self.header, 20, 0)
            if (not os.path.samestat(info, os.fstat(self.header))
                    or header[:16] != b"SQLite format 3\0" or header[18:] != b"\x01\x01"
                    or any(os.path.lexists(str(path)+suffix) for suffix in ("-wal", "-shm"))):
                raise ValueError(_local_text('threads.read_2'))
            # On macOS a mode=ro descriptor holding a shared lock can break
            # another connection's BEGIN IMMEDIATE. Use the ledger's existing-
            # file mode on clean rollback boards only. query_only alone would
            # allow SQLite to roll back a hot journal, so never use it there.
            journal = str(path) + "-journal"
            writable = info.st_mode & 0o222 and os.access(path, os.W_OK)
            mode = "rw" if writable and not os.path.lexists(journal) else "ro"
            with self._connection(path, mode) as db:
                db.execute("BEGIN")
                if mode == "rw" and os.path.lexists(journal):
                    raise DirectoryBusy(_local_text('threads.read_2'))
                if ledger.meta(db, "root") not in (None, str(root)):
                    raise DirectoryConflict(_local_text('threads.read_3'))
                owner = ledger.meta(db, "coordinator") or ledger.actor()
                current = path.lstat()
                if (not os.path.samestat(info, current) or current.st_nlink != 1 or path.parent.is_symlink()):
                    raise DirectoryConflict(_local_text('threads.read'))
                return owner


_owner_reader = _OwnerReader()


def close_owner_reader():
    with _owner_reader.lock:
        _owner_reader.close()


def _owner(root):
    # A CLI caller may be the worker, and a panel started by a terminal has no
    # CODEX_THREAD_ID. Neither is evidence of the board's registered owner.
    import ledger
    path = root / ledger.DB
    if path.parent.is_symlink() or path.is_symlink():
        raise DirectoryConflict(_local_text('threads.owner'))
    if path.exists() and path.stat().st_size:
        if not path.is_file() or path.stat().st_nlink != 1:
            raise DirectoryConflict(_local_text('threads.owner'))
        try:
            return _owner_reader.read(path, root)
        except (sqlite3.Error, OSError) as error:
            if isinstance(error, sqlite3.OperationalError) and str(error) in (
                    "database is locked", "database table is locked"):
                raise DirectoryBusy(_local_text('threads.owner_2')) from None
            raise ValueError(_local_text('threads.owner_2')) from None
    # Setup and isolated native probes can run before a board exists.
    return os.getenv("CODEX_THREAD_ID") or None


def independent(info):
    return (not info.get("attachedToThreadId") and not info.get("parentThreadId")
            and ("source" not in info or info["source"] in ("cli", "vscode", "appServer")))


def _list(send, root, archived=False, *, only=None, account_project=..., owner=None):
    result, projects, cursor = Directory(), {}, None
    strict = account_project is not ...
    if not strict and only is None:
        owner = owner or _owner(root)
        if archived and owner:
            # An archived directory does not contain the active Coordinator.
            account_project = _list(send, root, owner=owner).account_project
    filters = {} if only is None else dict(includedThreadIds=[only])
    # Request zero is reserved for single-member verification before section RPCs.
    for number in (range(2, 102) if only is None else (0,)):
        page = send("thread/list", dict(cwd=str(root), limit=100 if only is None else 1, cursor=cursor,
                    modelProviders=[], sourceKinds=["cli", "vscode", "appServer"],
                    useStateDbOnly=True, currentAccountOnly=True, archived=archived, **filters), number)
        if only is not None and (page.get("nextCursor") or len(page["data"]) != 1
                                 or page["data"][0]["id"] != only):
            raise DirectoryConflict(_local_text('threads.list_2'))
        for item in page["data"]:
            if not independent(item) or (strict and not item.get("source")):
                continue
            tid = item["id"]
            path = Path(item.get("cwd") or "")
            if (isinstance(tid, str) and THREAD_ID.fullmatch(tid) and path.is_absolute() and path.resolve() == root
                    and item.get("archived", archived) is archived and not item.get("ephemeral")):
                if tid in projects:
                    raise DirectoryConflict(_local_text('threads.list_5'))
                projects[tid] = item.get("projectId")
                result[tid] = (item.get("name") or "").strip()[:160]
        cursor = page.get("nextCursor")
        if not cursor:
            break
    else:
        raise ValueError(_local_text('threads.list'))
    # Wait for all pages. A worker can precede the owner and two different
    # native projects can use exactly the same working directory.
    if only is not None and not strict and (owner or "projectId" in page["data"][0]):
        owner = owner or _owner(root)
        if owner and owner != only:
            account_project = _list(send, root, only=owner, owner=owner).account_project
    if account_project is ... and owner:
        if owner not in projects:
            raise MissingCoordinator(_local_text('threads.list_3'))
        account_project = projects[owner]
    if account_project is not ...:
        if account_project is not None and (not isinstance(account_project, str) or not account_project.strip()):
            raise DirectoryConflict(_local_text('threads.list_4'))
        for tid, project in projects.items():
            if project != account_project:
                del result[tid]
    result.account_project = account_project
    return result


@contextmanager
def connection(experimental=False):
    deadline = stdio_transport.Deadline(10)
    deadline.remaining()
    binary = shutil.which("codex") or MAC_CLI
    try:
        process = subprocess.Popen([binary, "app-server", "--stdio"], stdin=subprocess.PIPE,
                                   stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=client_env())
        try:
            yield client(process, experimental, deadline)
        finally:
            try:
                stdio_transport.reap(process)
            finally:
                process.stdout.close()
    except (OSError, EOFError, KeyError, TypeError, AttributeError, RuntimeError) as err:
        raise ValueError(_local_text('threads.connection')) from err


@contextmanager
def directory_connection(archived=False, *, owner=None):
    """Reopen once on a transient read failure, before exposing the connection.

    Each attempt starts at page one. The RPC deadline and any shorter caller
    budget include both attempts. Nothing after the yield can be retried.
    """
    root = Path.cwd()
    with ExitStack() as stack:
        with budget(10):
            deadline = stdio_transport.Deadline(10)
            for attempt in range(2):
                deadline.remaining()
                if Path.cwd() != root:
                    raise DirectoryConflict(_local_text('threads.read_3'))
                try:
                    send = stack.enter_context(connection(experimental=True))
                    members = _list(send, root, archived, owner=owner)
                    break
                except ReplyMismatch:
                    raise
                except (DirectoryBusy, stdio_transport.Unconfirmed, EOFError, TimeoutError):
                    if attempt:
                        raise
                    stack.close()
                    time.sleep(min(.04, deadline.remaining()))
            deadline.remaining()
        yield send, members


def project_threads(archived=False, *, owner=None):
    with directory_connection(archived, owner=owner) as (_, members):
        return members
