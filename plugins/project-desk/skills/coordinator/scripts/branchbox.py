"""One private, full Git clone per task. No mutation of the project's own repository."""
from desk_catalog import native as _local_text
import base64
import functools
import json
import os
from pathlib import Path
import re
import signal
import stat
import subprocess
import tempfile


class Unknown(ValueError):
    """A push was attempted. Re-read the branch before retrying."""


_HEAD = re.compile(r"desk/t[1-9][0-9]{0,18}-[0-9a-f]{10}")
_SHA = re.compile(r"[0-9a-f]{40}")
_SLUG = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]{1,100}")
_LIMIT = 192 * 1024
_UNSAFE = _local_text('branchbox.labels')
_GIT_ERROR = _local_text('branchbox.labels_2')


def _guard(fn):
    @functools.wraps(fn)
    def wrapped(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (OSError, UnicodeError, subprocess.SubprocessError):
            raise ValueError(_GIT_ERROR) from None
    return wrapped


def _url(slug):
    if (not isinstance(slug, str) or not _SLUG.fullmatch(slug)
            or slug.split("/")[1] in (".", "..") or slug.lower().endswith(".git")):
        raise ValueError(_local_text('branchbox.url'))
    return "https://github.com/" + slug + ".git"


def _validate(key, slug, base, head):
    _url(slug)
    if (not isinstance(key, str) or not re.fullmatch(r"[0-9a-f]{32}", key)
            or not isinstance(head, str) or not _HEAD.fullmatch(head) or not head.endswith("-"+key[:10])):
        raise ValueError(_local_text('branchbox.validate'))
    if (not isinstance(base, str) or not re.fullmatch(r"[a-zA-Z0-9_][a-zA-Z0-9./_-]{0,199}", base)
            or base.lower().startswith(("refs/", "desk/")) or base.upper() == "HEAD" or ".." in base
            or any(not part or part.startswith(".") or part.lower().endswith((".", ".lock"))
                   for part in base.split("/"))):
        raise ValueError(_local_text('branchbox.validate_2'))


def _sha(value):
    if not isinstance(value, str) or not _SHA.fullmatch(value) or value == "0"*40:
        raise ValueError(_local_text('branchbox.sha'))
    return value


def _dir(path, create=False):
    if create:
        path.mkdir(mode=0o700, exist_ok=True)
    if not stat.S_ISDIR(path.lstat().st_mode):
        raise ValueError(_UNSAFE)
    return path


def _root(create=False):
    board = _dir(Path.cwd()/".project-desk")
    return _dir(board/"checkouts", create)


def _git(cwd, *args, data=None, env=None, limit=1024*1024):
    # Never inherit Git configuration, proxy, trace, askpass, credential or hook overrides.
    clean = dict(PATH="/usr/bin:/bin:/usr/sbin:/sbin", LC_ALL="C", HOME="/dev/null",
                 GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null", GIT_ATTR_NOSYSTEM="1",
                 GIT_CEILING_DIRECTORIES=str(cwd.parent), GIT_NO_REPLACE_OBJECTS="1",
                 GIT_OPTIONAL_LOCKS="0", GIT_TERMINAL_PROMPT="0", GIT_ALLOW_PROTOCOL="https",
                 TMPDIR=str(_dir(Path.cwd()/".project-desk")))
    clean.update(env or {})
    command = ["/usr/bin/git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false",
               "-c", "submodule.recurse=false", "-c", "credential.helper=",
               "-c", "http.followRedirects=false", "-c", "fetch.fsckObjects=true", *args]
    # A large diff must not exhaust the panel. Suppress raw diagnostics, which may contain secrets.
    with tempfile.TemporaryFile(dir=clean["TMPDIR"]) as out:
        with subprocess.Popen(command, cwd=cwd, env=clean, stdin=subprocess.PIPE, stdout=out,
                              stderr=subprocess.DEVNULL, start_new_session=True) as proc:
            try:
                proc.communicate(data, timeout=45)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                raise ValueError(_local_text('branchbox.git_2')) from None
            if proc.returncode:
                raise ValueError(_GIT_ERROR)
        if out.tell() > limit:
            raise ValueError(_local_text('branchbox.git'))
        out.seek(0)
        return out.read()


def _network(cwd, slug, args, env=None):
    import forge
    # Only network operations in a fresh private directory receive this environment.
    token = forge.credentials()
    if not token:
        raise ValueError(_local_text('branchbox.network'))
    basic = base64.b64encode(("x-access-token:"+token).encode()).decode("ascii")
    return _git(cwd, *args, env=dict(env or {}, GIT_CONFIG_COUNT="1",
        GIT_CONFIG_KEY_0="http."+_url(slug)+".extraHeader", GIT_CONFIG_VALUE_0="Authorization: Basic "+basic))


def _config(slug, base):
    return (f"""[core]
    repositoryformatversion = 0
    bare = false
    filemode = true
    logallrefupdates = true
    hooksPath = /dev/null
    fsmonitor = false
[user]
    name = Project Desk
    email = project-desk@localhost
[push]
    default = nothing
[remote "origin"]
    url = {_url(slug)}
    fetch = +refs/heads/{base}:refs/remotes/origin/{base}
""").encode()


def _verify_files(directory):
    # Include ignored items and .git metadata. A symlink or shared file can point to another project.
    pending = [directory]
    while pending:
        folder = pending.pop()
        with os.scandir(folder) as entries:
            for entry in entries:
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode):
                    if folder != directory and entry.name.lower() == ".git":
                        raise ValueError(_UNSAFE)
                    pending.append(Path(entry.path))
                elif not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
                    raise ValueError(_UNSAFE)
    meta = _dir(directory/".git")
    for path in ("commondir", "config.worktree", "objects/info/alternates", "objects/info/http-alternates",
                 "info/grafts", "modules", "shallow"):
        if (meta/path).exists():
            raise ValueError(_UNSAFE)


def _commit(path, ref):
    return _sha(_git(path, "rev-parse", "--verify", ref+"^{commit}").decode().strip())


def _tree(path, sha):
    entries = _git(path, "ls-tree", "-rz", "--full-tree", sha, limit=32*1024*1024)
    if any(not row.startswith((b"100644 ", b"100755 ")) or row.lower().endswith((b"\t.gitmodules", b"/.gitmodules"))
           for row in entries.split(b"\0") if row):
        raise ValueError(_local_text('branchbox.tree'))


@_guard
def remote(slug, head):
    url = _url(slug)
    if not isinstance(head, str) or not _HEAD.fullmatch(head):
        raise ValueError(_local_text('branchbox.remote'))
    ref = "refs/heads/"+head
    with tempfile.TemporaryDirectory(dir=_root(True)) as tmp:
        record = _network(Path(tmp), slug, ("ls-remote", "--refs", "--heads", url, ref)).decode().strip()
    if not record:
        return ""
    sha, sep, found = record.partition("\t")
    if not sep or found != ref:
        raise ValueError(_local_text('branchbox.remote_2'))
    return _sha(sha)


@_guard
def create(key, slug, base, head):
    _validate(key, slug, base, head)
    path = _root(True)/key
    if path.exists() or path.is_symlink():
        raise ValueError(_local_text('branchbox.create'))
    if remote(slug, head):
        raise ValueError(_local_text('branchbox.create_2'))
    path.mkdir(mode=0o700)
    _network(path, slug, ("clone", "--no-checkout", "--no-local", "--single-branch", "--no-tags",
                          "--template=", "--branch", base, "--", _url(slug), "."))
    _verify_files(path)
    meta = path/".git"
    (meta/"config").write_bytes(_config(slug, base))
    sha = _commit(path, "refs/remotes/origin/"+base)
    _tree(path, sha)
    (meta/"desk-base").write_text(sha, encoding="ascii")
    _git(path, "checkout", "--no-recurse-submodules", "-b", head, sha)
    return inspect(key, slug, base, head)


@_guard
def inspect(key, slug, base, head):
    _validate(key, slug, base, head)
    path = _dir(_root()/key)
    _verify_files(path)
    meta = path/".git"
    if (meta/"config").read_bytes() != _config(slug, base):
        raise ValueError(_UNSAFE)
    start = _sha((meta/"desk-base").read_text(encoding="ascii"))
    if (_git(path, "symbolic-ref", "HEAD").decode().strip() != "refs/heads/"+head
            or _commit(path, "refs/heads/"+base) != start):
        raise ValueError(_UNSAFE)
    tip = _commit(path, "HEAD")
    _tree(path, tip)
    left, right = _git(path, "rev-list", "--left-right", "--count", start+"..."+tip).split()
    dirty = bool(_git(path, "status", "--porcelain=v1", "-z", "--untracked-files=normal",
                      "--ignore-submodules=all"))
    if any((meta/n).exists() for n in ("MERGE_HEAD","CHERRY_PICK_HEAD","REVERT_HEAD","rebase-merge","rebase-apply")):
        dirty = True
    return dict(path=str(path.relative_to(Path.cwd())), sha=tip, baseSha=start,
                dirty=dirty, ahead=int(right), behind=int(left))


@_guard
def diff(key, slug, base, head):
    state = inspect(key, slug, base, head)
    return _git(Path.cwd()/state["path"], "diff", "--no-ext-diff", "--no-textconv",
                state["baseSha"], state["sha"], "--", limit=_LIMIT).decode("utf-8", "replace")


def _ready(key, slug, base, head, expected_sha):
    state = inspect(key, slug, base, head)
    if state["sha"] != _sha(expected_sha) or state["dirty"] or state["behind"] or not state["ahead"]:
        raise ValueError(_local_text('branchbox.ready'))
    return Path.cwd()/state["path"]


@_guard
def publish(key, slug, base, head, expected_sha, remote_sha):
    path = _ready(key, slug, base, head, expected_sha)
    if remote_sha != "":
        _git(path, "merge-base", "--is-ancestor", _sha(remote_sha), expected_sha)
    current = remote(slug, head)
    if current == expected_sha:
        return current
    if current != remote_sha:
        raise ValueError(_local_text('branchbox.publish_2'))
    # No credentials in the checkout. Push the exact reviewed object, never a moving branch.
    with tempfile.TemporaryDirectory(dir=_root()) as tmp:
        scratch = Path(tmp)
        _git(scratch, "init", "--bare", "--template=", ".")
        access = dict(GIT_ALTERNATE_OBJECT_DIRECTORIES=json.dumps(str(path/".git/objects"), ensure_ascii=False))
        _ready(key, slug, base, head, expected_sha)
        try:
            _network(scratch, slug, ("push", "--porcelain", "--no-verify", _url(slug),
                                     expected_sha+":refs/heads/"+head), access)
            if remote(slug, head) == expected_sha:
                return expected_sha
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    raise Unknown(_local_text('branchbox.publish'))


def _fix_file(name):
    parts = name.split("/")
    denied = {"agents.md","claude.md","memory.md","makefile","dockerfile","jenkinsfile","package.json",
              "pyproject.toml","setup.py","setup.cfg","gemfile","rakefile","cargo.toml","go.mod","go.sum",
              "build.gradle","pom.xml","credentials","id_rsa","id_ed25519","secrets","node_modules"}
    if (any(not part or part.startswith(".") or part.lower() in denied for part in parts)
            or "\\" in name or any(ord(c)<32 for c in name)
            or re.search(r"(?i)(^|/)(requirements[^/]*\.txt|[^/]*(?:secret|credentials?|token)[^/]*)$"
                         r"|(?:\.key|\.pem|\.p\d+|\.env|\.lock|-lock\.json|\.sh|\.ps1)$", name)):
        raise ValueError(_local_text('branchbox.fix_file'))


def _check_patch(path, expected_sha, env):
    # Validate the actual index produced by Git, not just the untrusted patch headers.
    raw = _git(path, "diff-index", "--cached", "--raw", "--no-abbrev", "--no-renames", "-z",
               expected_sha, "--", env=env)
    records = raw.split(b"\0")[:-1]
    if not records or len(records)>24 or len(records)%2:
        raise ValueError(_local_text('branchbox.check_patch'))
    base = _sha((path/".git/desk-base").read_text(encoding="ascii"))
    changed = set(_git(path, "diff", "--name-only", "--no-renames", "-z",
                       base, expected_sha, "--").split(b"\0"))
    for header, name in zip(records[::2], records[1::2]):
        _fix_file(name.decode())
        if name not in changed:
            raise ValueError(_local_text('branchbox.check_patch_2'))
        fields = header.decode().split()
        if len(fields)!=5 or fields[:2]!=[":100644","100644"] or fields[-1]!="M":
            raise ValueError(_local_text('branchbox.check_patch_3'))
        for oid in fields[2:4]:
            blob = _git(path, "cat-file", "blob", _sha(oid), limit=512*1024).decode("utf-8")
            if "\0" in blob:
                raise ValueError(_local_text('branchbox.check_patch_4'))


@_guard
def apply_fix(key, slug, base, head, expected_sha, patch):
    path = _ready(key, slug, base, head, expected_sha)
    if not isinstance(patch, str) or not patch.strip() or len(patch.encode())>_LIMIT or "\0" in patch:
        raise ValueError(_local_text('branchbox.apply_fix'))
    # A throwaway index keeps invalid proposals out of both the real index and worktree.
    with tempfile.TemporaryDirectory(dir=_root()) as tmp:
        env = dict(GIT_INDEX_FILE=str(Path(tmp)/"index"))
        _git(path, "read-tree", expected_sha, env=env)
        _git(path, "apply", "--cached", "--whitespace=error", "-", data=patch.encode(), env=env)
        _check_patch(path, expected_sha, env)
        tree = _sha(_git(path, "write-tree", env=env).decode().strip())
        fixed = _sha(_git(path, "commit-tree", tree, "-p", expected_sha,
                          "-m", "Project Desk: address pull request feedback").decode().strip())
    _ready(key, slug, base, head, expected_sha)
    _git(path, "read-tree", "-u", "-m", expected_sha, fixed)
    _git(path, "update-ref", "refs/heads/"+head, fixed, expected_sha)
    _ready(key, slug, base, head, fixed)
    return fixed
