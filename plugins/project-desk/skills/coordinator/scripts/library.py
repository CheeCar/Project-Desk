"""Context API. Keep live files, imported references and board content distinct."""
from desk_catalog import native as _local_text
import base64
import codecs
from contextlib import ExitStack
from io import BytesIO
import library_objects as objects
import json
from pathlib import Path
import secrets
import subprocess
import sys
import time

import intake
import ledger
import library_batch
import library_fs as fs
import library_image
import library_store as store

TEXT_LIMIT = 512 * 1024
PIN_LIMIT = 32
IMAGES = {".png": "png", ".jpg": "jpeg", ".jpeg": "jpeg", ".gif": "gif", ".webp": "webp"}


def _pins(db):
    pins = json.loads(ledger.meta(db, "library-pins") or "[]")
    if any(p["kind"] == "intake" for p in pins):
        valid = {f["id"] for f in intake.summary(db).get("files", [])}
        pins = [p for p in pins if p["kind"] != "intake" or p["id"] in valid]
    return pins


def summary(db):
    return dict(store.summary(db), pins=_pins(db), generation=ledger.meta(db, "library-generation"),
                batchRevision=library_batch.revision(db))


def _ref(req):
    kind = req.get("kind")
    if kind == "local":
        root, path = req.get("root"), req.get("path")
        if type(root) is int and 0 <= root < 2**63 and isinstance(path, str):
            return dict(kind=kind, root=root, path=path)
    elif kind in ("stored", "attachment", "intake"):
        number = req.get("id")
        if type(number) is int and 0 < number < 2**63:
            return dict(kind=kind, id=number)
    raise ValueError(_local_text('library.ref'))


def _resolve(db, ref):
    kind = ref["kind"]
    if kind == "local":
        if ref["path"]:
            return fs.stat_entry(db, ref["root"], ref["path"])
        source = next((r for r in fs.roots(db) if r["id"] == ref["root"]), None)
        if source and source["online"]:
            return dict(name=source["name"], folder=True)
    elif kind == "attachment":
        item = db.execute("SELECT path FROM attachments WHERE id=?", (ref["id"],)).fetchone()
        if item:
            return dict(name=Path(item[0]).name, path=item[0])
    else:
        items = store.summary(db)["items"] if kind == "stored" else intake.summary(db).get("files", [])
        for item in items:
            if item["id"] == ref["id"]:
                if kind == "intake":
                    return dict(item, name=Path(item["path"]).name)
                return item
    raise ValueError(_local_text('library.resolve'))


def _pin(db, req):
    ref, wanted, pins = _ref(req), req["pinned"], _pins(db)
    if type(wanted) is not bool:
        raise ValueError(_local_text('library.pin'))
    if wanted and ref not in pins:
        if len(pins) >= PIN_LIMIT:
            raise ValueError(_local_text('library.pin_2'))
        if _resolve(db, ref).get("trashed"):
            raise ValueError(_local_text('library.pin_3'))
        pins.insert(0, ref)
    if not wanted and ref in pins:
        pins.remove(ref)
    ledger.put(db, "library-pins", json.dumps(pins))


def _document(name, raw):
    ext = Path(name).suffix.casefold()
    if ext in IMAGES:
        mime = "image/" + IMAGES[ext]
        library_image.validate(raw, mime)
        return dict(mime=mime, image="data:" + mime + ";base64," + base64.b64encode(raw).decode("ascii"))
    if len(raw) > TEXT_LIMIT:
        raise ValueError(_local_text('library.document'))
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        raise ValueError(_local_text('library.document_4')) from None
    if any(ord(c) < 32 and c not in "\r\n\t" for c in text):
        raise ValueError(_local_text('library.document_2'))
    if intake.sensitive_name(name) or intake.sensitive_text(text):
        raise ValueError(_local_text('library.document_3'))
    return dict(text=text, mime="text/plain")


def _page(name, stream, size, offset, is_text=None):
    """Offsets refer to UTF-8 bytes. Never split a code point between pages."""
    ext = Path(name).suffix.casefold()
    if (type(offset) is not int or not 0 <= offset <= size
            or offset and (size <= TEXT_LIMIT or offset == size)):
        raise ValueError(_local_text("library.ref"))
    if intake.sensitive_name(name):
        raise ValueError(_local_text("library.document_3"))
    if ext in IMAGES:
        if offset or size > objects.IMAGE_PREVIEW:
            raise ValueError(_local_text("library.image_limit"))
        body = stream.read(size)
        if len(body) != size:
            raise ValueError(objects.INVALID)
        return _document(name, body)
    if is_text is False or ext in (".pdf", ".zip", ".gz", ".7z", ".rar", ".tar", ".docx", ".xlsx", ".pptx"):
        raise ValueError(_local_text("library.document_2"))
    if is_text is None and size > TEXT_LIMIT:
        check = objects.Scan()
        for part in objects.chunks(stream, size):
            check.add(part)
            if not check.decoder:
                raise ValueError(_local_text("library.document_2"))
        check.add(b"")
        if not check.decoder:
            raise ValueError(_local_text("library.document_2"))
    stream.seek(offset)
    count = min(TEXT_LIMIT, size - offset)
    raw = stream.read(count)
    if len(raw) != count:
        raise ValueError(objects.INVALID)
    try:
        _, used = codecs.utf_8_decode(raw, "strict", offset+count == size)
    except UnicodeDecodeError:
        raise ValueError(_local_text("library.document_4")) from None
    result = _document(name, raw[:used])
    if offset and raw.startswith(codecs.BOM_UTF8):
        result["text"] = "\ufeff" + result["text"]
    if offset or offset+used < size:
        result.update(offset=offset, end=offset+used, nextOffset=offset+used if offset+used < size else None)
    return result


def preview(db, req):
    ref = _ref(req)
    item = _resolve(db, ref)
    kind, version = ref["kind"], req.get("version")
    if item.get("folder"):
        raise ValueError(_local_text('library.preview'))
    result = dict(name=item["name"], size=item.get("size"), versions=[])
    if kind in ("attachment", "intake"):
        try:
            original = fs.stat_entry(db, 0, item["path"])
            if not original["folder"]:
                result["original"] = dict(original, kind="local", root=0)
        except ValueError:
            pass
    with ExitStack() as stack:
        text = None
        if kind in ("stored", "attachment"):
            history = store.versions(db, ref["id"], attachment=kind == "attachment")
            result.update(versions=history, version=version if version is not None else
                          (history[0]["version"] if history else None))
            if kind == "stored":
                result["origin"] = ledger.meta(db, "library-origin-%s-%s" % (ref["id"], result["version"]))
            try:
                stream, size, text = stack.enter_context(store.open_version(
                    db, ref["id"], version, attachment=kind == "attachment"))
            except ValueError as exc:
                if str(exc) == objects.INVALID:
                    return dict(result, reason=str(exc))
                if kind != "attachment" or version is not None:
                    raise
                return dict(result, version=None, reason=str(exc))
        elif kind == "local":
            stream, size = stack.enter_context(fs.open_file(db, ref["root"], ref["path"], req["stamp"]))
        else:
            raw = intake.read(db, ref["id"])["preview"].encode("utf-8")
            stream, size = BytesIO(raw), len(raw)
        result["size"] = size
        try:
            result.update(_page(result["name"], stream, size, req.get("offset",0), text))
        except ValueError as exc:
            result["reason"] = str(exc)
    return result


def _listing(db, req):
    roots = fs.roots(db)
    root, query = req.get("root"), req.get("query", "")
    if root is not None:
        page = fs.browse(db, root, req.get("path", ""), query=query)
        return dict(page, roots=roots)
    if not isinstance(query, str) or len(query) > 256:
        raise ValueError(_local_text('library.listing'))
    result = dict(items=[], roots=roots, skipped=0, truncated=False, shortcuts=[])
    if query.strip():
        seen = {r["path"] for r in roots if r["online"]}
        deadline = time.monotonic() + 2
        for source in roots:
            if not source["online"]:
                result["skipped"] += 1
                continue
            if time.monotonic() > deadline:
                result["truncated"] = True
                break
            try:
                page = fs.browse(db, source["id"], query=query)
            except ValueError:
                result["skipped"] += 1
                continue
            result["skipped"] += page["skipped"]
            result["truncated"] |= page["truncated"]
            for item in page["items"]:
                full = str(Path(source["path"]) / item["path"])
                if full not in seen:
                    seen.add(full)
                    result["items"].append(dict(item, root=source["id"]))
                if len(result["items"]) >= fs.MAX_ITEMS:
                    result["truncated"] = True
                    return result
        return result
    for ref in _pins(db):
        if ref["kind"] == "local" and ref["path"]:
            try:
                info = _resolve(db, ref)
            except ValueError:
                info = dict(name=Path(ref["path"]).name, online=False)
            result["shortcuts"].append(dict(ref, **info))
    try:
        info = fs.stat_entry(db, 0, "AGENTS.md")
        if not info["folder"] and info["size"] <= TEXT_LIMIT:
            body = _document("AGENTS.md", fs.read(db, 0, "AGENTS.md", info["stamp"]))
            result["instructions"] = dict(info, excerpt=body["text"][:300])
    except ValueError:
        pass
    return result


def _choose():
    if sys.platform != "darwin":
        raise ValueError(_local_text('library.choose_2'))
    # Neither paths nor scripts from the caller go into this command.
    prompt = _local_text('library.choose') + Path.cwd().name
    try:
        choice = subprocess.run(
            ["/usr/bin/osascript", "-e", "on run argv", "-e",
             "return POSIX path of (choose folder with prompt (item 1 of argv))",
             "-e", "end run", prompt], capture_output=True, text=True, timeout=90)
    except (OSError, subprocess.TimeoutExpired):
        raise ValueError(_local_text('library.choose_4')) from None
    if choice.returncode or not choice.stdout.startswith("/"):
        raise ValueError(_local_text('library.choose_3'))
    return choice.stdout.removesuffix("\n")


def _upload(name, data):
    if not isinstance(data, str):
        raise ValueError(_local_text('library.upload'))
    try:
        raw = base64.b64decode(data, validate=True)
    except ValueError:
        raise ValueError(_local_text('library.upload_3')) from None
    store._name(name)
    return raw


def _change(db, op, req, selected):
    if op == "library-batch":
        return library_batch.apply(db,req)
    if op == "library-pin":
        _pin(db, req)
    elif op in ("library-link", "library-pick"):
        if len(fs.roots(db)) >= 33:
            raise ValueError(_local_text('library.change'))
        if op == "library-pick":
            return fs.link(db, selected, picked=True)
        return fs.link(db, req["path"])
    elif op == "library-unlink":
        fs.unlink(db, req["root"])
        ledger.put(db, "library-pins", json.dumps([p for p in _pins(db) if p.get("root") != req["root"]]))
    elif op == "library-create":
        content = _upload(req["name"], req["content"]) if "content" in req else None
        return store.create(db, req.get("parent", 0), req["name"], content)
    elif op == "library-save":
        ref = _ref(req)
        if ref["kind"] != "local":
            raise ValueError(_local_text('library.change_2'))
        if "batchRevision" in req:
            library_batch._guard(db, req)
        name = Path(ref["path"]).name
        with ExitStack() as stack:
            file = req.files[0] if isinstance(req,library_batch.Prepared) else store.copy_local(
                stack, db, ref["root"], ref["path"], req["stamp"])
            new = store.create(db, req.get("parent", 0), name, file)
        if fs.stat_entry(db,ref["root"],ref["path"])["stamp"] != req["stamp"]:
            raise ValueError(library_batch.STALE)
        source = next(r for r in fs.roots(db) if r["id"] == ref["root"])
        ledger.put(db, "library-origin-%s-1" % new["id"], str(Path(source["path"]) / ref["path"]))
        return new
    elif op == "library-replace":
        name = _resolve(db, _ref(dict(kind="stored", id=req["id"])))["name"]
        return store.replace(db, req["id"], req["revision"], _upload(name, req["content"]))
    elif op == "library-update":
        options = {k: req[k] for k in ("parent", "name", "trashed") if k in req}
        if "name" in options:
            item = _resolve(db, _ref(dict(kind="stored", id=req["id"])))
            if not item["folder"] and Path(item["name"]).suffix.lower() != Path(options["name"]).suffix.lower():
                raise ValueError(_local_text('library.change_4'))
        return store.update(db, req["id"], req["revision"], **options)
    else:
        raise ValueError(_local_text('library.change_3'))
    return {}


def reconnect(db, req, server):
    """Two-step repair of a device-only change. The user never supplies a path."""
    apply = req["op"] == "library-reconnect"
    fields = {"op", "root", "external", "batchRevision"}
    if apply:
        fields.add("ticket")
    if set(req) != fields or type(req["external"]) is not bool:
        raise ValueError(library_batch.INVALID)

    def check():
        ledger.check_root(db)
        library_batch._guard(db, req)
        if server.owner != ledger.meta(db, "coordinator"):
            raise ValueError(library_batch.STALE)
        if hasattr(server, "lifecycle"):
            server.lifecycle.check_board(db)
        current = fs._lookup(db, req["root"])
        if not current.id or current.external != req["external"]:
            raise ValueError(library_batch.STALE)
        fs._validate(current, db)
        return current

    old = check()
    if old.external and not apply:
        # No SQLite lock across a native dialog. It cannot redirect a link.
        picked, outside = fs._location(_choose(), True)
        if not outside or picked != old.path:
            raise ValueError(_local_text('library.reconnect'))
    db.execute("BEGIN IMMEDIATE" if apply else "BEGIN")
    if check() != old:
        raise ValueError(library_batch.STALE)
    tickets = vars(server).setdefault("relink_tickets", {})
    with fs.recovery(db, old.id) as (original, uid, changed, relative):
        proof = (req["batchRevision"], original, uid, changed, ledger.meta(db, "settings-revision"))
        now = time.monotonic()
        if not apply:
            ticket = secrets.token_urlsafe(24)
            for key in list(tickets)[:-15]:
                tickets.pop(key, None)
            tickets[ticket] = (now + 120, proof)
            return dict(id=old.id, path=str(old.path), external=old.external, ticket=ticket,
                        pins=sum(p.get("root")==old.id for p in _pins(db)))
        saved = tickets.pop(req["ticket"], None) if isinstance(req["ticket"], str) else None
        if not saved or saved[0] <= now or saved[1] != proof:
            raise ValueError(library_batch.STALE)
        count = db.execute("""UPDATE desk_library_roots SET identity=?
            WHERE id=? AND path=? AND identity=? AND external=?""",
            (uid, old.id, str(old.path), old.identity, old.external)).rowcount
        if count != 1:
            raise ValueError(library_batch.STALE)
        ledger.put(db, "library-generation", str(time.time_ns()))
    return fs._public(old._replace(identity=uid))


def process(db, req, owner):
    op = req["op"]
    selected = _choose() if op == "library-pick" else None
    read = op in ("library-list", "library-preview", "library-storage", "library-health")
    db.execute("BEGIN" if read else "BEGIN IMMEDIATE")
    ledger.check_root(db)
    if not owner or owner != ledger.meta(db, "coordinator"):
        raise ValueError(_local_text('library.process'))
    if op == "library-health":
        import library_health
        if set(req) != {"op"}:
            raise ValueError(objects.INVALID)
        ledger.require_lead(db)
        return library_health.check(db)
    if op == "library-storage":
        import board_backup
        import shutil
        ledger.require_lead(db)
        totals = store.usage(db)
        return dict(**totals, bytes=sum(totals.values()), **objects.footprint(db),
                    backups=board_backup.storage_bytes(), free=shutil.disk_usage(ledger.FOLDER).free)
    if read:
        with fs.via_project(db, req):
            if op == "library-list":
                return _listing(db, req)
            return preview(db, req)
    ledger.require_lead(db)
    ledger.require_active(db)
    result = _change(db, op, req, selected)
    ledger.put(db, "library-generation", str(time.time_ns()))
    return result
