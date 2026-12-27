"""A stable entry and separate basic and Coordinator capabilities per service.

The local socket and CODEX_THREAD_ID distinguish trusted launch paths. They
do not sandbox processes running under the same macOS account, which can
read the board and set their own environment.
"""
from desk_catalog import native as _local_text
import fcntl
import hashlib
import os
from pathlib import Path
import re
import secrets
import socket
import socketserver
import sqlite3
import threading
import time
from contextlib import contextmanager
from ledger import FOLDER, actor

CONTROL = FOLDER / "panel.sock"


def address():
    slug = hashlib.sha256(os.fsencode(Path.cwd())).hexdigest()[:16]
    return 18000 + int(slug, 16) % 27000, "/overview/" + slug


class Access:
    """Only the local launcher can mint short-lived, single-use tickets."""
    def __init__(self):
        self.session = secrets.token_hex(16)
        self.key = secrets.token_urlsafe(32)
        self.basic_key = secrets.token_urlsafe(32)
        self.lock = threading.Lock()
        self.tickets = {}
        self.reloads = {}

    def reload_receipt(self, scope, previous=None):
        """Issue or rotate a one-use tab return receipt within this service only."""
        with self.lock:
            now, steady = time.time(), time.monotonic()
            self.reloads = {k:v for k,v in self.reloads.items()
                            if 0 <= now-v[0] < 86400 and 0 <= steady-v[1] < 86400}
            if previous is not None:
                if not isinstance(previous,str) or not previous.isascii():
                    return None
                digest = hashlib.sha256(previous.encode()).digest()
                record = self.reloads.pop(digest,None)
                if record is None or record[2] != scope:
                    return None
            if len(self.reloads)>=128:
                self.reloads.pop(next(iter(self.reloads)))
            receipt = secrets.token_urlsafe(32)
            self.reloads[hashlib.sha256(receipt.encode()).digest()] = (now,steady,scope)
            return receipt

    def authorized(self, token):
        return (isinstance(token, str) and token.isascii()
                and (secrets.compare_digest(token, self.basic_key) or self.can_edit(token)))

    def can_edit(self, token):
        return isinstance(token, str) and token.isascii() and secrets.compare_digest(token, self.key)

    def ticket(self, manual):
        if type(manual) is not bool:
            raise ValueError(_local_text('launcher.ticket'))
        with self.lock:
            now = time.monotonic()
            self.tickets = {k: v for k, v in self.tickets.items() if now < v[0]}
            for _ in range(8):
                token = f"{secrets.randbelow(10**9):09d}" if manual else secrets.token_urlsafe(32)
                if token not in self.tickets and not self.authorized(token):
                    self.tickets[token] = (now + 180, 5, manual)
                    return token
            raise ValueError(_local_text('launcher.ticket_2'))

    def redeem(self, token):
        if not isinstance(token, str) or not token.isascii():
            return None
        with self.lock:
            item = self.tickets.pop(token, None)
            if item and item[0] > time.monotonic():
                return self.basic_key if item[2] else self.key
            if len(token) == 9:
                for key, (expiry, attempts, manual) in list(self.tickets.items()):
                    if manual:
                        if attempts <= 1:
                            del self.tickets[key]
                        else:
                            self.tickets[key] = (expiry, attempts - 1, True)
            return None


def announce(entry, manual, ticket):
    if manual:
        print(_local_text('launcher.announce'))
        print(entry)
        print(_local_text('launcher.announce_2') + ticket, flush=True)
    else:
        print(entry + "#" + ticket, flush=True)


# Version the private handshake so reusing an earlier shared-key service
# cannot silently turn a manual pairing into an editing capability.
_BASIC = b"PD2 basic"
_COORDINATOR = b"PD2 coordinator "
_OK = b"PD2 ticket "
_MANUAL_ONLY = b"PD2 manual-only"
_RESTART = _local_text('launcher.labels')


def _message(sock):
    data = bytearray()
    while len(data) < 128:
        chunk = sock.recv(128 - len(data))
        if not chunk:
            return bytes(data)
        data.extend(chunk)
    return b""


class LocalLaunch(socketserver.BaseRequestHandler):
    def handle(self):
        self.request.settimeout(2)
        panel = self.server.panel
        try:
            request = _message(self.request)
            if request.startswith(b"PD3 "):
                if (getattr(panel,"guard",None) and self.server.initial_actor==panel.owner==actor()
                        and self.server.check()==panel.owner):
                    for action in ("restart","stop"):
                        if request==b"PD3 "+action.encode()+b" "+panel.owner.encode():
                            panel.guard.request(panel,action)
                            self.request.sendall(b"accepted")
                return
            if request.startswith(b"notice "):
                # A one-way visual hint only. Never return a ticket, change
                # project state, resolve an approval or extend the session.
                match = re.fullmatch(rb"notice (ask|clear) ([0-9a-f-]{36}) ([0-9a-f-]{36})", request)
                if match:
                    panel.chats.notice(*(part.decode("ascii") for part in match.groups()))
                return
            manual = request == _BASIC
            if not manual and request != _COORDINATOR + panel.owner.encode("ascii"):
                return
            if self.server.check() != panel.owner:
                return
            if not manual:
                if self.server.initial_actor is None:
                    self.request.sendall(_MANUAL_ONLY)
                    return
                if self.server.initial_actor != panel.owner or actor() != panel.owner:
                    return
            self.request.sendall(_OK + panel.access.ticket(manual).encode("ascii"))
            panel.last = time.monotonic()
        except (OSError, ValueError, sqlite3.Error):
            # Changed membership, an old client or a dropped local connection.
            return


def _reuse(manual, caller):
    request = _BASIC if manual else _COORDINATOR + caller.encode("ascii")
    try:
        with socket.socket(socket.AF_UNIX) as client:
            client.settimeout(3)
            client.connect(str(CONTROL))
            client.sendall(request)
            client.shutdown(socket.SHUT_WR)
            reply = _message(client)
    except OSError:
        raise ValueError(_RESTART) from None
    if reply == _MANUAL_ONLY:
        raise ValueError(_local_text('launcher.reuse'))
    pattern = rb"[0-9]{9}" if manual else rb"[A-Za-z0-9_-]{43}"
    if not re.fullmatch(_OK + pattern, reply):
        raise ValueError(_RESTART)
    return reply[len(_OK):].decode("ascii")


@contextmanager
def local_socket(panel,check,caller):
    if CONTROL.is_socket():
        CONTROL.unlink()
    with socketserver.UnixStreamServer(str(CONTROL), LocalLaunch) as local:
        bound=CONTROL.lstat()
        os.chmod(CONTROL,0o600)
        local.panel, local.check, local.initial_actor=panel,check,caller
        thread=threading.Thread(target=local.serve_forever,args=(0.1,),daemon=True)
        thread.start()
        try:
            if check()!=panel.owner:
                raise ValueError(_RESTART)
            yield
        finally:
            local.shutdown()
            if CONTROL.is_socket() and os.path.samestat(bound,CONTROL.lstat()):
                CONTROL.unlink(missing_ok=True)


@contextmanager
def instance(manual, make_server, check):
    # Relative Unix socket keeps long project paths within the macOS socket limit.
    owner = check()
    caller = actor() if os.getenv("CODEX_THREAD_ID") else None
    if not owner or (caller != owner and (caller is not None or not manual)):
        raise ValueError(_local_text('launcher.instance'))
    port, path = address()
    entry = f"http://127.0.0.1:{port}{path}"
    if FOLDER.stat().st_mode & 0o077:
        raise ValueError(_local_text('launcher.instance_2'))
    fd = os.open(FOLDER / "panel.lock", os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW, 0o600)
    with os.fdopen(fd, "r+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            announce(entry, manual, _reuse(manual, caller))
            yield None
            return
        if (FOLDER/"panel-exit.json").is_file():
            import panel_upgrade
            panel_upgrade.take(FOLDER/"panel-exit.json",cancel=True)
        with make_server(port) as panel:
            panel.owner = owner
            with local_socket(panel,check,caller):
                announce(entry, manual, panel.access.ticket(manual))
                yield panel
