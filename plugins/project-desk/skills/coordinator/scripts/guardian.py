"""Opt-in, per-project panel supervisor. The listener, lock and keys survive a
child crash. No service credentials, request bodies or tickets are persisted.
"""
from desk_catalog import native as _local_text
from contextlib import closing
import fcntl
import hashlib
import http.client
from http.server import HTTPServer
import json
import os
from pathlib import Path
import secrets
import select
import signal
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time

import launcher
import ledger
import lifecycle
import quiesce
import panel_upgrade

HERE=Path(__file__).resolve()
CONTROL=ledger.FOLDER/"guard.sock"
LOCK=ledger.FOLDER/"panel.lock"
RECORD=ledger.FOLDER/"panel-exit.json"
ERRORS=(ValueError,OSError,sqlite3.Error,KeyError,TypeError)
BUSY=_local_text('guardian.labels')
STALE=_local_text('guardian.labels_2')
DELAY=(1,2,4,8)


def _version():
    digest=hashlib.sha256(os.fsencode(HERE))
    folder=HERE.parent.parent
    for path in sorted([HERE.parents[3]/"plugin.json",*folder.glob("scripts/*.py"),*folder.glob("assets/*")]):
        if path.is_file():
            digest.update(path.name.encode()+b"\0"+hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def _scope():
    with closing(ledger.connect()) as db:
        ledger.require_lead(db)
        root=Path.cwd()
        info=ledger.FOLDER.lstat()
        if not stat.S_ISDIR(info.st_mode) or info.st_uid!=os.getuid() or info.st_mode&0o077:
            raise ValueError(_local_text('guardian.scope'))
        return [str(root),root.stat().st_dev,root.stat().st_ino,ledger.actor(),*lifecycle._board(db)]


def _locked(fd):
    info=os.fstat(fd)
    if (not stat.S_ISREG(info.st_mode) or info.st_uid!=os.getuid() or info.st_nlink!=1
            or not os.path.samestat(info,LOCK.lstat())):
        raise ValueError(STALE)
    fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)


def _record(reason,code=None):
    value=dict(reason=reason,exitCode=code,utc=time.strftime("%Y-%m-%d %H:%M:%S",time.gmtime()))
    try:
        with tempfile.NamedTemporaryFile(mode="w",dir=ledger.FOLDER,delete=False) as f:
            json.dump(value,f)
        os.replace(f.name,RECORD)
    except OSError:
        pass
    return value


def _previous():
    try:
        with os.fdopen(os.open(RECORD,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as f:
            if not stat.S_ISREG(os.fstat(f.fileno()).st_mode):
                return
            v=json.loads(f.read(2048))
            if (isinstance(v,dict) and v.get("reason") in ("crash","stopped","restart","changed","failed","normal")
                    and (v.get("exitCode") is None or type(v["exitCode"]) is int)
                    and time.strptime(v["utc"],"%Y-%m-%d %H:%M:%S")):
                return {k:v[k] for k in ("reason","exitCode","utc")}
    except ERRORS:
        return None


def _send(sock,data):
    sock.sendall(json.dumps(data,separators=(",",":")).encode())


def _credentials(access):
    return [access.session,access.key,access.basic_key]


class Worker:
    def __init__(self,sock,config):
        self.sock=sock
        self.parent=config["parent"]
        self.summary=config["summary"]
        self.closing=None

    def request(self,server,action):
        if action not in ("stop","restart") or self.closing:
            raise ValueError(BUSY)
        with server.lifecycle.admission("service-control"),closing(ledger.connect()) as db:
            server.lifecycle._admin(db,server,True)
            hub=server.chats.hub
            with hub.lock:
                active=any(run.active for run in hub.by_id.values())
            if (self.closing or active or server.lifecycle.uploads or quiesce.counts(db,server.owner)["running"] or
                    server.git.worker and server.git.worker.is_alive()):
                raise ValueError(BUSY)
            # Mark intent before normal cleanup. A stop cannot turn into a
            # restart if the child exits abnormally during teardown.
            _send(self.sock,dict(ending=action))
            self.closing=action
            server.scheduler.stop_event.set()
            server.lifecycle.retired=True
            server.lifecycle.retire_reason=_local_text('guardian.request')

    def restored(self,server):
        _send(self.sock,dict(restored=_scope(),keys=_credentials(server.access)))


def _worker(channel,listener,lock):
    import panel
    _locked(lock)
    with socket.socket(fileno=channel) as sock:
        config=json.loads(sock.recv(8192))
        if os.getppid()!=config["parent"] or _scope()!=config["scope"] or config["version"]!=_version():
            raise ValueError(STALE)
        with panel.make_server(listener=listener) as srv:
            srv.guard=Worker(sock,config)
            if _scope()!=config["scope"] or list(srv.lifecycle.board)!=config["scope"][4:]:
                raise ValueError(STALE)
            srv.access.session,srv.access.key,srv.access.basic_key=config["keys"]
            if config.get("upgrade"):
                srv.upgrade=panel_upgrade.Handoff(srv,config["upgrade"])
            srv.timeout=0.35
            with launcher.local_socket(srv,panel.owner,ledger.actor()):
                panel.serve(srv,lambda:_send(sock,dict(ready=True)))


def _control(path,body):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(4)
        s.connect(str(path))
        s.sendall(body)
        s.shutdown(socket.SHUT_WR)
        return s.recv(2048)


def _query(action):
    try:
        return json.loads(_control(CONTROL,(action+" "+ledger.actor()).encode()))
    except (OSError,ValueError):
        return None


def _occupied():
    # Losing contact with the Unix socket alone does not prove shutdown.
    try:
        with os.fdopen(os.open(LOCK,os.O_RDONLY|os.O_NOFOLLOW|os.O_NONBLOCK),"rb") as f:
            _locked(f.fileno())
    except FileNotFoundError:
        return False
    except BlockingIOError:
        return True
    return False


def command(action):
    if action=="guard":
        import auto_migrate
        auto_migrate.startup()
    scope=_scope()
    port,path=launcher.address()
    before=_query("status")
    grant=previous=None
    if action=="stop-for-upgrade":
        try:
            grant=panel_upgrade.prepare(before)
            previous=RECORD.lstat() if RECORD.exists() else None
            if before!=_query("status") or _scope()!=scope:
                raise ValueError(STALE)
        except (OSError,KeyError,TypeError,AttributeError,sqlite3.Error,http.client.HTTPException):
            raise ValueError(panel_upgrade.INVALID) from None
        action="stop"
    if action=="status":
        if not before:
            state="occupied" if _occupied() else "stopped"
            before=dict(state=state,lastExit=_previous(),port=port)
        print(json.dumps(before))
        return
    if action=="stop" or action=="restart" and before:
        if not before:
            if action=="stop" and LOCK.is_file() and not _occupied():
                with os.fdopen(os.open(LOCK,os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK),"r+") as held:
                    _locked(held.fileno())
                    if panel_upgrade.take(RECORD,cancel=True):
                        print(json.dumps(dict(state="stopped",upgradeCancelled=True)))
                        return
            raise ValueError(_local_text('guardian.command_2'))
        if action=="restart" and before["version"]!=_version():
            raise ValueError(STALE)
        result=_query(action)
        if not result or not result.get("accepted"):
            raise ValueError(BUSY)
    elif not before:
        with os.fdopen(os.open(LOCK,os.O_RDWR|os.O_CREAT|os.O_NOFOLLOW|os.O_NONBLOCK,0o600),"r+") as f:
            try:
                _locked(f.fileno())
            except BlockingIOError:
                pass  # An overlapping start can win. Never take over a foreground panel.
            else:
                if action!="guard":
                    panel_upgrade.take(RECORD,cancel=True)
                subprocess.Popen([sys.executable,"-B",str(HERE),"supervise",str(f.fileno())],
                    pass_fds=(f.fileno(),),start_new_session=True,stdin=subprocess.DEVNULL,
                    stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    elif action=="guard" and before["state"]=="failed":
        raise ValueError(_local_text('guardian.command_3'))
    end=time.monotonic()+12
    while time.monotonic()<end:
        current=_query("status")
        if action=="stop":
            if current is None and not _occupied():
                if grant:
                    with os.fdopen(os.open(LOCK,os.O_RDWR|os.O_NOFOLLOW|os.O_NONBLOCK),"r+") as held:
                        _locked(held.fileno())
                        panel_upgrade.seal(RECORD,grant,previous)
                    print(json.dumps(dict(state="stopped",upgrade=True,expiresIn=panel_upgrade.WINDOW)))
                    return
                print(json.dumps(dict(state="stopped")))
                return
        elif current and current["state"]=="running" and (
                action!="restart" or not before or current["generation"]!=before["generation"]):
            if current["version"]!=_version() or scope!=_scope():
                raise ValueError(STALE)
            ticket=launcher._reuse(False,ledger.actor())
            launcher.announce(f"http://127.0.0.1:{port}{path}",False,ticket)
            return
        time.sleep(.1)
    raise ValueError(_local_text('guardian.command'))


class Supervisor:
    def __init__(self,lock):
        self.lock=lock
        self.scope=_scope()
        self.version=_version()
        self.access=launcher.Access()
        self.upgrade=panel_upgrade.take(RECORD)
        if self.upgrade:
            # Only the public tab identifier is retained. Both role keys rotate.
            self.access.session=self.upgrade["session"]
        self.generation=secrets.token_hex(12)
        self.state="starting"
        self.child=self.channel=self.ending=None
        self.exits=[]
        self.last=_previous()
        self.retry=0
        self.stopping=False
        self.restarts=0

    def status(self):
        return dict(state=self.state,port=launcher.address()[0],supervisor=os.getpid(),
                    child=self.child.pid if self.child else None,generation=self.generation,version=self.version,
                    restarts=self.restarts,lastExit=self.last,retrySeconds=max(0,int(self.retry-time.monotonic()+.99)))

    def valid(self):
        _locked(self.lock)
        if self.scope!=_scope() or self.version!=_version():
            raise ValueError(STALE)

    def start(self,http):
        self.valid()
        self.state="starting"
        self.generation=secrets.token_hex(12)
        self.channel,peer=socket.socketpair(type=socket.SOCK_DGRAM)
        with peer:
            fds=(peer.fileno(),http.fileno(),self.lock)
            self.child=subprocess.Popen([sys.executable,"-B",str(HERE),"child",*map(str,fds)],pass_fds=fds)
            _send(self.channel,dict(parent=os.getpid(),scope=self.scope,version=self.version,keys=_credentials(self.access),
                   upgrade=self.upgrade,
                   summary=dict(generation=self.generation,restarts=self.restarts,lastExit=self.last)))
            self.upgrade=None
        self.started=time.monotonic()

    def message(self):
        try:
            body=self.channel.recv(8192)
        except ConnectionResetError:
            return False  # macOS reports peer death as ECONNRESET on a datagram pair.
        if not body:
            return False
        m=json.loads(body)
        if m.get("ready"):
            self.state="running"
        elif m.get("ending") in ("stop","restart"):
            self.ending=m["ending"]
            self.state="stopping"
        elif "restored" in m:
            if m["restored"][:6]!=self.scope[:6] or _scope()!=m["restored"]:
                raise ValueError(STALE)
            self.scope=m["restored"]
            self.access.session,self.access.key,self.access.basic_key=m["keys"]
        return True

    def exited(self,code):
        while select.select([self.channel],[],[],0)[0]:
            if not self.message():
                break
        self.channel.close()
        self.child=self.channel=None
        now=time.monotonic()
        if self.ending=="stop" or code==0 and not self.ending:
            if not self.same_folder():
                self.stopping=True
                return
            _record("stopped" if self.ending else "normal",code)
            self.stopping=True
            return
        self.valid()
        if self.ending=="restart":
            self.last=_record("restart",code)
            self.retry=now
        else:
            self.exits=[at for at in self.exits if now-at<90]+[now]
            if len(self.exits)>len(DELAY):
                self.state="failed"
                self.last=_record("failed",code)
                return
            self.retry=now+DELAY[len(self.exits)-1]
            self.last=_record("crash",code)
        self.ending=None
        self.state="backoff"
        self.restarts+=1

    def same_folder(self):
        try:
            info=ledger.FOLDER.lstat()
            return (stat.S_ISDIR(info.st_mode) and info.st_uid==os.getuid() and not info.st_mode&0o077
                    and self.scope[4:6]==[info.st_dev,info.st_ino])
        except OSError:
            return False

    def control(self,action):
        if self.child:
            if self.state!="running":
                return False
            return _control(launcher.CONTROL,b"PD3 "+action.encode()+b" "+ledger.actor().encode())==b"accepted"
        if action=="stop":
            self.stopping=True
            _record("stopped")
        elif action=="restart":
            self.valid()
            self.exits.clear()
            self.state="backoff"
            self.retry=0
        return True

    def run(self,http,local):
        check_at=0
        while not self.stopping:
            if self.child:
                code=self.child.poll()
                if code is not None:
                    self.exited(code)
                    continue
                if self.state=="starting" and time.monotonic()-self.started>30:
                    self.child.terminate()
            elif self.state!="failed" and time.monotonic()>=self.retry:
                self.start(http)
            elif time.monotonic()>=check_at:
                self.valid()
                check_at=time.monotonic()+3
            watch=[local,self.channel if self.child else http]
            for obj in select.select(watch,[],[],.2)[0]:
                if obj is self.channel:
                    self.message()
                elif obj is http:
                    http.handle_request()
                else:
                    with local.accept()[0] as conn:
                        conn.settimeout(1)
                        try:
                            request=launcher._message(conn)
                            for action in ("status","stop","restart"):
                                if request==(action+" "+ledger.actor()).encode():
                                    result=self.status() if action=="status" else dict(accepted=self.control(action))
                                    _send(conn,result)
                        except ERRORS:
                            pass


def _supervise(lock):
    import panel
    _locked(lock)
    guard=Supervisor(lock)
    class Recovery(panel.Handler):
        def setup(self):
            super().setup()
            self.connection.settimeout(1)

        def do_GET(self):
            if self.path=="/session" and self.headers.get("Host")==self.server.host:
                info=dict(session=guard.access.session,guarded=True,recovery=guard.state)
                if guard.state=="failed":
                    info["exitCode"]=guard.last["exitCode"]
                return self.output(200,info)
            super().do_GET()

        def do_POST(self):
            # No ordinary operation is held for later dispatch or replayed.
            if (self.path=="/api" and self.headers.get("Origin")=="http://"+self.server.host
                    and self.headers.get("Host")==self.server.host and not self.headers.get("Transfer-Encoding")
                    and self.headers.get_content_type()=="application/json"
                    and guard.access.can_edit(self.headers.get("X-Desk-Token"))
                    and guard.state=="failed"):
                try:
                    n=int(self.headers["Content-Length"])
                    if 0<n<512 and json.loads(self.rfile.read(n))==dict(op="service-control",action="restart"):
                        guard.control("restart")
                        return self.output(200,dict(accepted=True))
                except ERRORS:
                    pass
            self.output(503,dict(error=_local_text('guardian.do_POST'),recovery=guard.state))

    def shutdown(*_):
        guard.stopping=True
    signal.signal(signal.SIGTERM,shutdown)
    signal.signal(signal.SIGINT,shutdown)
    if CONTROL.is_socket():
        CONTROL.unlink()
    try:
        with HTTPServer(("127.0.0.1",launcher.address()[0]),Recovery) as http, socket.socket(socket.AF_UNIX) as local:
            http.host=f"127.0.0.1:{http.server_port}"
            http.access=guard.access  # Same public session ID for the recovery page.
            local.bind(str(CONTROL))
            os.chmod(CONTROL,0o600)
            local.listen(8)
            guard.run(http,local)
    except ERRORS as err:
        if guard.same_folder():
            _record("changed" if isinstance(err,ValueError) else "failed")
    finally:
        if guard.child and guard.child.poll() is None:
            guard.child.terminate()
            guard.child.wait(timeout=5)
        if guard.same_folder():
            for path in (CONTROL,launcher.CONTROL):
                if path.is_socket() and not path.is_symlink():
                    path.unlink(missing_ok=True)


if __name__=="__main__":
    if sys.argv[1]=="supervise":
        _supervise(int(sys.argv[2]))
    elif sys.argv[1]=="child":
        try:
            _worker(*map(int,sys.argv[2:]))
        except KeyboardInterrupt:
            pass
