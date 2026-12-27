"""Authenticated Overview uploads. Only a live request can carry a Batch into the composer."""
from desk_catalog import native as _local_text
from contextlib import contextmanager, ExitStack, suppress
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import threading
import time
import unicodedata

import ledger
import library_image


MAX_BYTES = 512 * 1024 * 1024
MAX_HEADER = 200 * 1024
_CHUNK = 64 * 1024
_AGE = 7 * 86400
_STORE = "chat-uploads"
_MARKER = ".retained"
_DIRECTORY = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_NEW = os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW
_IMAGES = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp"}
_INVALID = _local_text('local_inputs.labels')
_UNSAFE = _local_text('local_inputs.labels_2')
_lock = threading.Lock()
_reserved = 0


@dataclass(frozen=True)
class LocalInput:
    name: str
    type: str
    size: int
    path: Path


def _read(stream, count):
    result = bytearray()
    while len(result) < count:
        limit = min(_CHUNK, count - len(result))
        chunk = stream.read(limit)
        if not isinstance(chunk, bytes) or not 0 < len(chunk) <= limit:
            raise ValueError(_INVALID)
        result.extend(chunk)
    return bytes(result)


def _unique(pairs):
    data = dict(pairs)
    if len(data) != len(pairs):
        raise ValueError(_INVALID)
    return data


def _metadata(stream, length):
    if type(length) is not int or not 4 < length <= 4 + MAX_HEADER + MAX_BYTES:
        raise ValueError(_INVALID)
    size = int.from_bytes(_read(stream, 4), "big")
    body = length - size - 4
    if not 0 < size <= MAX_HEADER or not 0 <= body <= MAX_BYTES:
        raise ValueError(_INVALID)
    try:
        req = json.loads(_read(stream, size).decode("utf-8"), object_pairs_hook=_unique)
    except (ValueError, RecursionError):
        raise ValueError(_INVALID) from None
    if (not isinstance(req, dict) or req.get("op") != "send"
            or req.keys() - {"op", "thread", "revision", "ticket", "text", "limit", "reviewer", "composer"}
            or any(type(req[k]) is not int or req[k] < 0 for k in ("revision", "limit") if k in req)
            or any(not isinstance(req[k], str) for k in ("thread", "text", "ticket", "reviewer") if k in req)):
        raise ValueError(_INVALID)
    options = req.get("composer")
    if (not isinstance(options, dict) or options.keys() - {"model", "effort", "provider", "attachments"}
            or any(not isinstance(options[k], str) for k in options.keys() - {"attachments"})):
        raise ValueError(_INVALID)
    files = options.get("attachments")
    if not isinstance(files, list) or not files:
        raise ValueError(_INVALID)
    for item in files:
        if (not isinstance(item, dict) or item.keys() != {"name", "type", "size"}
                or not isinstance(item["name"], str) or not 0 < len(item["name"]) <= 255
                or item["type"] not in ("text", "file", *_IMAGES)
                or type(item["size"]) is not int or not 0 <= item["size"] <= body
                or (item["type"] in _IMAGES and item["size"] == 0)):
            raise ValueError(_INVALID)
        name = unicodedata.normalize("NFKC", item["name"])
        if (not name or name.strip() != name or name in (".", "..")
                or any(c in "/\\:" or unicodedata.category(c) in {"Cc", "Cs", "Cf", "Zl", "Zp"} for c in name)):
            raise ValueError(_local_text('local_inputs.metadata'))
        body -= item["size"]
    if body:
        raise ValueError(_INVALID)
    return req


def _image(header, mime, size):
    if mime == "image/webp" and len(header) < size:
        # validate() expects a complete RIFF. Check the real lengths before passing
        # only the dimensions-bearing portion of the first chunk to its parser.
        length = int.from_bytes(header[16:20], "little")
        if (int.from_bytes(header[4:8], "little") + 8 != size or length + 20 > size
                or (header[12:16] == b"VP8X" and length != 10)):
            raise ValueError(_INVALID)
        length = min(length, 10)
        header = (header[:4] + (12 + length).to_bytes(4, "little") + header[8:16]
                  + length.to_bytes(4, "little") + header[20:20 + length])
    library_image.validate(header, mime)


def _stamp(info):
    if (not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_uid != os.getuid()
            or info.st_mode & 0o177):
        raise ValueError(_UNSAFE)
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def _at(fd, name):
    return _stamp(os.stat(name, dir_fd=fd, follow_symlinks=False))


def _folder(stack, name, parent=None):
    fd = os.open(name, _DIRECTORY, dir_fd=parent)
    stack.callback(os.close, fd)
    info = os.fstat(fd)
    if info.st_uid != os.getuid() or info.st_mode & (0o077 if parent is not None else 0o022):
        raise ValueError(_UNSAFE)
    return fd


def _seal(key, stamps):
    # The marker records neither original filenames nor user content. A changed,
    # replaced or newly added file invalidates eligibility for automatic deletion.
    data = json.dumps([key, stamps], sort_keys=True).encode("ascii")
    return b"project-desk/chat-uploads/v1 " + hashlib.sha256(data).hexdigest().encode("ascii")


def _discard(root, key, fd, stamps):
    for name, expected in stamps.items():
        with suppress(OSError, ValueError):
            if _at(fd, name) == expected:
                os.unlink(name, dir_fd=fd)
    with suppress(OSError):
        if os.path.samestat(os.fstat(fd), os.stat(key, dir_fd=root, follow_symlinks=False)):
            os.rmdir(key, dir_fd=root)


def _expire(root, current):
    cutoff = time.time() - _AGE
    with os.scandir(root) as entries:
        for entry in entries:
            if entry.name == current or not re.fullmatch("[0-9a-f]{32}", entry.name):
                continue
            with suppress(OSError, ValueError), ExitStack() as stack:
                fd = _folder(stack, entry.name, root)
                marker = _at(fd, _MARKER)
                if max(marker[3:]) > cutoff * 1e9:
                    continue
                handle = os.open(_MARKER, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=fd)
                stack.callback(os.close, handle)
                if _stamp(os.fstat(handle)) != marker:
                    continue
                seal = os.read(handle, 128)
                stamps = {}
                with os.scandir(fd) as files:
                    for item in files:
                        if item.name != _MARKER:
                            if (not re.fullmatch(r"[0-9]{4,6}(\.[A-Za-z0-9_-]{1,32})?", item.name)
                                    or len(stamps) > MAX_HEADER // 16):
                                raise ValueError(_UNSAFE)
                            stamps[item.name] = _at(fd, item.name)
                if not stamps or seal != _seal(entry.name, stamps) or _at(fd, _MARKER) != marker:
                    continue
                # Claim this batch once even when another process also sweeps it.
                os.unlink(_MARKER, dir_fd=fd)
                _discard(root, entry.name, fd, stamps)


@contextmanager
def _space(fd, size):
    global _reserved
    with _lock:
        space = os.fstatvfs(fd)
        if space.f_bavail * space.f_frsize < _reserved + size:
            raise ValueError(_local_text('local_inputs.space'))
        _reserved += size
    try:
        yield
    finally:
        with _lock:
            _reserved -= size


class Batch:
    def __init__(self, request, fd, path):
        self.request = request
        self.files = []
        self._fd = fd
        self._path = path
        self._stamps = {}
        self._kept = False

    def _check(self):
        if (self._path.resolve() != self._path or not os.path.samestat(self._path.lstat(), os.fstat(self._fd))
                or any(_at(self._fd, k) != v for k, v in self._stamps.items())):
            raise ValueError(_UNSAFE)

    def _copy(self, stream, item):
        name, mime, size = item["name"], item["type"], item["size"]
        suffix = _IMAGES.get(mime, Path(name).suffix)
        leaf = f"{len(self.files):04d}" + (suffix if re.fullmatch(r"\.[A-Za-z0-9_-]{1,32}", suffix) else "")
        limit = (1024 * 1024 if mime == "image/jpeg" else 64) if mime in _IMAGES else 0
        header = bytearray()
        with os.fdopen(os.open(leaf, _NEW, 0o600, dir_fd=self._fd), "wb") as out:
            try:
                left = size
                while left:
                    chunk = _read(stream, min(_CHUNK, left))
                    out.write(chunk)
                    if len(header) < limit:
                        header.extend(chunk[:limit - len(header)])
                    left -= len(chunk)
                out.flush()
            finally:
                self._stamps[leaf] = _stamp(os.fstat(out.fileno()))
        if self._stamps[leaf][2] != size:
            raise ValueError(_INVALID)
        if limit:
            _image(bytes(header), mime, size)
        self.files.append(LocalInput(name, mime, size, self._path / leaf))

    def retain(self):
        """Persist before sending. An uncertain acknowledgement must not remove inputs."""
        self._check()
        if not self._kept:
            with os.fdopen(os.open(_MARKER, _NEW, 0o600, dir_fd=self._fd), "wb") as output:
                try:
                    output.write(_seal(self._path.name, self._stamps))
                    output.flush()
                finally:
                    self._stamps[_MARKER] = _stamp(os.fstat(output.fileno()))
            self._kept = True


@contextmanager
def receive(stream, length, *, preflight=None):
    """The panel checks project, session and dispatch access before entering."""
    request = _metadata(stream, length)
    if preflight is not None:
        preflight(request)
    files = request["composer"]["attachments"]
    with ExitStack() as stack:
        board = _folder(stack, ledger.FOLDER)
        with suppress(FileExistsError):
            os.mkdir(_STORE, mode=0o700, dir_fd=board)
        root = _folder(stack, _STORE, board)
        key = secrets.token_hex(16)
        os.mkdir(key, mode=0o700, dir_fd=root)
        fd = _folder(stack, key, root)
        batch = Batch(request, fd, Path.cwd() / ledger.FOLDER / _STORE / key)
        try:
            with _space(fd, sum(item["size"] for item in files)):
                for item in files:
                    batch._copy(stream, item)
                batch._check()
            yield batch
        finally:
            if batch._kept:
                with suppress(OSError, ValueError):
                    _expire(root, key)
            else:
                _discard(root, key, fd, batch._stamps)
