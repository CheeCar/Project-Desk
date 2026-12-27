"""Session-bound, short-lived keys for a single tab's encrypted reload state.

No draft, attachment, navigation state, or session credential enters this store.
The caller still needs an independently authorized, matching panel session.
"""
import hashlib
import secrets
import threading
import time

import away
from desk_catalog import native as message

EXPIRED = message("panel.view_expired")


def build(assets, static):
    """Identify a release by its actual UI bundle, independent of the project URL."""
    from desk_catalog import bundle, english
    # Installing optional display data is never a service upgrade.
    digest = hashlib.sha256(bundle(english()))
    for files, _ in static.values():
        for filename in files:
            digest.update(filename.encode() + b"\0")
            digest.update(hashlib.sha256((assets / filename).read_bytes()).digest())
    return digest.hexdigest()


class ReloadKeys:
    def __init__(self):
        self.lock = threading.Lock()
        self.entries = {}

    def process(self, db, server, editor, request):
        required = {"op", "session", "scope", "build"}
        if (set(request) not in (required, required | {"handle"})
                or request["session"] != server.access.session
                or request["build"] != server.overview_build
                or request["scope"] != away.scope(db, server.owner, editor)):
            raise ValueError(EXPIRED)
        identity = (server.access, request["scope"], editor)
        with self.lock:
            now = time.monotonic()
            self.entries = {k: v for k, v in self.entries.items() if v[0] > now}
            if "handle" in request:
                handle = request["handle"]
                saved = self.entries.get(handle) if isinstance(handle, str) else None
                if not saved or saved[1] != identity:
                    raise ValueError(EXPIRED)
                del self.entries[handle]
                return dict(material=saved[2])
            if len(self.entries) >= 32:
                raise ValueError(EXPIRED)
            handle = secrets.token_hex(16)
            material = secrets.token_hex(32)
            self.entries[handle] = (now + 120, identity, material)
            return dict(handle=handle, material=material)
