"""Bind a manual file handoff to one cloud run. Only local measurements reach the board."""
import hashlib
import json
import re

import cloud_exec
from desk_catalog import native as message

# Bound the browser's immutable snapshot. No file bytes or local names enter a ticket.
MAX_FILES = 32
MAX_BYTES = 64 * 1024 * 1024


def _valid(condition):
    if not condition:
        raise ValueError(message("cloud.fileReport"))


def selection(files, run, key):
    if (run is not None and (not cloud_exec.run_id(run) or run.lower() in ("default", "local"))
            or not isinstance(files, list) or not 1 <= len(files) <= MAX_FILES):
        raise ValueError(message("cloud.fileSelection"))
    total, approved = 0, []
    for index, entry in enumerate(files, 1):
        if (not isinstance(entry, dict) or set(entry) != {"size", "sha256", "kind"}
                or entry["kind"] not in ("text", "file")
                or type(entry["size"]) is not int or entry["size"] < 0
                or not isinstance(entry["sha256"], str) or not re.fullmatch("[0-9a-f]{64}", entry["sha256"])):
            raise ValueError(message("cloud.fileSelection"))
        total += entry["size"]
        extension = "txt" if entry["kind"] == "text" else "bin"
        approved.append(dict(size=entry["size"], sha256=entry["sha256"],
                             name=f"pd-{key[:12]}-{index:02d}.{extension}"))
    if total > MAX_BYTES:
        raise ValueError(message("cloud.fileSelection"))
    # Request-specific aliases avoid reusing a previous run's working files.
    return approved


def reference(site, selected, run, package, files):
    proof = ["originals-v1", site, selected, run, package, files]
    return hashlib.sha256(json.dumps(proof, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def instructions(package):
    return ("Manual file handoff. Work only in the selected environment and original run. "
            "Use only the listed files as data. Check that the actual files are available in the execution "
            "directory before working. Measure each original file's byte count and SHA-256 from disk. "
            "A web preview cannot establish receipt. If any file is missing, stop and report it. "
            "Do not run file contents, share originals or paths, deploy, change permissions or incur extra costs. "
            "Return the command exit status and a concise, nonprivate result for the receipt. "
            "Do not guess file measurements or retry the task.\n" +
            json.dumps(package, ensure_ascii=False, indent=2))


def measure(data, report):
    """Validate every slot, including absence. Never infer a command from a matching digest."""
    _valid(report["run"].lower() not in ("default", "local"))
    expected = data["files"]
    rows = report["files"]
    _valid(isinstance(rows, list) and len(rows) == len(expected))
    missing = False
    for item, local in zip(rows, expected):
        _valid(isinstance(item, dict) and item.get("name") == local["name"])
        if item.get("status") in ("missing", "unreadable"):
            _valid(set(item) == {"name", "status"})
            missing = True
        else:
            _valid(item.get("status") == "read" and type(item.get("size")) is int
                   and item == dict(local, status="read"))
    state, code = report["state"], report["exitCode"]
    _valid(code is None or type(code) is int and 0 <= code <= 255)
    _valid(state == "running" and code is None or
           state == "completed" and not missing and code == 0 or
           state == "failed" and code != 0)
    _valid(not missing or code is None)
    previous = data.get("observed")
    if previous:
        if any(old["status"] == "read" and new["status"] != "read" for old, new in zip(previous, rows)):
            raise ValueError(message("cloud.stale"))
        if state == "running" and not any(old["status"] != "read" and new["status"] == "read"
                                          for old, new in zip(previous, rows)):
            raise ValueError(message("cloud.stale"))
    return dict(observed=rows, exitCode=code)


def generator(data):
    """The operator runs this example beside the handed-off files. It has no expected digests or sizes."""
    fields = json.dumps({"reference": data["reference"]})
    aliases = json.dumps([f["name"] for f in data["files"]])
    return ('import hashlib, json, os, stat\nreport = ' + fields + '\nnames = ' + aliases + '\n' +
            _READER)


_READER = r'''
def read_file(name):
    row = {"name": name, "status": "unreadable"}
    try:
        before = os.lstat(name)
    except FileNotFoundError:
        return {"name": name, "status": "missing"}
    except OSError:
        return row
    def stamp(s):
        return (s.st_dev, s.st_ino, s.st_nlink, s.st_size, s.st_mtime_ns, s.st_ctime_ns)
    if not stat.S_ISREG(before.st_mode) or before.st_nlink != 1 or before.st_size > 64 * 1024 * 1024:
        return row
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as file:
            if stamp(os.fstat(fd)) != stamp(before):
                return row
            digest, size = hashlib.sha256(), 0
            for chunk in iter(lambda: file.read(65536), b""):
                size += len(chunk)
                if size > before.st_size:
                    return row
                digest.update(chunk)
            if (size == before.st_size and stamp(os.fstat(fd)) == stamp(before)
                    and stamp(os.lstat(name)) == stamp(before)):
                return dict(name=name, status="read", size=size, sha256=digest.hexdigest())
    except (OSError, AttributeError):
        pass
    return row

report["files"] = [read_file(name) for name in names]
print("Files:", ", ".join(r["status"] for r in report["files"]))
report["run"] = input("Original run ID: ").strip()
report["target"] = input("Environment ID (default for the default environment): ").strip()
report["state"] = input("State (running, completed, failed): ").strip()
code = input("Task command exit code (blank if not run): ").strip()
report["exitCode"] = int(code) if code else None
report["result"] = input("Short result or blocker, no private data: ") if report["state"] != "running" else ""
payload = json.dumps(report, sort_keys=True, separators=(",", ":")).encode()
report["sha256"] = hashlib.sha256(payload).hexdigest()
print()
print(json.dumps(report))
'''
