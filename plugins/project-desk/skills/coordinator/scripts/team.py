"""Coordinator and worker mailbox commands. A delivery never executes message text."""
from desk_catalog import native as _local_text
import argparse
from contextlib import closing
import json
import secrets
import sqlite3
import time

import ledger
import membership
import relay
import threads
import workflow


def directory(db, who, args):
    ledger.check_root(db)
    try:
        verified = threads.project_threads()
        relay.active(db,who,verified)
    except ValueError:
        if who==ledger.meta(db,"coordinator") or not (args.command=="material" or
                (args.command in ("inbox","reply") and getattr(args,"message",None))):
            raise
        verified = membership.request(db,who,args)
    relay.active(db,who,verified)
    return verified


def receive(db,who,args):
    end = time.monotonic()+getattr(args,"wait",0)
    verified = directory(db,who,args)
    while True:
        with db:
            db.execute("BEGIN")
            relay.active(db,who,verified)
            if args.command=="list":
                plans = workflow.summary(db)
                tasks = ledger.snapshot(db)["tasks"]
                return [dict(id=t["id"],title=t["title"],state=t["state"],mine=t["thread"]==who,
                             worker=verified[t["thread"]] or t["label"],revision=t["revision"],
                             **plans[str(t["id"])]) for t in tasks
                        if t["thread"] in verified and not t["archived"]]
            if args.command=="history":
                rows = relay.history(db,None if who==ledger.meta(db,"coordinator") else who,args.after)
                return relay.render(db,rows,[dict(id=k,label=v) for k,v in verified.items()],ledger.meta(db,"coordinator"))
            rows = relay.history(db,who,args.after,inbox=True,outstanding=True,task=args.task,kind=args.kind)
            if getattr(args,"message",None) is not None:
                rows = [r for r in rows if r["id"]==args.message]
        if rows:
            if not getattr(args,"message",None) or getattr(args,"wait",0):
                verified = directory(db,who,args)
            with db:
                db.execute("BEGIN IMMEDIATE")
                ledger.require_active(db)
                relay.active(db,who,verified)
                result = []
                for row in rows:
                    m = relay.get(db,row["id"])
                    if m["recipient"]!=who or m["state"] not in ("pending","read"):
                        continue
                    try:
                        relay.active(db,m["sender"],verified)
                    except ValueError:
                        continue
                    if m["kind"] not in ("handoff","submit","ask","block"):
                        relay.set_state(db,m,"received")
                        row["state"]="received"
                    elif m["kind"]!="handoff":
                        relay.set_state(db,m,"read")
                        row["state"]="read"
                    row["revision"]=ledger.get_task(db,m["task"],True)["revision"]
                    result.append(row)
                if result:
                    return relay.render(db,result,[dict(id=k,label=v) for k,v in verified.items()],ledger.meta(db,"coordinator"))
        if time.monotonic()>=end:
            return []
        time.sleep(min(1,max(0,end-time.monotonic())))


def run(db,args):
    who = ledger.actor()
    guard = ledger.require_active if args.command in ("inbox","cancel","decline","configure") else ledger.require_dispatch
    if args.command not in ("list","history","material"):
        guard(db)
    if args.command in ("inbox","list","history"):
        return receive(db,who,args)
    verified = directory(db,who,args)
    if args.command=="material":
        import batch
        import intake
        with db:
            db.execute("BEGIN")
            relay.active(db,who,verified)
            if who!=ledger.meta(db,"coordinator"):
                assigned = db.execute("""SELECT t.id FROM tasks t JOIN task_links l ON t.id=l.task
                                        WHERE l.worker=? AND l.ended IS NULL AND t.archived=0 AND t.state='working'""", (who,)).fetchall()
                for row in assigned:
                    try:
                        batch.authorize_material(db,row["id"])
                        break
                    except ValueError:
                        continue
                else:
                    raise ValueError(_local_text('team.run'))
            return intake.read(db,args.id)
    with db:
        db.execute("BEGIN IMMEDIATE")
        guard(db)
        req = dict(action=args.command,nonce=args.key or secrets.token_urlsafe(16))
        number = getattr(args,"task",None)
        if args.command=="send":
            if args.target=="lead":
                target = ledger.meta(db,"coordinator")
            elif args.target.isdecimal():
                target = ledger.get_task(db,int(args.target))["thread"]
            else:
                target = args.target
            req.update(kind=args.kind,target=target)
            if getattr(args,"batch",None) is not None:
                req["batch"]=args.batch
        elif args.command=="configure":
            req.update(depends=args.depends,paths=args.path)
        else:
            if not relay.exists(db):
                raise ValueError(_local_text('team.run_2'))
            number = relay.get(db,args.message)["task"]
            req.update(message=args.message)
        t = ledger.get_task(db,number)
        req.update(task=number,revision=t["revision"] if args.revision is None else args.revision)
        if args.command!="configure":
            req.update(text=args.text,file=args.file)
        return relay.process(db,who,verified,req)


def main(argv):
    parser = argparse.ArgumentParser(prog="desk.py team")
    sub = parser.add_subparsers(dest="command",required=True)
    sub.add_parser("list")
    sub.add_parser("material",help=_local_text('team.main_4')).add_argument("id",type=int)
    for command in ("inbox","history"):
        cmd = sub.add_parser(command)
        cmd.add_argument("--after",type=int,default=0)
        if command=="inbox":
            cmd.add_argument("--wait",type=int,default=0)
            cmd.add_argument("--task",type=int)
            cmd.add_argument("--kind")
            cmd.add_argument("--message",type=int,help=_local_text('team.main_5'))
    for command in ("send","reply","accept","decline","cancel","approve","return","configure"):
        cmd = sub.add_parser(command)
        cmd.add_argument("--key",help=_local_text('team.main_2'))
        cmd.add_argument("--revision",type=int)
        if command=="configure":
            cmd.add_argument("task",type=int)
            cmd.add_argument("--depends",type=int,action="append",default=[])
            cmd.add_argument("--path",action="append",default=[])
            continue
        if command=="send":
            cmd.add_argument("task",type=int)
            cmd.add_argument("--batch",metavar="REF")
            cmd.add_argument("target",help=_local_text('team.main_6'))
            cmd.add_argument("kind",choices=["ask","assign","decision","handoff","progress","block","submit"])
        else:
            cmd.add_argument("message",type=int)
        cmd.add_argument("text")
        cmd.add_argument("--file")
    args = parser.parse_args(argv)
    if args.command=="inbox" and args.message is not None:
        if not 0<args.message<2**63:
            parser.error(_local_text('team.main_3'))
        args.after=args.message-1
    if not 0<=getattr(args,"wait",0)<=300:
        parser.error(_local_text('team.main'))
    try:
        with closing(ledger.connect()) as db:
            print(json.dumps(run(db,args),ensure_ascii=False))
    except (ValueError,sqlite3.Error,OSError,OverflowError) as err:
        parser.error(str(err))
