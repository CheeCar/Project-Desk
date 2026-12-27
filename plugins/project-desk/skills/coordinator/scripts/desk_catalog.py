"""English source text, stable protocol data and optional display overlays."""
from functools import lru_cache
import json
from pathlib import Path
import re

LOCALES = Path(__file__).resolve().parents[1] / "locales"
TAG = re.compile(r"[a-z]{2,3}(?:-[A-Z][a-z]{3})?(?:-(?:[A-Z]{2}|[0-9]{3}))?")
KEY = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9_.-]{0,159}")
FIELD = re.compile(r"\{([a-zA-Z][a-zA-Z0-9_]*|[0-9]{1,3}|)\}")
UNSAFE = re.compile(r"[<>\x00-\x08\x0b-\x1f\x7f-\x9f\ud800-\udfff\u200b\u200e\u200f"
                    r"\u202a-\u202e\u2066-\u2069\ufeff]|\b(?:javascript|vbscript|data)\s*:|\bon\w+\s*=", re.I)


def _object(items):
    result = {}
    for key, value in items:
        if key in result or key in ("__proto__", "prototype", "constructor"):
            raise ValueError("Invalid or duplicate translation key: " + ascii(key)[:170])
        result[key] = value
    return result


def decode(data):
    obj = json.loads(data.decode("utf-8"), object_pairs_hook=_object)
    if not isinstance(obj, dict) or not obj:
        raise ValueError("Expected a nonempty JSON object")
    return obj


def load(folder, stem):
    path = folder / (stem + ".json")
    if path.resolve() != path or not path.is_file():
        raise ValueError("Missing translation catalog")
    return decode(path.read_bytes())


def fields(text, ui):
    """Only scalar format fields. Compare the multiset, including repetitions."""
    if not isinstance(text, str) or not text.strip() or len(text) > 8192 or UNSAFE.search(text):
        raise ValueError("Expected plain display text")
    if re.search("[{}]", FIELD.sub("", text)):
        raise ValueError("Malformed placeholder")
    names = FIELD.findall(text)
    numeric = any(n.isdigit() for n in names)
    if (ui and (numeric or "" in names)) or (numeric and "" in names) or any(
            n.isdigit() and str(int(n)) != n for n in names):
        raise ValueError("Invalid placeholder numbering")
    auto = iter(range(len(names)))
    return sorted(n or str(next(auto)) for n in names)


def _strings(folder, stem):
    entries = load(folder, stem)
    for key, value in entries.items():
        if not KEY.fullmatch(key) or not isinstance(value, str) or not value.strip():
            raise ValueError("Invalid catalog entry in " + stem)
    return entries


@lru_cache(maxsize=1)
def service():
    return _strings(LOCALES, "service.en")


class DisplayText(str):
    """The wire value is English. Carry provenance only until serialization."""

    def __new__(cls, value, key=None, args=(), named=None):
        result = super().__new__(cls, value)
        result.key, result.params, result.named = key, args, named or {}
        return result

    def format(self, *args, **named):
        value = super().format(*args, **named)
        if self.params or self.named:
            return value
        return DisplayText(value, self.key, args, named)

    def translated(self, messages):
        def show(value):
            return value.translated(messages) if isinstance(value, DisplayText) else value

        if self.key is None:
            return self.separator.join(show(item) for item in self.params) if hasattr(self, "separator") else self
        if self.key not in messages:
            return self
        try:
            return messages[self.key].format(*(show(arg) for arg in self.params),
                                              **{k: show(v) for k, v in self.named.items()})
        except (ValueError, TypeError, KeyError, IndexError):
            return self


def combine(*parts, separator=""):
    """Retain the display origin of each part of a composite diagnostic."""
    result = DisplayText(separator.join(parts), args=parts)
    result.separator = separator
    return result


def native(key):
    """Never localize protocol values, stored history, or model input."""
    return DisplayText(service()[key], key)


def error_text(exc):
    if len(exc.args) == 1 and isinstance(exc.args[0], DisplayText) and exc.args[0] == str(exc):
        return exc.args[0]
    return str(exc)


def english(folder=LOCALES):
    ui = _strings(folder, "en")
    if "locale.name" not in ui:
        raise ValueError("Missing English language name")
    return dict(languages={"en": ui}, native=_strings(folder, "native.en"),
                directions={"en": "ltr"}, services={}, registrations={})


def catalogs(folder=LOCALES):
    """Strict check, including the original development-only UI fixture format."""
    result = english(folder)
    registry = load(folder, "registry")
    if registry.get("en") != {"dir": "ltr"}:
        raise ValueError("English fallback missing")
    reference = result["languages"]["en"]
    for code, profile in registry.items():
        if not TAG.fullmatch(code) or profile not in ({"dir": "ltr"}, {"dir": "rtl"}):
            raise ValueError("Invalid language profile")
        if code == "en":
            continue
        strings = _strings(folder, code)
        if "locale.name" not in strings:
            raise ValueError("Invalid locale data")
        for key, value in strings.items():
            if key not in reference or fields(value, True) != fields(reference[key], True):
                raise ValueError("Translation keys or parameters do not match")
        result["directions"][code] = profile["dir"]
        result["languages"][code] = strings
    return result


@lru_cache(maxsize=2)
def current(root):
    # A running service pins one catalog, like its other static assets.
    try:
        result = catalogs()
    except (OSError, ValueError, RecursionError):
        result = english()
    from language_packs import overlays
    for code, registration, pack in overlays(root, result["languages"]["en"], service()):
        if code not in result["languages"]:
            result["languages"][code] = pack["ui"]
            result["directions"][code] = pack["dir"]
            result["services"][code] = pack["service"]
            result["registrations"][code] = registration
    return result


def bundle(data):
    content = json.dumps({k: v for k, v in data.items() if k != "services"},
                         ensure_ascii=True, separators=(",", ":"))
    return ("const deskBundles=JSON.parse(" + json.dumps(content) + ")\n;\n").encode("ascii")


@lru_cache(maxsize=2)
def _browser(root):
    data = current(root)
    try:
        version = load(LOCALES.parents[2], "plugin").get("version")
        if isinstance(version, str) and re.fullmatch(r"[0-9]{1,6}[.][0-9]{1,6}[.][0-9]{1,6}", version):
            data = dict(data, productVersion=version)
    except (ValueError, OSError, RecursionError):
        pass
    return bundle(data)


def browser_catalog():
    """Deliver the registered UI overlays with no browser network lookups."""
    return _browser(Path.cwd())


def presentation(headers, data):
    """Attach separate display fields. Protocol consumers still see raw values."""
    locale = headers.get("X-Desk-Locale")
    if not locale or not isinstance(data, dict):
        return data
    loaded = current(Path.cwd())
    # A tab predating a replacement must not adopt new wording for the same tag.
    registration = headers.get("X-Desk-Registration")
    if registration is not None and registration != loaded["registrations"].get(locale):
        return data
    messages = loaded["services"].get(locale)
    if not messages:
        return data

    def display(value):
        if isinstance(value, DisplayText):
            text = value.translated(messages)
            return text if text != value else None
        if isinstance(value, dict):
            entries = value.items()
        elif isinstance(value, (list, tuple)):
            entries = enumerate(value)
        else:
            return None
        # Keep sparse indexes so untranslated neighbors retain their position.
        result = {}
        for name, item in entries:
            if name in ("events", "history", "messages", "instructions", "attachments", "_display"):
                continue
            if isinstance(item, (dict, list, tuple, DisplayText)):
                translated = display(item)
                if translated is not None:
                    result[str(name)] = translated
        return result or None

    fields = display(data)
    if not fields:
        return data
    # Preserve the pre-encoded history on a snapshot.
    from copy import copy
    result = copy(data)
    result["_display"] = dict(locale=locale, fields=fields)
    return result
