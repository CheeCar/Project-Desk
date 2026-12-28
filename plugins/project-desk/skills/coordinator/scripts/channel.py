"""One duplex stdio channel per Overview turn. No remote endpoints or public RPC."""
from desk_catalog import native as _local_text
import json
from queue import Queue, Empty
import shutil
import subprocess
import threading

import stdio_transport
import threads


class Occupied(ValueError):
    """A different Codex client owns the writer. No input was submitted."""


class Pipe:
    def __init__(self, on_event, on_close):
        stdio_transport.Deadline(12).remaining()
        self.on_event, self.on_close = on_event, on_close
        self.guard = threading.Lock()
        self.writer = threading.Lock()
        self.stopped = threading.Event()
        self.counter = 0
        self.pending = {}
        self.closed = False
        self.process = subprocess.Popen([shutil.which("codex") or threads.MAC_CLI,
            "app-server", "--stdio"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, env=threads.client_env())
        self.reader = threading.Thread(target=self._read, daemon=True)
        self.reader.start()
        try:
            self.call("initialize", dict(clientInfo=dict(name="project_desk",
                title="Project Desk", version="0.50.1"), capabilities={"experimentalApi": True}))
            self.write(dict(method="initialized", params={}))
        except Exception:
            self.close()
            raise

    def _write(self, obj, deadline):
        deadline.remaining()
        packet = (json.dumps(obj, ensure_ascii=False)+"\n").encode()
        while not self.writer.acquire(timeout=deadline.remaining()):
            pass
        try:
            deadline.remaining()
            stdio_transport.write(self.process.stdin, packet, deadline)
        finally:
            self.writer.release()

    def write(self, obj):
        try:
            self._write(obj, stdio_transport.Deadline(12, self.stopped))
        except stdio_transport.Unconfirmed:
            self.close(abort=True)
            raise

    def call(self, method, params, number=None):
        # The optional third argument makes this usable with threads._list and conversation.page.
        deadline = stdio_transport.Deadline(12, self.stopped)
        with self.guard:
            if self.closed:
                raise stdio_transport.Unconfirmed()
            self.counter += 1
            key = self.counter
            result = self.pending[key] = Queue()
        try:
            self._write(dict(id=key, method=method, params=params), deadline)
            while True:
                try:
                    timeout = deadline.remaining()
                except stdio_transport.Unconfirmed:
                    # EOF can immediately follow an already delivered receipt.
                    timeout = 0
                try:
                    answer = result.get(timeout=timeout)
                    break
                except Empty:
                    if not timeout:
                        raise stdio_transport.Unconfirmed() from None
            if not answer:
                raise stdio_transport.Unconfirmed()
            error = answer.get("error")
            if error:
                if method == "thread/resume" and "already has an active writer" in str(error.get("message","")):
                    raise Occupied(_local_text('channel.call_2'))
                raise ValueError(_local_text('channel.call'))
            return answer["result"]
        except stdio_transport.Unconfirmed:
            self.close(abort=True)
            raise
        finally:
            with self.guard:
                self.pending.pop(key, None)

    def _read(self):
        try:
            while True:
                line = self.process.stdout.readline(16 * 1024 * 1024)
                if not line or not line.endswith(b"\n"):
                    break
                data = json.loads(line)
                if "method" in data:
                    self.on_event(data)
                else:
                    with self.guard:
                        waiter = self.pending.pop(data.get("id"), None)
                        if waiter:
                            waiter.put(data)
        except (OSError, ValueError, KeyError, AttributeError, TypeError):
            pass
        finally:
            self.close(abort=True)
            self.process.stdout.close()
            self.on_close()

    def close(self, abort=False):
        # Never wait on a pipe writer from the reader or a control callback.
        # The reaper alone closes stdin, once all fd access has stopped.
        with self.guard:
            if self.closed:
                return
            self.closed = True
            self.stopped.set()
            grace = 0 if abort or self.pending or self.writer.locked() else 4
            for waiter in self.pending.values():
                waiter.put(None)
            self.pending.clear()

        def reap():
            with self.writer:
                stdio_transport.reap(self.process, grace)

        threading.Thread(target=reap, daemon=False).start()

