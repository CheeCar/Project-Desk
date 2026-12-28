"""Check, install, verify, or uninstall Project Desk on macOS."""
import argparse
import ctypes
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import uuid

ROOT = Path(__file__).absolute().parent
MARKET = "desk-local"
NAME = "project-desk"
PLUGIN = NAME + "@" + MARKET
SOURCE = Path("plugins") / NAME
INDEX = Path(".agents/plugins/marketplace.json")
ENTRY = Path("entry/project-desk-entry")
CACHE = Path("plugins/cache") / MARKET / NAME
SKILL = Path("skills") / ENTRY.name
STATE = ".project-desk-setup"
MAC_CLI = "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"
CONFIG = "config.toml"
MAX_CONFIG = 8 * 1024 * 1024
VERSION = re.compile(r"[0-9]{1,6}[.][0-9]{1,6}[.][0-9]{1,6}")
CONFLICT = "Existing or changed installation. Preserve it and follow the migration steps in INSTALL.md."
UNSAFE = "Unexpected path, owner, permissions, or link. Check the selected locations."
STALE = "The files changed. Stop other writers and run the check again."
INVALID = "Incomplete local package. Extract the complete release, including the hidden .agents folder."
CHECK = "The local CLI could not verify a matching installation in the temporary profile."
PUBLICATION = ("Settings changed or publication could not be verified. Stop all writers. Keep the current "
               "profile and the printed recovery directory. See Interrupted setup in RECOVERY.md.")


class Stop(Exception):
    pass


def require(condition, message=UNSAFE):
    if not condition:
        raise Stop(message)


def parse(raw):
    try:
        try:
            import tomllib as reader
        except ImportError:
            try:
                import tomli as reader
            except ImportError:
                from pip._vendor import tomli as reader
    except ImportError:
        raise Stop("The installer needs a TOML reader. Use Python 3.11 or newer.") from None
    try:
        return reader.loads(raw.decode("utf-8"))
    except (UnicodeError, ValueError, RecursionError):
        raise Stop("Cannot verify the TOML settings. Check syntax before continuing.") from None


def digest(body):
    return hashlib.sha256(body).hexdigest()


def exists(path):
    return os.path.lexists(path)


def directory(path):
    require(path.is_absolute() and path.resolve() == path)
    info = path.lstat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o022)
    return info.st_dev, info.st_ino


def check_path(home, relative, create=False):
    directory(home)
    here = home
    for part in relative.parts:
        require(part not in ("", ".", "..", "/"))
        here /= part
        if not exists(here):
            if not create:
                continue
            here.mkdir(mode=0o700)
        directory(here)
    return here


def read(path, limit=MAX_CONFIG):
    require(path.resolve() == path)
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid() and info.st_nlink == 1
                and info.st_size <= limit and not info.st_mode & 0o7022)
        body = stream.read(limit+1)
        require(len(body) == info.st_size and os.path.samestat(path.lstat(), info), STALE)
        return body


def inventory(folder):
    """Compare every regular file, including hidden ones. No following links."""
    files = {}
    def visit(current):
        directory(current)
        for path in sorted(current.iterdir()):
            require(path.name not in (".git", ".project-desk", ".codex", "__pycache__", ".DS_Store")
                    and not path.name.endswith((".pyc", ".pyo")), INVALID)
            if path.is_symlink():
                raise Stop(UNSAFE)
            if path.is_dir():
                visit(path)
            else:
                files[str(path.relative_to(folder))] = digest(read(path))
    visit(folder)
    return files


def package():
    directory(ROOT)
    try:
        market = json.loads(read(ROOT / INDEX))
        item, = market["plugins"]
        require(market["name"] == MARKET and item["name"] == NAME and
                item["source"] == {"source": "local", "path": "./plugins/project-desk"}, INVALID)
        plugin = json.loads(read(ROOT / SOURCE / "plugin.json"))
        require(plugin["name"] == NAME and VERSION.fullmatch(plugin["version"]), INVALID)
        files, entry = inventory(ROOT / SOURCE), inventory(ROOT / ENTRY)
        require({"skills/coordinator/scripts/desk.py", "skills/coordinator/scripts/panel.py",
                 "skills/coordinator/SKILL.md", "skills/overview/SKILL.md",
                 "skills/collaborator/SKILL.md", "hooks/hooks.json"} <= files.keys(), INVALID)
        require(set(entry) == {"scripts/entry.py", "SKILL.md"}, INVALID)
        return dict(version=plugin["version"], source=str(ROOT), files=files, entry=entry,
                    market=digest(read(ROOT / INDEX)))
    except (KeyError, TypeError, ValueError, OSError, RecursionError):
        raise Stop(INVALID) from None


def profile():
    home = Path.home().absolute()
    directory(home)
    path = home / ".codex"
    requested = os.environ.get("CODEX_HOME")
    require(not requested or Path(requested) == path,
            "Custom CODEX_HOME. Use the manual setup instructions for that profile.")
    require(path != ROOT and path not in ROOT.parents and ROOT not in path.parents
            and not exists(home / ".project-desk"), UNSAFE)
    if exists(path):
        directory(path)
    return path


def config(home, name=CONFIG):
    path = home / name
    if not exists(path):
        return None
    initial = path.lstat()
    raw = read(path)
    info = path.lstat()
    require(os.path.samestat(initial, info) and initial.st_ctime_ns == info.st_ctime_ns, STALE)
    mode = stat.S_IMODE(info.st_mode)
    require(mode & 0o200, "Personal settings are read-only. No changes made.")
    parse(raw)
    return raw, mode, info.st_dev, info.st_ino, info.st_mtime_ns, info.st_ctime_ns


def raw(snapshot):
    return snapshot[0] if snapshot else b""


def unused(settings):
    for section, item in (("marketplaces", MARKET), ("plugins", PLUGIN)):
        table = settings.get(section, {})
        require(isinstance(table, dict) and item.casefold() not in {k.casefold() for k in table}, CONFLICT)


def native(binary, folder, *args):
    env = dict(HOME=str(folder), CODEX_HOME=str(folder / ".codex"), TMPDIR=str(folder),
               PATH="/usr/bin:/bin:/usr/sbin:/sbin", LANG="en_US.UTF-8", PYTHONDONTWRITEBYTECODE="1")
    try:
        response = subprocess.run([binary, *args], env=env, cwd=folder, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=25, check=True)
        return response.stdout
    except (OSError, subprocess.SubprocessError):
        raise Stop(CHECK) from None


def requirements():
    require(sys.platform == "darwin" and sys.version_info >= (3, 9) and sqlite3.sqlite_version,
            "Use macOS with Python 3.9 or later, SQLite, and a TOML reader.")
    require(os.getuid() != 0, "Run setup as the signed-in macOS user without sudo.")
    binary = Path(shutil.which("codex") or MAC_CLI)
    require(binary.is_absolute() and binary.is_file() and os.access(binary, os.X_OK)
            and ROOT not in binary.resolve().parents, "Install the Codex CLI first and check PATH.")
    binary = str(binary.resolve())
    parse(b"")
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp).resolve()
        for action in (("add",), ("list",), ("marketplace", "add")):
            require(b"--json" in native(binary, folder, "plugin", *action, "--help"), CHECK)
    return binary


def prepare(binary, release):
    """Use the native installer only inside an empty disposable profile."""
    with tempfile.TemporaryDirectory() as temp:
        folder = Path(temp).resolve()
        profile_dir = folder / ".codex"
        profile_dir.mkdir(mode=0o700)
        native(binary, folder, "plugin", "marketplace", "add", str(ROOT), "--json")
        native(binary, folder, "plugin", "add", PLUGIN, "--json")
        cache = profile_dir / CACHE / release["version"]
        require(inventory(cache) == release["files"], CHECK)
        generated = read(profile_dir / CONFIG).decode("utf-8")
        settings = parse(generated.encode())
        # Extract only the exact local marketplace. A generated personal
        # enable flag, trust entry, or other native setting must stay here.
        pattern = r"(?m)^\[marketplaces\.(?:desk-local|\"desk-local\"|'desk-local')\][ \t]*$"
        found = list(re.finditer(pattern, generated))
        require(len(found) == 1, CHECK)
        section = re.split(r"(?m)^\s*\[", generated[found[0].end():], maxsplit=1)[0]
        section = found[0].group(0) + section.rstrip() + "\n"
        market = settings.get("marketplaces", {}).get(MARKET)
        require(isinstance(market, dict) and market.get("source_type") == "local" and market.get("source") == str(ROOT)
                and parse(section.encode()) == {"marketplaces": {MARKET: market}}
                and str(folder) not in section, CHECK)
        block = ('\n# Project Desk local installation\n' + section +
                 '\n[plugins."project-desk@desk-local"]\nenabled = false\n# End Project Desk\n')
        path = profile_dir / CONFIG
        path.write_bytes(block.encode())
        listing = json.loads(native(binary, folder, "plugin", "list", "--marketplace", MARKET, "--json"))
        matches = [r for r in listing["installed"] if r.get("pluginId") == PLUGIN]
        require(len(matches) == 1 and matches[0].get("installed") is True
                and matches[0].get("version") == release["version"]
                and matches[0].get("enabled") is False and read(path) == block.encode(), CHECK)
        return block.encode()


def write_new(path, data, mode=0o600):
    directory(path.parent)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode), "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fchmod(stream.fileno(), mode)
        os.fsync(stream.fileno())


def _publish(source, target, *, exchange):
    """Use the macOS filesystem operation or stop. Never fall back to replacing a file."""
    rename = getattr(ctypes.CDLL(None, use_errno=True), "renamex_np", None)
    require(rename is not None, PUBLICATION)
    rename.argtypes = (ctypes.c_char_p, ctypes.c_char_p, ctypes.c_uint)
    rename.restype = ctypes.c_int
    # sys/stdio.h defines RENAME_SWAP and RENAME_EXCL.
    if rename(os.fsencode(source), os.fsencode(target), 0x02 if exchange else 0x04):
        raise Stop(PUBLICATION)


def change(home, before, after, work):
    """Keep both sides of the publication, including a racing writer's actual file."""
    path = home / CONFIG
    incoming = work / "exchange"
    proposed = None
    if after is not None:
        require(len(after) <= MAX_CONFIG, UNSAFE)
        parse(after)
        write_new(work / "config.proposed", after)
        write_new(incoming, after, before[1] if before else 0o600)
        proposed = config(work, incoming.name)
    require(config(home) == before, PUBLICATION)
    try:
        if after is None:
            displaced = work / "removed"
            _publish(path, displaced, exchange=False)
        else:
            displaced = incoming
            _publish(incoming, path, exchange=before is not None)
        # A rename changes ctime. Compare bytes, permissions, device, inode and mtime.
        # Do not roll back over a later save, even if it is different from both versions.
        if before is not None:
            actual = config(work, displaced.name)
            require(actual is not None and actual[:-1] == before[:-1], PUBLICATION)
        current = config(home)
        if proposed is None:
            require(current is None, PUBLICATION)
        else:
            require(current is not None and current[:-1] == proposed[:-1], PUBLICATION)
        return current
    except (Stop, OSError, RuntimeError):
        raise Stop(PUBLICATION) from None


def places(release):
    yield CACHE / release["version"], SOURCE, release["files"]
    if release["withEntry"]:
        yield SKILL, ENTRY, release["entry"]


def copy_release(home, release):
    for dest, source, files in places(release):
        check_path(home, dest.parent, True)
        target = home / dest
        target.mkdir(mode=0o700)
        for key in files:
            path = Path(key)
            check_path(target, path.parent, True)
            src = ROOT / source / path
            write_new(target / path, read(src), 0o700 if src.stat().st_mode & 0o111 else 0o600)
        require(inventory(target) == files, STALE)


def verify_files(home, release):
    require({p.name for p in check_path(home, CACHE).iterdir()} == {release["version"]}, CONFLICT)
    for dest, _, files in places(release):
        folder = check_path(home, dest)
        require(inventory(folder) == files, CONFLICT)


def targets_free(home, release):
    if exists(home):
        market = check_path(home, CACHE.parent)
        require(not exists(market) or all(p.name == NAME for p in market.iterdir()), CONFLICT)
        root = check_path(home, CACHE)
        require(not exists(root) or not any(root.iterdir()), CONFLICT)
        if release["withEntry"]:
            require(not exists(check_path(home, SKILL)), CONFLICT)


def split_settings(before, receipt):
    body = raw(before)
    block = receipt["block"].encode()
    require(block and body.count(block) == 1, CONFLICT)
    prefix, _, suffix = body.partition(block)
    # Codex may append another table after installation. Preserve the line
    # boundary even for an original file that had no final newline.
    separator = b"\n" if prefix and suffix and not prefix.endswith(b"\n") and not suffix.startswith((b"\n",b"\r")) else b""
    rest = prefix + separator + suffix
    expected = parse(rest)
    unused(expected)
    combined = parse(body)
    additions = parse(block)
    market = additions.get("marketplaces", {}).get(MARKET, {})
    require(set(additions) == {"plugins","marketplaces"} and set(additions["marketplaces"]) == {MARKET}
            and additions["plugins"] == {PLUGIN: {"enabled": False}}
            and market.get("source_type") == "local" and market.get("source") == str(ROOT), CONFLICT)
    for table in additions:
        expected.setdefault(table, {}).update(additions[table])
    require(combined == expected, CONFLICT)
    return rest if rest or receipt["hadConfig"] else None


def status(home, release, with_entry):
    before = config(home)
    state = home / STATE
    record = state / "receipt.json"
    if exists(state):
        directory(state)
        require(not exists(state / "pending.json"), "Interrupted change. Review the recovery directory in INSTALL.md.")
    if not exists(record):
        unused(parse(raw(before)))
        targets_free(home, dict(release, withEntry=with_entry))
        return before, None
    receipt = json.loads(read(record))
    require(receipt.get("package") == release and type(receipt.get("withEntry")) is bool
            and type(receipt.get("hadConfig")) is bool, CONFLICT)
    split_settings(before, receipt)
    verify_files(home, dict(release, withEntry=receipt["withEntry"]))
    return before, receipt


def apply(home, release, before, receipt, block, with_entry):
    """Serialize local changes. Retain the preimage and interrupted steps for recovery."""
    if not exists(home):
        home.mkdir(mode=0o700)
    directory(home)
    fd = os.open(home, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        require(os.path.samestat(os.fstat(fd), home.stat()) and profile() == home, STALE)
        require(package() == release and status(home, release, with_entry) == (before, receipt), STALE)
        state = check_path(home, Path(STATE), True)
        work = state / ("recovery-" + uuid.uuid4().hex)
        work.mkdir(mode=0o700)
        print("Private recovery directory", work, flush=True)
        marker = state / "pending.json"
        record = state / "receipt.json"
        if receipt:
            after = split_settings(before, receipt)
            active = dict(release, withEntry=receipt["withEntry"])
        else:
            active = dict(release, withEntry=with_entry)
            after = raw(before) + block
            new = dict(package=release, withEntry=with_entry, hadConfig=before is not None, block=block.decode())
            require(split_settings((after,), new) == (before[0] if before else None), CONFLICT)
        if before:
            write_new(work / "config.before", before[0])
        operation = dict(action="uninstall" if receipt else "install", recovery=work.name,
                         record=receipt or new)
        write_new(marker, json.dumps(operation, sort_keys=True).encode())
        if receipt:
            verify_files(home, active)
            change(home, before, after, work)
            for dest, _, files in places(active):
                current = check_path(home, dest)
                require(inventory(current) == files, STALE)
                os.rename(current, work / dest.name)
            os.rename(record, work / "receipt.json")
        else:
            copy_release(home, active)
            verify_files(home, active)
            change(home, before, after, work)
            write_new(record, json.dumps(new, sort_keys=True).encode())
        os.rename(marker, work / "finished.json")
    finally:
        os.close(fd)


def main(args=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", nargs="?", default="check",
                        choices=("check", "verify", "install", "uninstall"),
                        help="Run check by default. Install and uninstall show a preview unless you pass --apply.")
    parser.add_argument("--apply", action="store_true", help="Apply the installation or removal.")
    parser.add_argument("--with-entry", action="store_true",
                        help="Include the optional entry skill for all projects in this profile.")
    opts = parser.parse_args(args)
    try:
        require(not opts.apply or opts.action in ("install","uninstall"), "Only install and uninstall accept --apply.")
        require(not opts.with_entry or opts.action in ("install","check"), "Use --with-entry during installation.")
        home, release = profile(), package()
        binary = requirements() if opts.action in ("check", "install") else None
        before, receipt = status(home, release, opts.with_entry)
        with_entry = receipt["withEntry"] if receipt else opts.with_entry
        print("Project Desk", release["version"], "for macOS | Python", sys.version.split()[0], "| SQLite", sqlite3.sqlite_version)
        print("Source", ROOT)
        if binary:
            print("Codex CLI", binary)
        print("Plugin cache", home / CACHE / release["version"])
        print("Personal settings", home / CONFIG, "| managed marketplace and disabled plugin only")
        print("Recovery location", home / STATE, "| private settings copies may contain credentials")
        print("Entry skill", home / SKILL if with_entry else "omitted")
        print("Keep the source folder. Project trust, project settings and boards stay unchanged.")
        print("Stop Project Desk first. Check backups and recovery steps in INSTALL.md before applying.")
        if opts.action == "verify":
            require(receipt, "No managed installation found.")
            print("Managed files and settings verified.")
            return 0
        if receipt and opts.action in ("check", "install") and opts.with_entry and not with_entry:
            raise Stop("The current installation is valid but has no entry skill. Adding it requires "
                       "a separate removal and installation. See Migration in INSTALL.md.")
        if opts.action == "check":
            print("Already installed and verified." if receipt else "Ready for a local installation.")
            return 0
        if opts.action == "uninstall":
            if not receipt:
                print("Already absent. Nothing changed.")
                return 0
            print("Remove the managed settings block and move matched files into private recovery storage.")
        elif receipt:
            print("Already installed and verified. Nothing changed.")
            return 0
        if not opts.apply:
            print("Preview only. Repeat with --apply to confirm.")
            return 0
        block = None if receipt else prepare(binary, release)
        apply(home, release, before, receipt, block, with_entry)
        _, final = status(home, release, with_entry)
        require(bool(final) != bool(receipt), STALE)
        if receipt:
            print("Removed. Keep your project files and recovery copies.")
        else:
            print("Installed with the personal default off. Follow First use in INSTALL.md.")
            entry = (home / SKILL if with_entry else ROOT / ENTRY) / "scripts/entry.py"
            print("Entry script for a trusted project", entry)
        return 0
    except Stop as exc:
        print("Stopped.", exc, file=sys.stderr)
    except (OSError, KeyError, AttributeError, TypeError, ValueError, RecursionError, RuntimeError):
        print("Stopped. Check local files and permissions. See INSTALL.md for recovery.", file=sys.stderr)
    return 1


if __name__ == "__main__":
    sys.exit(main())
