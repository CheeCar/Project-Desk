"""Passive notification only. Empty stdout always leaves the host in control."""
import json
import os
from pathlib import Path
import re
import socket
import sys

UUID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", re.ASCII)
EVENT = {"PermissionRequest": "ask", "PreModelRequest": "clear"}


def notify(data):
    if not isinstance(data, dict):
        return
    kind = EVENT.get(data.get("hook_event_name"))
    tid, turn = data.get("session_id"), data.get("turn_id")
    if not kind or not all(isinstance(x, str) and UUID.fullmatch(x) for x in (tid, turn)):
        return
    # No path from the hook payload is used for routing. Only the running
    # project in the current working directory may receive this signal.
    folder = Path(".project-desk")
    sock = folder/"panel.sock"
    if (folder.is_symlink() or sock.is_symlink() or not sock.is_socket()
            or sock.stat().st_uid != os.getuid() or folder.stat().st_uid != os.getuid()):
        return
    if os.getenv("CODEX_THREAD_ID", tid) != tid:
        return
    with socket.socket(socket.AF_UNIX) as client:
        client.settimeout(.15)
        client.connect(str(sock))
        client.sendall(f"notice {kind} {tid} {turn}".encode("ascii"))


if __name__ == "__main__":
    try:
        notify(json.loads(sys.stdin.buffer.read(256 * 1024)))
    except (OSError, ValueError, TypeError, RecursionError):
        pass
