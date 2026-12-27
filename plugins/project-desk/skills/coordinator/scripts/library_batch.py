"""Atomic project-library selections. Local paths always use the linked-root reader."""
from desk_catalog import native as _local_text
from contextlib import closing, contextmanager, ExitStack
import hashlib
import json
from pathlib import Path

import ledger
import library_fs as fs
import library_objects as objects
import library_store as store

MEDIA = "application/x-project-desk-library"
HEADER_LIMIT = 200 * 1024
STALE = _local_text('library_batch.labels')
INVALID = _local_text('library_batch.labels_2')
SIZE = _local_text('library_batch.labels_3')


def revision(db):
    file = ledger.DB.stat()
    fields = [str(Path.cwd()), file.st_dev, file.st_ino, ledger.meta(db,"coordinator"),
              ledger.meta(db,"project-revision"), ledger.meta(db,"library-generation")]
    return hashlib.sha256(json.dumps(fields).encode()).hexdigest()


def _guard(db, req):
    ledger.require_lead(db)
    ledger.require_active(db)
    if req.get("batchRevision") != revision(db):
        raise ValueError(STALE)


def _validate(req, binary):
    actions = ("upload","replace") if binary else ("import","move","trash","restore")
    fields = {"op","action","items","batchRevision"}
    if not isinstance(req,dict) or req.get("op")!="library-batch" or req.get("action") not in actions:
        raise ValueError(INVALID)
    if req["action"] not in ("trash","replace"):
        fields.add("parent")
        store._integer(req.get("parent"),True)
    if set(req)!=fields or not isinstance(req["items"],list) or not 1<=len(req["items"])<=fs.MAX_ITEMS:
        raise ValueError(INVALID)
    if req["action"]=="replace" and len(req["items"])!=1:
        raise ValueError(INVALID)


class _Upload:
    def __init__(self, files):
        self.files = files


class Prepared(dict):
    """Only the panel can associate staged data with a local selection."""


@contextmanager
def prepare_local(request, server):
    """Keep large local reads outside the lifecycle gate and SQLite writer."""
    selected = Prepared(request)
    single = request["op"] == "library-save"
    if single:
        if request.get("kind") != "local" or set(request) - {
                "op","kind","root","path","stamp","parent","batchRevision"}:
            raise ValueError(INVALID)
        items = [{key:request[key] for key in ("root","path","stamp")}]
    else:
        _validate(request,False)
        items = request["items"]
    with ExitStack() as stack:
        with closing(ledger.connect()) as db:
            server.lifecycle._admin(db,server,True)
            if single:
                selected.setdefault("batchRevision",revision(db))
            _guard(db,selected)
            selected.files = []
            for i,item in enumerate(items,1):
                if not isinstance(item,dict) or set(item)!={"root","path","stamp"}:
                    raise ValueError(INVALID)
                try:
                    selected.files.append(store.copy_local(stack,db,item["root"],item["path"],item["stamp"]))
                except ValueError as exc:
                    if single:
                        raise
                    raise ValueError(f"#{i} {exc}") from None
        yield selected


def _header(stream, size):
    return b"".join(objects.chunks(stream, size))


def _descriptors(request):
    total = 0
    for item in request["items"]:
        if not isinstance(item, dict):
            raise ValueError(INVALID)
        fields = {"name", "size"}
        if request["action"] == "replace":
            fields.update(("id", "revision"))
            store._integer(item.get("id"))
            store._integer(item.get("revision"), True)
        elif "folders" in item:
            fields.add("folders")
            folders = item["folders"]
            if not isinstance(folders,list) or not 1 <= len(folders) <= fs.MAX_DEPTH:
                raise ValueError(INVALID)
            for folder in folders:
                store._name(folder)
                fs._part(folder)
        if set(item) != fields or type(item["size"]) is not int or not 0 <= item["size"] < 2**63:
            raise ValueError(SIZE)
        store._name(item["name"])
        total += item["size"]
    return total


@contextmanager
def receive(stream, length, server):
    """Validate framing before staging. No board lock while receiving files."""
    if type(length) is not int or length <= 4:
        raise ValueError(SIZE)
    n = int.from_bytes(_header(stream, 4),"big")
    if not 0<n<=min(HEADER_LIMIT,length-4):
        raise ValueError(INVALID)
    request = json.loads(_header(stream, n).decode("utf-8"))
    _validate(request,True)
    total = _descriptors(request)
    if total!=length-4-n:
        raise ValueError(SIZE)
    with closing(ledger.connect()) as db:
        server.lifecycle._admin(db,server,True)
        _guard(db,request)
    objects.capacity(total)
    with ExitStack() as stack:
        files = []
        for i,item in enumerate(request["items"],1):
            try:
                size = item["size"]
                files.append(stack.enter_context(objects.stage(objects.chunks(stream, size), size)))
            except ValueError as exc:
                raise ValueError(f"#{i} {exc}") from None
        yield dict(request, upload=_Upload(files))


def _stored(db, action, items, parent):
    ids = set()
    rows = []
    for item in items:
        if not isinstance(item,dict) or set(item)!={"id","revision"}:
            raise ValueError(INVALID)
        row = store._edit(db,item["id"],item["revision"])
        if row["id"] in ids or bool(row["trash"])!=(action=="restore") or (
                row["trash"] and row["trash"]!=row["id"]):
            raise ValueError(INVALID)
        ids.add(row["id"])
        rows.append(row)
    # A move must not flatten a selected subtree. Trashing/restoring an
    # ancestor must not modify an independently selected child twice.
    for row in rows:
        current,visited = row["parent"],set()
        while current:
            if current in ids or current in visited:
                raise ValueError(_local_text('library_batch.stored_2'))
            visited.add(current)
            current = store._item(db,current)["parent"]
    result=[]
    for i,row in enumerate(rows,1):
        options = dict(trashed=True) if action=="trash" else dict(parent=parent)
        if action=="restore":
            options.update(trashed=False)
        try:
            if action=="move" and row["parent"]==parent:
                continue
            store.update(db,row["id"],row["revision"],**options)
            result.append(row["id"])
        except ValueError as exc:
            raise ValueError(f"#{i} {exc}") from None
    if not result:
        raise ValueError(_local_text('library_batch.stored'))
    return result


def _copies(db, items, parent, upload, prepared):
    result, originals, folders = [], [], {}
    for i,item in enumerate(items,1):
        try:
            if upload:
                name = item["name"]
                target, path = parent, ()
                for component in item.get("folders", []):
                    path += (component,)
                    if path not in folders:
                        folders[path] = store.create(db, target, component)["id"]
                    target = folders[path]
                entry = store.create(db, target, name, upload.files[i-1])
            else:
                if not isinstance(item,dict) or set(item)!={"root","path","stamp"}:
                    raise ValueError(INVALID)
                with ExitStack() as stack:
                    file = prepared[i-1] if prepared else store.copy_local(
                        stack, db, item["root"], item["path"], item["stamp"])
                    entry = store.create(db, parent, Path(item["path"]).name, file)
                originals.append(item)
                origin = fs._lookup(db,item["root"]).path/item["path"]
                ledger.put(db,"library-origin-%s-1" % entry["id"],str(origin))
            result.append(entry["id"])
        except ValueError as exc:
            raise ValueError(f"#{i} {exc}") from None
    for i,item in enumerate(originals,1):
        if fs.stat_entry(db,item["root"],item["path"])["stamp"]!=item["stamp"]:
            raise ValueError(_local_text('library_batch.copies').format(i))
    return result


def apply(db, request):
    req = dict(request)
    upload = req.pop("upload",None)
    if "upload" in request and not isinstance(upload,_Upload):
        raise ValueError(INVALID)
    _validate(req,bool(upload))
    _guard(db,req)
    action,items,parent = req["action"],req["items"],req.get("parent")
    # Generation is consumed in the same transaction as every item. A lost
    # receipt cannot cause another import by replaying the same request.
    if action=="replace":
        source = items[0]
        old = store._edit(db,source["id"],source["revision"])
        if Path(old["name"]).suffix.casefold() != Path(source["name"]).suffix.casefold():
            raise ValueError(_local_text("library.change_4"))
        result = store.replace(db,source["id"],source["revision"],upload.files[0])
        _guard(db,req)
        return result
    if action in ("import","upload"):
        ids = _copies(db,items,parent,upload,request.files if isinstance(request,Prepared) else None)
    else:
        ids = _stored(db,action,items,parent)
    _guard(db,req)
    return dict(action=action,ids=ids,parent=parent,count=len(ids),selected=len(items),skipped=len(items)-len(ids))
