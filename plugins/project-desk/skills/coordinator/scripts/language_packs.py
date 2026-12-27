"""Offline, data-only language pack management. Run from the project root."""
import argparse
from contextlib import contextmanager
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
import sys
import unicodedata

import desk_catalog as catalog

VERSION = re.compile(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}")
HASH = re.compile("[0-9a-f]{64}")
SECTIONS = ("ui", "service")
MAX_PACK = 4 * 1024 * 1024
MAX_FILE = 24 * 1024 * 1024
REGISTRY = "registry.json"
INVALID = (ValueError, OSError, RecursionError, OverflowError)


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def encoded(data):
    return json.dumps(data, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def fingerprints(source):
    return {part: {k: digest(v) for k, v in values.items()} for part, values in source.items()}


def identity(source):
    return {k: digest(encoded(v)) for k, v in source.items()}


def references(ui, service, native):
    """Find missing literal references independently of a digest refresh."""
    core = catalog.LOCALES.parent
    checks = (("assets", "*.js", r"""deskMessage\(['"]([\w.-]+)['"]\s*[,)]""", ui),
              ("assets", "*.js", r"""sourceText\(['"]([\w.-]+)['"]\)""", ui.keys() | native.keys()),
              ("assets", "index.html", r'data-(?:label|title|aria|placeholder)="([^"]+)"', ui),
              ("scripts", "*.py", r"""_local_text\(['"]([\w.-]+)['"]\)""", service))
    for folder, pattern, expression, words in checks:
        match = re.compile(expression)
        for path in sorted((core / folder).glob(pattern)):
            text = path.read_text(encoding="utf-8")
            for ref in match.finditer(text):
                if ref[1] not in words:
                    line = text.count("\n", 0, ref.start()) + 1
                    raise ValueError(f"{path.name}:{line}: missing English key {ref[1]}")


def release(*, digests=False):
    folder = catalog.LOCALES
    version = catalog.load(folder.parents[2], "plugin").get("version")
    if not valid_version(version):
        raise ValueError("Invalid product version")
    data = catalog.catalogs(folder)
    if set(data["languages"]) != {"en"} or {p.name for p in folder.iterdir()} != {
            "registry.json", "en.json", "native.en.json", "service.en.json"}:
        raise ValueError("Expected only the English release catalogs")
    source = dict(ui=data["languages"]["en"], service=catalog._strings(folder, "service.en"))
    for section, entries in source.items():
        for key, value in entries.items():
            try:
                catalog.fields(value, section == "ui")
            except ValueError as exc:
                raise ValueError(f"{section}.{key}: {exc}") from exc
    observed = identity(dict(**source, native=data["native"]))
    references(source["ui"], source["service"], data["native"])
    if digests:
        return observed
    expected = catalog.load(Path(__file__).resolve().parent, "catalog_digests")
    if observed != expected:
        raise ValueError("English integrity mismatch: " +
                         ", ".join(k for k in observed if observed[k] != expected.get(k)))
    return version, source


def valid_version(value):
    return isinstance(value, str) and VERSION.fullmatch(value)


def validate_tag(tag):
    if not isinstance(tag, str) or not catalog.TAG.fullmatch(tag) or tag == "en":
        raise ValueError("Use a canonical language tag other than en, optionally with script and region")


def template(tag, name, direction, source, version):
    validate_tag(tag)
    if catalog.fields(name, True) or len(name) > 80:
        raise ValueError("Invalid display name")
    return dict(format=1, locale=tag, dir=direction, version="1.0.0", baseVersion=version,
                ui={"locale.name": name}, service={}, baseline=fingerprints(source))


def metadata(pack):
    if not isinstance(pack, dict) or type(pack.get("format")) is not int or pack["format"] != 1:
        raise ValueError("Unsupported pack format")
    required = {"format", "locale", "dir", "version", "baseVersion", *SECTIONS}
    if not required <= pack.keys() <= required | {"baseline"}:
        raise ValueError("Unexpected or missing pack fields")
    validate_tag(pack["locale"])
    if pack["dir"] not in ("ltr", "rtl") or not all(valid_version(pack[k]) for k in ("version", "baseVersion")):
        raise ValueError("Invalid language direction or version")
    for section in SECTIONS:
        rows = pack[section]
        if not isinstance(rows, dict) or not all(catalog.KEY.fullmatch(key) for key in rows):
            raise ValueError("Invalid keys in " + section)
    name = pack["ui"].get("locale.name")
    if not isinstance(name, str) or len(name) > 80:
        raise ValueError("Missing or invalid ui.locale.name")
    if "baseline" in pack:
        baseline = pack["baseline"]
        if not isinstance(baseline, dict) or set(baseline) != set(SECTIONS):
            raise ValueError("Expected both baseline sections")
        for section in SECTIONS:
            rows = baseline[section]
            if not isinstance(rows, dict) or not rows or not all(
                    catalog.KEY.fullmatch(k) and isinstance(v, str) and HASH.fullmatch(v)
                    for k, v in rows.items()):
                raise ValueError("Invalid baseline for " + section)


def width(value):
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in value)


def plural_reference(key, source):
    base, dot, category = key.rpartition(".")
    if dot and category in ("zero", "two", "few", "many") and base + ".one" in source:
        return base + ".other"
    return key


def inspect(pack, source, version):
    """A missing baseline is not proof of review. Skip stale text at runtime."""
    metadata(pack)
    baseline = pack.get("baseline")
    report = dict(locale=pack["locale"], version=pack["version"], baseVersion=pack["baseVersion"],
                  productVersion=version, baseline="provided" if baseline else "unknown",
                  versionMatch=pack["baseVersion"] == version, valid=True, complete=True)
    usable = dict(dir=pack["dir"])
    for section in SECTIONS:
        rows, reference = pack[section], source[section]
        old = baseline[section] if baseline else {}
        changed = {k for k in old.keys() & reference.keys() if digest(reference[k]) != old[k]}
        added = reference.keys() - old.keys() if baseline else set()
        obsolete = old.keys() - reference.keys()
        accepted, risks, mismatches, errors = {}, [], [], {}
        for key, value in rows.items():
            ref = plural_reference(key, reference) if section == "ui" else key
            try:
                names = catalog.fields(value, section == "ui")
            except ValueError as exc:
                errors[key] = str(exc)
                continue
            if ref not in reference:
                obsolete.add(key)
                continue
            original = reference[ref]
            if names != catalog.fields(original, section == "ui"):
                mismatches.append(key)
                continue
            if section == "ui" and width(value) > max(24, width(original) * 1.6):
                risks.append(key)
            if ref not in changed:
                accepted[key] = value
        if section == "ui" and "locale.name" in changed:
            errors["locale.name"] = "Review the display name against the current English baseline"
        missing = reference.keys() - rows.keys()
        covered = len(reference.keys() & accepted.keys())
        report[section] = dict(total=len(reference), covered=covered, missing=sorted(missing),
                               added=sorted(added) if baseline else None, changed=sorted(changed) if baseline else None,
                               obsolete=sorted(obsolete), placeholders=sorted(mismatches), invalid=errors,
                               staticRisk=sorted(risks), coverage=round(100 * covered / len(reference), 2))
        usable[section] = accepted
        if mismatches or errors:
            report["valid"] = False
        if missing or changed or obsolete or added or not baseline:
            report["complete"] = False
    report["complete"] = report["complete"] and report["valid"] and report["versionMatch"]
    return report, usable


def read_file(path, limit=MAX_PACK, directory=None):
    if directory is None:
        filename = Path(path)
        if ".." in filename.parts or filename.absolute().parent != filename.parent.resolve():
            raise ValueError("Use a direct path without parent traversal or linked directories")
    fd = os.open(path, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW, dir_fd=directory)
    with os.fdopen(fd, "rb", buffering=0) as stream:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_size > limit:
            raise ValueError("Expected a regular JSON file within the size limit")
        data = stream.read(limit + 1)
        if len(data) > limit or len(data) != info.st_size:
            raise ValueError("File changed while reading")
        return catalog.decode(data)


@contextmanager
def folder(root, create=False):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_DIRECTORY
    fd = os.open(root, flags)
    try:
        for name in (".project-desk", "languages"):
            if create:
                try:
                    os.mkdir(name, mode=0o700, dir_fd=fd)
                except FileExistsError:
                    pass
            child = os.open(name, flags, dir_fd=fd)
            os.close(fd)
            fd = child
        yield fd
    finally:
        os.close(fd)


def read_registry(fd):
    try:
        data = read_file(REGISTRY, MAX_FILE, fd)
    except FileNotFoundError:
        return {}
    if (set(data) != {"format", "languages"} or type(data["format"]) is not int or data["format"] != 1
            or not isinstance(data["languages"], dict)):
        raise ValueError("Invalid local language registry")
    return data["languages"]


def entries(root):
    try:
        with folder(root) as fd:
            return read_registry(fd)
    except FileNotFoundError:
        return {}


def registration(code, entry):
    validate_tag(code)
    if (not isinstance(entry, dict) or set(entry) != {"pack", "id"} or not isinstance(entry["id"], str)
            or not re.fullmatch("[a-f0-9]{32}", entry["id"]) or not isinstance(entry["pack"], dict)
            or entry["pack"].get("locale") != code):
        raise ValueError("Invalid language registration")
    return entry["pack"]


def overlays(root, ui, service):
    try:
        registered = entries(root)
    except INVALID:
        return
    for code, entry in registered.items():
        try:
            pack = registration(code, entry)
            report, usable = inspect(pack, dict(ui=ui, service=service), None)
            if report["valid"] and "locale.name" in usable["ui"]:
                yield code, entry["id"], usable
        except INVALID:
            continue


def update(root, code, pack, replace=False):
    validate_tag(code)
    with folder(root, create=pack is not None) as fd:
        fcntl.flock(fd, fcntl.LOCK_EX)
        records = read_registry(fd)
        if pack is None:
            if code not in records:
                raise ValueError("Language is not registered")
            del records[code]
        else:
            if code in records and not replace:
                raise ValueError("Already registered. Use --replace after checking the new pack")
            records[code] = dict(pack=pack, id=secrets.token_hex(16))
        data = encoded(dict(format=1, languages=records)).encode()
        if len(data) > MAX_FILE:
            raise ValueError("Local language registry is too large")
        temporary = ".languages-" + secrets.token_hex(16)
        file = os.open(temporary, os.O_CREAT | os.O_WRONLY | os.O_EXCL, 0o600, dir_fd=fd)
        try:
            with os.fdopen(file, "wb") as stream:
                stream.write(data)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary, REGISTRY, src_dir_fd=fd, dst_dir_fd=fd)
            os.fsync(fd)
        except BaseException:
            try:
                os.unlink(temporary, dir_fd=fd)
            except FileNotFoundError:
                pass
            raise


def show(report, machine):
    if machine:
        print(encoded(report))
        return
    print(report["locale"], report["version"], "baseline", report["baseline"],
          "for", report["baseVersion"], "current", report["productVersion"])
    for section in SECTIONS:
        row = report[section]
        print(f'{section}: {row["covered"]}/{row["total"]} ({row["coverage"]}%)')
        for category in ("missing", "added", "changed", "obsolete", "placeholders", "invalid", "staticRisk"):
            values = row[category]
            if values is None:
                print(category, "unknown without a baseline")
            elif values:
                print(category, len(values), ", ".join(values))
    print("Static risk is an estimate. Use layout for measured controls.")
    print("Invalid pack" if not report["valid"] else "Complete" if report["complete"] else "Needs review")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    make = commands.add_parser("template")
    make.add_argument("tag")
    make.add_argument("--name", required=True)
    make.add_argument("--dir", choices=("ltr", "rtl"), default="ltr")
    check = commands.add_parser("check")
    check.add_argument("pack", nargs="?")
    check.add_argument("--strict", action="store_true")
    check.add_argument("--json", action="store_true")
    commands.add_parser("digests", help="Print current English fingerprints for review without writing files")
    commands.add_parser("list")
    register = commands.add_parser("register")
    register.add_argument("pack")
    register.add_argument("--replace", action="store_true")
    commands.add_parser("remove").add_argument("tag")
    layout = commands.add_parser("layout")
    layout.add_argument("pack", nargs="?")
    layout.add_argument("--browser")
    args = parser.parse_args(argv)
    try:
        if args.action == "digests":
            print(json.dumps(release(digests=True), indent=2))
            return 0
        version, source = release()
        root = Path.cwd()
        if args.action == "template":
            print(json.dumps(template(args.tag, args.name, args.dir, source, version),
                             ensure_ascii=False, indent=2))
        elif args.action == "list":
            print("en", version, "built-in, default")
            invalid = False
            for code, entry in entries(root).items():
                try:
                    pack = registration(code, entry)
                    report, usable = inspect(pack, source, version)
                    if not report["valid"] or "locale.name" not in usable["ui"]:
                        raise ValueError("Not usable")
                    print(code, pack["version"], "complete" if report["complete"] else "needs review")
                except INVALID:
                    print(ascii(code)[:32], "invalid, ignored")
                    invalid = True
            return 2 if invalid else 0
        elif args.action == "remove":
            update(root, args.tag, None)
            print("Removed", args.tag)
        elif args.action == "check" and not args.pack:
            print(encoded(dict(locale="en", version=version, valid=True, complete=True,
                               totals={k: len(v) for k, v in source.items()})))
        else:
            usable = None
            if args.pack:
                pack = read_file(args.pack)
                report, usable = inspect(pack, source, version)
                if args.action == "check" or not report["valid"]:
                    show(report, getattr(args, "json", False))
                    return 2 if not report["valid"] else int(args.strict and not report["complete"])
                if "locale.name" not in usable["ui"]:
                    raise ValueError("Review the language name against the current baseline")
            if args.action == "layout":
                from language_layout import measure
                result = measure(args.browser, pack["locale"] if usable else "en", usable)
                print(encoded(result))
                return int(bool(result["overflow"]))
            update(root, pack["locale"], pack, args.replace)
            print("Registered", pack["locale"], "complete" if report["complete"] else "with English fallback")
        return 0
    except INVALID as exc:
        if getattr(args, "json", False):
            print(encoded({"valid": False, "error": str(exc)}))
        else:
            print("Language check failed: " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
