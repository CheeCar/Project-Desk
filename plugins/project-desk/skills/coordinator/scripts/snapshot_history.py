"""Conditional task history for one Overview service. No event text is retained."""
import hashlib
import json
import secrets
import sqlite3
import threading
from typing import NamedTuple, Optional

import ledger
import lifecycle
import recent_results


class Entry(NamedTuple):
    version: Optional[int]
    fingerprint: str
    finished: tuple


class Snapshot(dict):
    """Reuse the ordered, redacted JSON array for this response only."""
    _encoded = None

    def fingerprint(self):
        self._encoded = json.dumps(self["events"], ensure_ascii=False).encode()
        return hashlib.sha256(self._encoded).hexdigest()

    def encode(self):
        if "events" not in self:
            return json.dumps(self, ensure_ascii=False).encode()
        fields = self.copy()
        events = fields.pop("events")
        # Both components are complete JSON values produced by the standard
        # encoder. Only the object delimiter and constant field name are added.
        header = json.dumps(fields, ensure_ascii=False).encode()
        body = self._encoded or json.dumps(events, ensure_ascii=False).encode()
        return b"".join((header[:-1], b', "events": ', body, b'}'))


def _observer():
    # On macOS a shared lock on a mode=ro descriptor can cause another
    # connection's BEGIN IMMEDIATE to fail with SQLITE_IOERR. Match the
    # ledger's existing-file mode and enforce read-only access in SQLite.
    uri = ledger.DB.absolute().as_uri() + "?mode=rw"
    db = sqlite3.connect(uri, uri=True, timeout=0, isolation_level=None, check_same_thread=False)
    try:
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        if db.execute("PRAGMA query_only").fetchone() != (1,):
            raise sqlite3.OperationalError("Query-only observer unavailable")
        return db
    except Exception:
        db.close()
        raise


class History:
    def __init__(self):
        self._lock = threading.Lock()
        self._observer = None
        self._closed = False
        self._generation = secrets.token_hex(16)
        self._entry = None

    def close(self):
        with self._lock:
            self._closed = True
            self._entry = None
            if self._observer is not None:
                self._observer.close()
                self._observer = None

    def version(self):
        # data_version is comparable ONLY on the same SQLite connection.
        # No transaction or cursor survives a sample. Never wait behind a
        # writer while our request may itself be holding a shared read lock.
        with self._lock:
            if self._closed:
                return None
            try:
                if self._observer is None:
                    self._observer = _observer()
                return self._observer.execute("PRAGMA data_version").fetchone()[0]
            except sqlite3.Error:
                self._entry = None
                return None  # An unavailable observer only costs a full read.

    def read(self, db, before, session, editor, known):
        # The request's first read is bracketed by two samples. In particular
        # a commit between BEGIN and the first SELECT cannot poison the cache.
        stamp = before if before is not None and self.version() == before else None
        scope = (self._generation, session, lifecycle._board(db), ledger.meta(db, "root"),
                 ledger.meta(db, "coordinator"), ledger.meta(db, "previous-lead"), editor)
        with self._lock:
            cached = self._entry
        if cached and cached.version != stamp:
            cached = None
        # Legacy clients still get every row, but a stable database doesn't
        # need another digest or pass over completion evidence.
        hit = cached is not None and known == _key(scope, cached.fingerprint)
        return Snapshot(ledger.snapshot(db, history=not hit)), (scope, stamp, cached)

    def project(self, data, plan, known):
        """Hash only the redacted view. Recheck content after ANY
        database change, including a scrub of an older row with no new IDs.
        """
        scope, stamp, cached = plan
        if cached is None:
            cached = Entry(stamp, data.fingerprint(), recent_results.completion_dates(data))
            if stamp is not None:
                with self._lock:
                    if not self._closed and (not self._entry or self._entry.version < stamp):
                        self._entry = cached
        key = _key(scope, cached.fingerprint)
        data["eventsKey"] = key
        if known == key:
            data.pop("events", None)
            data._encoded = None
            data["eventsUnchanged"] = True
        return cached.finished


def _key(scope, fingerprint):
    return hashlib.sha256(json.dumps([scope, fingerprint]).encode()).hexdigest()
