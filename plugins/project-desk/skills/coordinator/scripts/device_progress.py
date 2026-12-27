"""User-carried progress for targeted handoffs. Reports never drive local execution."""
import json
import time

from desk_catalog import native as text
import device_checks
import ledger
import portable

INVALID = text("progress.invalid")
STALE = text("progress.stale")
FORMAT = "project-desk/progress-v1"
STATES = ("queued", "running", "blocked", "failed", "completed")


def _ensure(db):
    db.execute("""CREATE TABLE IF NOT EXISTS desk_device_progress(
        id INTEGER PRIMARY KEY, site TEXT NOT NULL, direction TEXT NOT NULL,
        package TEXT NOT NULL, position INTEGER NOT NULL, peer TEXT NOT NULL,
        task INTEGER NOT NULL, binding TEXT NOT NULL, content TEXT NOT NULL,
        version INTEGER NOT NULL DEFAULT 0, report TEXT,
        UNIQUE(site,direction,package,position))""")


def _track(db, site, args):
    if set(args) != {"selected","target","text"} or not portable.code(args["target"]):
        raise ValueError(INVALID)
    doc, items, _ = portable._parse({"text": args["text"]}, portable._project(db), args["target"])
    if doc["format"] != portable.TARGETED or doc["origin"] != site:
        raise ValueError(INVALID)
    check = json.loads(portable.export_selection(db,site,args["target"],args["selected"])["text"])
    check.pop("reference")
    check["issued"] = doc["issued"]
    if check != doc:
        raise ValueError(INVALID)
    ref = portable._digest(doc)
    for pos, selected in enumerate(sorted(args["selected"],key=lambda r:r["id"])):
        item = items[pos]
        current = db.execute("""SELECT * FROM desk_device_progress WHERE site=? AND direction='out'
                                 AND package=? AND position=?""", (site,ref,pos)).fetchone()
        if current:
            if current["binding"] != selected["ref"] or current["task"] != selected["id"]:
                raise ValueError(INVALID)
            continue
        db.execute("""INSERT INTO desk_device_progress(site,direction,package,position,peer,task,binding,content)
                      VALUES(?,'out',?,?,?,?,?,?)""",
                   (site,ref,pos,args["target"],selected["id"],selected["ref"],
                    portable._digest([item["title"],item["acceptance"]])))
    return dict(reference=ref, count=len(items))


def _decode(raw):
    try:
        if not isinstance(raw,str) or len(raw.encode()) > 2048:
            raise ValueError
        d = json.loads(raw,object_pairs_hook=portable._unique)
        stamp = d.pop("checksum")
        if (set(d) != {"format","origin","target","package","position","content","version","state","reported"}
                or stamp != portable._digest(d) or d["format"] != FORMAT
                or not all(portable.code(d[k]) for k in ("origin","target","package","content"))
                or d["origin"] == d["target"] or d["state"] not in STATES
                or type(d["position"]) is not int or not 0 <= d["position"] < portable.MAX_TASKS
                or type(d["version"]) is not int or not 0 < d["version"] < 2**53
                or type(d["reported"]) is not int or not 0 < d["reported"] <= time.time()+300):
            raise ValueError
        return d
    except (KeyError,AttributeError,TypeError,ValueError,RecursionError):
        raise ValueError(INVALID) from None


def _prior(row):
    if not row["version"] and row["report"] is None:
        return None
    doc = _decode(row["report"])
    pair = (row["site"],row["peer"]) if row["direction"]=="out" else (row["peer"],row["site"])
    if ((doc["origin"],doc["target"]) != pair
            or any(doc[k]!=row[k] for k in ("version","content","position","package"))):
        raise ValueError(INVALID)
    return doc


def _report(db, site, args, save):
    fields = {"package","position"} | ({"version","state"} if save else set())
    if (set(args)!=fields or not portable.code(args["package"]) or type(args["position"]) is not int
            or not 0 <= args["position"] < portable.MAX_TASKS or not portable.has_receipts(db)):
        raise ValueError(INVALID)
    key = (site,args["package"],args["position"])
    receipt = db.execute("""SELECT * FROM desk_task_receipts WHERE target=? AND package=? AND position=?""",key).fetchone()
    if (not receipt or not portable.code(receipt["origin"]) or not portable.intact(db,receipt)
            or receipt["origin"]==site):
        raise ValueError(INVALID)
    task = ledger.get_task(db,receipt["task"])
    if task["archived"]:
        raise ValueError(INVALID)
    if save:
        db.execute("""INSERT OR IGNORE INTO desk_device_progress(
            site,package,position,direction,peer,task,binding,content) VALUES(?,?,?,'in',?,?,?,?)""",
            (*key,receipt["origin"],receipt["task"],str(receipt["id"]),receipt["content"]))
    row = _find(db,key,"in")
    if row and (row["peer"]!=receipt["origin"] or row["task"]!=receipt["task"]
                or row["binding"]!=str(receipt["id"]) or row["content"]!=receipt["content"]):
        raise ValueError(INVALID)
    previous = _prior(row) if row else None
    version = row["version"] if row else 0
    raw = row["report"] if row else None
    if save:
        state = args["state"]
        if (type(args["version"]) is not int or args["version"]!=version or state not in STATES
                or previous and previous["state"] in (state,"completed")):
            raise ValueError(STALE)
        version += 1
        doc = dict(format=FORMAT,origin=receipt["origin"],target=site,package=receipt["package"],
                   position=receipt["position"],content=receipt["content"],version=version,
                   state=state,reported=int(time.time()))
        raw = json.dumps(dict(doc,checksum=portable._digest(doc)))
        _decode(raw)
        db.execute("UPDATE desk_device_progress SET version=?,report=? WHERE id=?", (version,raw,row["id"]))
    return dict(title=task["title"],version=version,text=raw,state=_decode(raw)["state"] if raw else None)


def _find(db,key,direction):
    if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_device_progress'").fetchone():
        return db.execute("""SELECT * FROM desk_device_progress
                             WHERE site=? AND package=? AND position=? AND direction=?""",(*key,direction)).fetchone()


def _view(db,row):
    task = db.execute("SELECT * FROM tasks WHERE id=?",(row["task"],)).fetchone()
    current = False
    if task and not task["archived"]:
        try:
            context = [row["site"],portable._project(db),"active"]
            current = portable._choice(task,context)["ref"]==row["binding"]
        except ValueError:
            pass
    doc = _prior(row)
    return dict(reference=row["package"],position=row["position"],target=row["peer"],version=row["version"],
                task=row["task"] if current else None,title=task["title"] if current else None,
                state=doc["state"] if doc else None,reported=doc["reported"] if doc else None)


def process(db,server,req):
    action = req["op"][len("environment-progress-"):]
    args = {k:v for k,v in req.items() if k!="op"}
    roster = device_checks.directory(server)
    write = action in ("track","publish","save")
    db.execute("BEGIN IMMEDIATE" if write else "BEGIN")
    site = device_checks.identity(db,server,roster)
    ledger.require_active(db)
    if write:
        _ensure(db)
    if action=="track":
        return _track(db,site,args)
    if action in ("report","publish"):
        return _report(db,site,args,write)
    if action=="list" and not set(args)-{"before"}:
        before = args.get("before",2**63-1)
        if type(before) is not int or not 0<before<2**63:
            raise ValueError(INVALID)
        rows = []
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='desk_device_progress'").fetchone():
            rows = db.execute("""SELECT * FROM desk_device_progress WHERE site=? AND direction='out'
                                 AND id<? ORDER BY id DESC LIMIT 41""",(site,before)).fetchall()
        return dict(items=[_view(db,r) for r in rows[:40]],before=rows[39]["id"] if len(rows)>40 else None)
    if action not in ("preview","save") or set(args)!=({"text","proof"} if write else {"text"}):
        raise ValueError(INVALID)
    doc = _decode(args["text"])
    row = _find(db,(site,doc["package"],doc["position"]),"out")
    if (not row or doc["origin"]!=site or doc["target"]!=row["peer"] or doc["content"]!=row["content"]):
        raise ValueError(INVALID)
    view = _view(db,row)
    if not view["task"] or doc["version"]<=row["version"] or view["state"]=="completed":
        raise ValueError(STALE)
    proof = portable._digest([doc,dict(row),ledger.meta(db,"project-revision")])
    if not write:
        return dict(previous=view,state=doc["state"],version=doc["version"],reported=doc["reported"],proof=proof)
    if args["proof"]!=proof:
        raise ValueError(STALE)
    db.execute("UPDATE desk_device_progress SET version=?,report=? WHERE id=?",
               (doc["version"],args["text"],row["id"]))
    return dict(saved=True,version=doc["version"])
