"""A bounded, explicit handoff between two guarded installations.

The staging command uses a fresh, ordinary local Coordinator pairing with
the running service. It never reads another tab. Only a scoped verifier
can survive shutdown. A previous key cannot authorize a business action.
"""
from contextlib import closing
import hashlib
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sqlite3
import tempfile
import threading
import time

import away
import launcher
import lead_handoff
import ledger
import overview_view
import thread_pair
import threads

WINDOW = 600
INVALID = "Could not verify the upgrade handoff. Check the running version, project, and Coordinator."
EXPIRED = "The upgrade handoff ended. Pair again in the original tab."
BUSY = "Finish running work and check queued or uncertain operations before upgrading."


def _hash(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def _context(db):
    ledger.check_root(db)
    ledger.require_lead(db)
    ledger.require_active(db)
    if lead_handoff.pending(db):
        raise ValueError(INVALID)
    root = Path.cwd().stat()
    return _hash([away.scope(db, ledger.actor(), True), root.st_dev, root.st_ino, launcher.address(),
                  ledger.meta(db, "project-revision"), ledger.meta(db, "dispatch-mode")])


def build():
    # The verified package can move from staging into the plugin cache.
    import panel
    return overview_view.build(panel.ASSETS, panel.STATIC)


def package():
    scripts = Path(__file__).resolve().parent
    paths = [scripts.parents[2] / "plugin.json", *sorted(scripts.glob("*.py"))]
    return _hash([(p.name, hashlib.sha256(p.read_bytes()).hexdigest()) for p in paths if p.is_file()])


def _http(path, token=None, **payload):
    port, _ = launcher.address()
    host = "127.0.0.1:" + str(port)
    with closing(http.client.HTTPConnection("127.0.0.1", port, timeout=15)) as conn:
        if token is None:
            conn.request("GET", path)
        else:
            conn.request("POST", path, json.dumps(payload), {
                "X-Desk-Token": token, "Content-Type": "application/json", "Origin": "http://" + host})
        reply = conn.getresponse()
        if reply.status != 200:
            raise ValueError(INVALID)
        result = json.loads(reply.read())
        if not isinstance(result, dict):
            raise ValueError(INVALID)
        return result


def prepare(status):
    """Run from the destination package, before stopping the source guard."""
    if not status or status["state"] != "running" or status["port"] != launcher.address()[0]:
        raise ValueError(INVALID)
    with closing(ledger.connect()) as db:
        scope = _context(db)
    session = _http("/session")
    if not session.get("guarded") or session.get("recovery") or not re.fullmatch("[a-f0-9]{32}", session["session"]):
        raise ValueError(INVALID)
    # This is the existing Coordinator-only launch path, including the
    # original service's identity check. Manual pairing is never sufficient.
    ticket = launcher._reuse(False, ledger.actor())
    pair = _http("/api", ticket, op="pair", session=session["session"])
    if pair.get("canEdit") is not True or pair["key"] == pair["basicKey"]:
        raise ValueError(INVALID)
    view = _http("/api", pair["key"], op="snapshot", verify=True)
    target = build()
    if (view.get("unverified") or view.get("setup") or view.get("upgradePending")
            or view["coordinator"] != ledger.actor() or view["root"] != str(Path.cwd())
            or view["settings"]["canEdit"] is not True or view["lifecycle"]["state"] != "active"
            or view["lifecycle"]["guard"]["generation"] != status["generation"]
            or not re.fullmatch("[a-f0-9]{64}", view["overviewBuild"]) or view["overviewBuild"] == target):
        raise ValueError(INVALID)
    if (view["operations"]["running"] or view.get("launchIssues") or
            any(w.get("live", {}).get("pending") for w in view["workers"])):
        raise ValueError(BUSY)
    with closing(ledger.connect()) as db:
        if scope != _context(db) or view["away"]["scope"] != away.scope(db, ledger.actor(), True):
            raise ValueError(INVALID)
    directory = threads.project_threads(owner=ledger.actor())
    if not directory or ledger.actor() not in directory:
        raise ValueError(INVALID)
    fields = dict(session=session["session"], scope=scope, project=thread_pair._project(directory),
                  build=target, package=package(), issued=int(time.time()))
    return dict(fields, verifier=_hash([fields, pair["key"]]))


def _private(path):
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as f:
        entry = os.fstat(f.fileno())
        if (not stat.S_ISREG(entry.st_mode) or entry.st_nlink != 1 or entry.st_uid != os.getuid()
                or entry.st_mode & 0o077 or entry.st_size > 2048):
            raise ValueError(INVALID)
        value = json.load(f)
    if (not isinstance(value, dict) or value.get("reason") != "stopped" or value.get("exitCode") != 0
            or not os.path.samestat(entry, path.lstat())):
        raise ValueError(INVALID)
    return value


def _write(path, value):
    with tempfile.NamedTemporaryFile(mode="w", dir=ledger.FOLDER, delete=False) as f:
        json.dump(value, f)
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)


def seal(path, grant, previous):
    """Only a new, clean exit receipt from the guarded stop is eligible."""
    value = _private(path)
    if previous is not None and os.path.samestat(previous, path.lstat()):
        raise ValueError(INVALID)
    with closing(ledger.connect()) as db:
        if grant["scope"] != _context(db):
            raise ValueError(INVALID)
    _write(path, dict(value, upgrade=grant))


def valid(grant, db, target):
    return (isinstance(grant, dict) and set(grant) == {"session","scope","project","build","package","issued","verifier"}
            and type(grant["issued"]) is int and 0 <= time.time() - grant["issued"] < WINDOW
            and isinstance(grant["session"], str) and re.fullmatch("[a-f0-9]{32}", grant["session"])
            and isinstance(grant["verifier"], str) and re.fullmatch("[a-f0-9]{64}", grant["verifier"])
            and isinstance(grant["project"], str) and re.fullmatch("[a-f0-9]{64}", grant["project"])
            and grant["build"] == target and grant["scope"] == _context(db))


def take(path, *, cancel=False):
    # Called under the project service lock. Never leave a consumed verifier
    # for a second supervisor, child restart, downgrade, or ordinary launch.
    try:
        record = _private(path)
        if "upgrade" not in record:
            return
        grant = record.pop("upgrade")
        _write(path, record)
        if cancel:
            return True
        with closing(ledger.connect()) as db:
            if valid(grant, db, build()) and grant["package"] == package():
                return grant
    except (OSError, ValueError, TypeError, KeyError, RecursionError, sqlite3.Error):
        return


class Handoff:
    """Read-only compatibility with the existing encrypted reload protocol."""
    def __init__(self, server, grant):
        self.lock = threading.Lock()
        self.access = server.access
        self.grant = grant
        self.handles = {}
        self.deadline = time.monotonic() + WINDOW

    def matches(self, token):
        grant = self.grant
        if not grant or not isinstance(token, str) or not re.fullmatch(r"[\w-]{43}", token, re.ASCII):
            return False
        if _hash(token) in self.handles.values():
            return True
        fields = {k:v for k,v in grant.items() if k != "verifier"}
        return secrets.compare_digest(grant["verifier"], _hash([fields, token]))

    def _check(self, db, server):
        server.lifecycle._admin(db, server, True)
        if (self.access is not server.access or server.lifecycle.retired or time.monotonic() >= self.deadline
                or not valid(self.grant, db, server.overview_build)
                or self.grant["session"] != server.access.session):
            raise ValueError(EXPIRED)

    def _member(self, server, directory):
        if (not directory or server.owner not in directory
                or thread_pair._project(directory) != self.grant["project"]):
            raise ValueError(EXPIRED)

    def read(self, server, token, req):
        import panel
        with self.lock, server.lifecycle.admission("upgrade-read"), closing(ledger.connect()) as db:
            if not self.matches(token):
                raise ValueError(EXPIRED)
            self._check(db, server)
            if req["op"] == "snapshot":
                result = panel.dispatch(dict(op="snapshot", verify=True), server, editor=True, access=self.access)
                self._check(db, server)
                if result.get("unverified"):
                    raise ValueError(EXPIRED)
                self._member(server, server.directory.entries)
                result["upgradePending"] = True
                return result
            if req["op"] != "overview-view":
                raise ValueError(EXPIRED)
            if "handle" not in req:
                if len(self.handles) >= 32 or _hash(token) in self.handles.values():
                    raise ValueError(EXPIRED)
                result = server.reload_keys.process(db, server, True, req)
                # New pages need only a one-use presentation on reload.
                # The preceding release still presents its retired key.
                presentation = secrets.token_urlsafe(32)
                self.handles[result["handle"]] = _hash(presentation)
                return dict(result, presentation=presentation)
            if not isinstance(req["handle"], str) or req["handle"] not in self.handles:
                raise ValueError(EXPIRED)
            if _hash(token) in self.handles.values() and _hash(token) != self.handles[req["handle"]]:
                raise ValueError(EXPIRED)
            self._member(server, server.directory.read(force=True))
            self._check(db, server)
            result = server.reload_keys.process(db, server, True, req)
            self.grant = None
            self.handles.clear()
            receipt = self.access.reload_receipt(away.scope(db, server.owner, True))
            return dict(result, upgradeKey=self.access.key, tabReceipt=receipt)
