"""Deadlines shared by the local app-server stdio clients."""
from desk_catalog import native as _local_text
from contextlib import contextmanager
from contextvars import ContextVar
import os
import selectors
import subprocess
import time


class Unconfirmed(ValueError):
    """Once a write has begun, a missing reply is never evidence of rejection."""

    def __init__(self):
        super().__init__(_local_text('stdio_transport.init'))


_scope = ContextVar("stdio_budget", default=(float("inf"), ()))


@contextmanager
def budget(seconds, cancel=None):
    """Limit a series of calls without changing RPC signatures or other threads."""
    end, stops = _scope.get()
    if cancel is not None:
        stops += (cancel,)
    token = _scope.set((min(end, time.monotonic() + seconds), stops))
    try:
        yield
    finally:
        _scope.reset(token)


class Deadline:
    def __init__(self, seconds, cancel=None):
        end, self.stops = _scope.get()
        self.end = min(end, time.monotonic() + seconds)
        if cancel is not None:
            self.stops += (cancel,)

    def remaining(self):
        # A client can outlive a narrower scope around an individual send.
        end, stops = _scope.get()
        left = min(self.end, end) - time.monotonic()
        if left <= 0 or any(s.is_set() for s in self.stops + stops):
            raise Unconfirmed()
        return min(left, 0.05) if self.stops or stops else left

    def ready(self, selector):
        while not selector.select(self.remaining()):
            pass
        self.remaining()


def write(stream, packet, deadline):
    # All writes go straight to the fd. No buffered bytes can block a flush
    # or close, even if the peer stops reading partway through a JSON line.
    try:
        fd = stream.fileno()
        os.set_blocking(fd, False)
        with selectors.DefaultSelector() as selector:
            selector.register(fd, selectors.EVENT_WRITE)
            data = memoryview(packet)
            while data:
                deadline.ready(selector)
                try:
                    sent = os.write(fd, data[:65536])
                except BlockingIOError:
                    continue
                if not sent:
                    raise Unconfirmed()
                data = data[sent:]
    except OSError as err:
        raise Unconfirmed() from err


def reap(process, grace=0):
    """Called after the last writer exits. Only a clean EOF gets a grace period."""
    try:
        process.stdin.close()
    except OSError:
        pass
    if grace:
        try:
            process.wait(timeout=grace)
            return
        except subprocess.TimeoutExpired:
            pass
    process.terminate()
    try:
        process.wait(timeout=0.15)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=1)
