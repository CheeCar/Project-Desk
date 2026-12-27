"""One non-interactive Cloud invocation. Never resume, replay or fall back to local execution."""
from contextlib import contextmanager
import json
import os
from pathlib import Path
import re
import selectors
import shutil
import subprocess
import tempfile

import portable
import stdio_transport
import threads


def _env():
    # The installed CLI reads its own saved sign-in. Do not forward API keys,
    # repository settings, local thread identity or the shell's working folder.
    return dict({k: os.environ[k] for k in ("HOME", "CODEX_HOME") if k in os.environ},
                PATH="/usr/bin:/bin", LANG="en_US.UTF-8")


def _binary():
    path = Path(shutil.which("codex") or threads.MAC_CLI).resolve(strict=True)
    if Path.cwd() in path.parents or not path.is_file() or not os.access(path, os.X_OK):
        raise ValueError
    f = path.stat()
    return (str(path), f.st_dev, f.st_ino, f.st_mtime_ns, f.st_size)


def capability():
    """Local syntax only. This does not check account, target access or billing."""
    try:
        binary = _binary()
        with tempfile.TemporaryDirectory() as empty:
            result = subprocess.run([binary[0], "exec", "--help"], cwd=empty, env=_env(),
                                    stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                    stderr=subprocess.DEVNULL, timeout=4, check=True)
        flags = set(re.findall(rb"(?m)^\s*(--[a-z-]+)(?=\s|$)", result.stdout))
        if {b"--cloud", b"--json"} <= flags and binary == _binary():
            return binary, b"--env" in flags
    except (ValueError, OSError, subprocess.SubprocessError, RuntimeError):
        pass


def run_id(value):
    return (isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{2,95}", value)
            and not re.match(r"(?i)(sk-|gh[pousr]_|github_pat_|xox[baprs]-|AKIA|ASIA)", value))


def _lines(child, deadline, diagnostic):
    pending = b""
    total = 0
    with selectors.DefaultSelector() as poll:
        poll.register(child.stdout, selectors.EVENT_READ)
        poll.register(child.stderr, selectors.EVENT_READ)
        while poll.get_map():
            ready = poll.select(deadline.remaining())
            if not ready:
                continue
            source = ready[0][0].fileobj
            part = os.read(source.fileno(), 65536)
            if not part:
                poll.unregister(source)
            if source is child.stderr:
                # Only an exact pre-input rejection with no events establishes
                # non-submission. Never store or surface raw diagnostics.
                diagnostic.extend(part[:max(0, 512-len(diagnostic))])
                continue
            total += len(part)
            if total > 8 * 1024 * 1024:
                raise ValueError
            lines = (pending + part).split(b"\n")
            pending = lines.pop()
            if not part and pending:
                lines.append(pending)
            for line in lines:
                if line.strip():
                    yield json.loads(line.decode(), object_pairs_hook=portable._unique)
            if len(pending) > 1024 * 1024:
                raise ValueError


class Stream:
    """Accept a single ordered turn from the exact child pipe. Messages are data."""
    def __init__(self, target):
        self.target = target
        self.environment = None
        self.run = self.end = self.turn = None
        self.started = False
        self.commands = 0
        self.errors = 0
        self.result = ""
        self.seen = set()

    def _identity(self, event):
        for key in ("environment_id", "environmentId", "env_id"):
            if key not in event:
                continue
            value = event[key]
            if (not run_id(value) or self.target != "default" and value != self.target
                    or self.environment and self.environment != value):
                raise ValueError
            self.environment = value
        if event.get("local") or event.get("cloud") is False or event.get("runner", "cloud") != "cloud":
            raise ValueError
        for key in ("threadId", "thread_id"):
            if key in event and event[key] != self.run:
                raise ValueError
        for key in ("turnId", "turn_id"):
            if key in event:
                if not run_id(event[key]) or self.turn and self.turn != event[key]:
                    raise ValueError
                self.turn = event[key]

    def feed(self, event):
        if not isinstance(event, dict) or self.end:
            raise ValueError
        kind = event.get("type")
        if kind == "thread.started":
            if self.run or not run_id(event.get("thread_id")):
                raise ValueError
            self.run = event["thread_id"]
            self._identity(event)
            return "queued"
        if not self.run:
            raise ValueError
        self._identity(event)
        if kind == "turn.started" and not self.started:
            self.started = True
            return "running"
        if kind == "turn.failed":
            self.end = "failed"
        elif kind == "turn.completed" and self.started:
            if event.get("error") or event.get("status", "completed") != "completed":
                raise ValueError
            self.end = "completed"
        elif self.started and kind in ("item.started", "item.updated", "item.completed"):
            item = event["item"]
            if not isinstance(item, dict):
                raise ValueError
            self._identity(item)
            if kind != "item.completed":
                return
            key = item["id"]
            if not isinstance(key, str) or not key or key in self.seen:
                raise ValueError
            self.seen.add(key)
            if item["type"] == "agent_message":
                text = item["text"]
                if not isinstance(text, str) or len(text.encode()) > 65536 or "\x00" in text:
                    raise ValueError
                self.result = text
            if item["type"] == "command_execution":
                if (item.get("status") == "completed" and type(item.get("exit_code")) is int
                        and item["exit_code"] == 0):
                    self.commands += 1
                else:
                    self.errors += 1
        else:
            raise ValueError

    def finish(self, code):
        if self.end == "failed":
            return "failed"
        if self.end == "completed" and code == 0 and self.result.strip():
            return "completed"
        return "unknown"


@contextmanager
def launch(cap, target, prompt, *, before_input=None):
    binary, named = cap
    if _binary() != binary or target != "default" and not named:
        raise NotStarted
    argv = [binary[0], "exec", "--cloud", "--json"]
    if target != "default":
        argv += ["--env", target]
    with tempfile.TemporaryDirectory() as empty:
        # A fresh, unborn Git repository. No checkout, origin, hooks, host
        # trust change, repository discovery from the project or Git templates.
        subprocess.run(["/usr/bin/git", "init", "--quiet", "--template="], cwd=empty,
                       env=dict(PATH="/usr/bin:/bin", HOME=empty, GIT_CONFIG_NOSYSTEM="1",
                                GIT_CONFIG_GLOBAL=os.devnull),
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       check=True, timeout=5)
        child = subprocess.Popen(argv + ["-"], cwd=empty, env=_env(), stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, bufsize=0)
        try:
            try:
                if before_input:
                    before_input()
                stdio_transport.write(child.stdin, prompt.encode(), stdio_transport.Deadline(5))
            except stdio_transport.Unconfirmed:
                child.incomplete_prompt = True
            child.stdin.close()
            yield child
        finally:
            if child.poll() is None:
                stdio_transport.reap(child)
            child.stdout.close()
            child.stderr.close()


class NotStarted(ValueError):
    """No child could have received a request."""


def collect(child, stream, progress):
    deadline = stdio_transport.Deadline(1800)
    diagnostic = bytearray()
    for event in _lines(child, deadline, diagnostic):
        state = stream.feed(event)
        if state:
            progress(state)
    code = child.wait(timeout=deadline.remaining())
    if not stream.run and code == 1 and len(diagnostic)<512 and bytes(diagnostic).strip() in (
            b"Error: Not inside a trusted directory and --skip-git-repo-check was not specified.",
            b"No prompt provided via stdin."):
        return "notStarted"
    if getattr(child, "incomplete_prompt", False):
        return "unknown"
    return stream.finish(code)
