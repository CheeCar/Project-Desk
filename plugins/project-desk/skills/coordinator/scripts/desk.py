"""Coordinator CLI. Explicit thread resolutions can also sync a linked Codex section."""
import argparse
import json
import sqlite3
import sys
from pathlib import Path
sys.dont_write_bytecode = True
from desk_catalog import native as _local_text
import ledger
import threads
import sidebar

if sys.argv[1:2]==["sidebar-desktop"]:
    import sidebar_desktop
    sidebar_desktop.main(sys.argv[2:])
    sys.exit()
if sys.argv[1:2]==["native"]:
    import native_entry
    native_entry.main(sys.argv[2:])
    sys.exit()
if sys.argv[1:2]==["decision"]:
    import direct
    direct.main(sys.argv[2:])
    sys.exit()
if sys.argv[1:2]==["notify"]:
    import thread_mail
    thread_mail.main(sys.argv[2:])
    sys.exit()
if sys.argv[1:2]==["keep"]:
    import keep_list
    keep_list.main(sys.argv[2:])
    sys.exit()
if sys.argv[1:2]==["goal"]:
    import thread_goal
    thread_goal.main(sys.argv[2:])
    sys.exit()
if sys.argv[1:2]==["settings"]:
    import settings_cli
    settings_cli.main(sys.argv[2:])
    sys.exit()
if sys.argv[1:2]==["team"]:
    import team
    team.main(sys.argv[2:])
    sys.exit()
if sys.argv[1:2]==["review"]:
    import reviews
    reviews.main(sys.argv[2:])
    sys.exit()
if sys.argv[1:2]==["backup"]:
    import backup_cli
    backup_cli.main(sys.argv[2:])
    sys.exit()

parser = argparse.ArgumentParser()
commands = parser.add_subparsers(dest="cmd", required=True)
commands.add_parser("native", help=_local_text("native_entry.help"))
commands.add_parser("sidebar-desktop", help=_local_text("sidebar.desktop_help"))
commands.add_parser("upgrade-preview", help=_local_text('desk.labels_10')).add_argument("--retry-backup",action="store_true")
commands.add_parser("upgrade-recover-journal",help=_local_text('desk.labels'))
commands.add_parser("backup", help=_local_text('desk.labels_2'))
commands.add_parser("review", help=_local_text('desk.labels_3'))
commands.add_parser("decision",help=_local_text('desk.labels_4'))
commands.add_parser("goal", help=_local_text('desk.labels_5'))
commands.add_parser("notify", help=_local_text('desk.labels_6'))
commands.add_parser("sidebar-link", help=_local_text('desk.labels_11')).add_argument("name")
commands.add_parser("sidebar-unlink", help=_local_text('desk.labels_7'))
commands.add_parser("sidebar-retry", help=_local_text('desk.labels_12')).add_argument("thread")
cloud = commands.add_parser("cloud-status", help=_local_text('desk.labels_8'), allow_abbrev=False)
for field in ("total", "runnable", "linked"):
    cloud.add_argument("--" + field, type=int, required=True)
for name, fields in dict(init="goal", upgrade="", add="title acceptance", bind="id thread label",
                         unbind="id", archive="id", restore="id", threads="", set="id state note",
                         decide="decision", show="", board="", history="id", lead="", attach="id path",
                         **{op:"thread" for op in ledger.WORKER_OPS}).items():
    p = commands.add_parser(name)
    if name == "upgrade":
        p.add_argument("--retry-backup",action="store_true",help=_local_text('desk.labels_13'))
    for field in fields.split():
        p.add_argument(field, type=int if field == "id" else str,
                       choices=list(ledger.STATES) if field == "state" else None)
    if name == "lead":
        p.add_argument("--from", dest="previous", help=argparse.SUPPRESS)
a = parser.parse_args()
if any(isinstance(v, str) and not v.strip() for v in vars(a).values()):
    parser.error(_local_text('desk.labels_9'))


def run(db):
    if a.cmd in ("sidebar-link", "sidebar-unlink"):
        return sidebar.configure(db, getattr(a, "name", None))
    if a.cmd == "init":
        db.execute("INSERT INTO project VALUES (?)", (a.goal,))
        return
    if a.cmd == "bind":
        ledger.require_lead(db)
        ledger.get_task(db, a.id)
        if not threads.THREAD_ID.fullmatch(a.thread) or a.thread == ledger.actor():
            raise ValueError(_local_text('desk.run'))
        verified = threads.project_threads()
    if a.cmd in sidebar.OPS or a.cmd == "upgrade":
        ledger.require_lead(db)
        if ledger.meta(db, "root") not in (None, str(Path.cwd())):
            raise ValueError(_local_text('desk.run_2'))
        if a.cmd in sidebar.OPS:
            return sidebar.change(db, a.thread, a.cmd, editor=True)
        verified = {} if ledger.meta(db,"schema")==ledger.SCHEMA else threads.project_threads()
    readonly = a.cmd in ("show", "board", "history", "threads")
    db.execute("BEGIN" if readonly else "BEGIN IMMEDIATE")
    if a.cmd == "upgrade":
        if ledger.meta(db, "schema") != ledger.SCHEMA:
            ledger.require_active(db)
        ledger.upgrade(db, verified, retry=a.retry_backup)
        return
    ledger.check_root(db)
    if not readonly and a.cmd not in ("init","upgrade"):
        ledger.require_active(db)
    if a.cmd == "lead":
        ledger.lead_here(db, a.previous)
        return
    if not readonly or a.cmd == "threads":
        ledger.require_lead(db)
    if a.cmd in ("unbind","set","archive","restore","bind","attach"):
        tid = getattr(a, "thread", None)
        if a.cmd == "unbind":
            # Unbinding also bumps the worker revision used to verify the handover.
            tid = ledger.get_task(db, a.id, include_archived=True)["thread"]
        ledger.check_handover(db, tid, getattr(a, "id", None))
    if a.cmd == "cloud-status":
        if not (0 <= a.runnable <= a.total <= 100000 and 0 <= a.linked <= a.total):
            raise ValueError(_local_text('desk.run_3'))
        status = dict(total=a.total, runnable=a.runnable, linked=a.linked,
                      utc=db.execute("SELECT CURRENT_TIMESTAMP").fetchone()[0])
        ledger.put(db, "cloud-status", json.dumps(status, separators=(",", ":")))
        return status
    if a.cmd in ("show", "board"):
        data = ledger.snapshot(db)
        sidebar.decorate(db, data)
        data["projectState"]=ledger.project_state(db)
        if a.cmd == "show":
            print(json.dumps(data, ensure_ascii=False, indent=2))
        else:
            print(data["goal"], "·", {"active":_local_text('desk.run_6'),"paused":_local_text('desk.run_7'),"archived":_local_text('desk.run_8')}[data["projectState"]], _local_text('desk.run_4'))
            print(_local_text('desk.run_9').format(**data["counts"]))
            for key, label in ledger.STATES.items():
                group = [t for t in data["tasks"] if t["state"] == key]
                if group:
                    print("\n", label, len(group))
                    for t in group:
                        tag = _local_text('desk.run_8') if t["archived"] else t["label"] or _local_text('desk.run_10')
                        print(f"  #{t['id']} {t['title']} · {tag} · {t['updated']}")
                        print("    ", t["note"] or t["acceptance"])
            for d in data["decisions"]:
                print(_local_text('desk.run_5'), d["detail"])
    elif a.cmd == "threads":
        available = threads.project_threads()
        available.pop(ledger.actor(), None)
        available.pop(ledger.pending_coordinator(db), None)
        print(json.dumps({tid:name for tid,name in available.items() if not ledger.former_coordinator(db,tid)},
                         ensure_ascii=False, indent=2))
    elif a.cmd == "history":
        ledger.get_task(db, a.id, include_archived=True)
        print(json.dumps(ledger.rows(db, "SELECT * FROM events WHERE task=? ORDER BY rowid", (a.id,)),
                         ensure_ascii=False))
    elif a.cmd == "add":
        print("#" + str(ledger.add(db, a.title, a.acceptance)), a.title)
    elif a.cmd == "decide":
        import desk_memory
        ledger.event(db, None, a.decision)
        desk_memory.capture(db,a.decision)
    elif a.cmd == "attach":
        ledger.attach(db, a.id, a.path)
    elif a.cmd == "bind":
        ledger.bind(db, a.id, a.thread, a.label, verified)
    elif a.cmd == "unbind":
        ledger.unbind(db, a.id)
    elif a.cmd in ("archive", "restore"):
        ledger.archive(db, a.id, restore=a.cmd == "restore")
    else:
        ledger.update(db, a.id, a.state, a.note)


try:
    if a.cmd == "upgrade-recover-journal":
        import compatibility
        print(json.dumps(compatibility.recover_journal(), ensure_ascii=False, indent=2))
        sys.exit()
    if a.cmd in ("upgrade-preview", "upgrade"):
        import compatibility
        info = compatibility.preview(retry=a.retry_backup)
        if a.cmd == "upgrade-preview":
            print(json.dumps(info, ensure_ascii=False, indent=2))
            sys.exit()
        if info["state"] == "blocked":
            raise ValueError(info["summary"] + " ".join(info["risks"]))
    with ledger.connect(create=a.cmd == "init", upgrade=a.cmd == "upgrade") as db:
        result = run(db)
    if a.cmd in ("cloud-status", "sidebar-link", "sidebar-unlink", "resolve-thread", "reopen-thread", "sidebar-retry"):
        print(json.dumps(result))
except (ValueError, OSError, sqlite3.Error) as err:
    parser.error(str(err))
