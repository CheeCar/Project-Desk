"""Board-local defaults for new conversations. Never change Codex configuration."""
from desk_catalog import native as _local_text
import json
from pathlib import Path
import re

import composer
import intake
import ledger
import live
import threads

KEY = "model-defaults"
ROLES = ("coordinator", "worker")
INVALID = _local_text('model_defaults.labels')
STALE = _local_text('model_defaults.labels_2')


def _label(value):
    return (composer._label(value) and "://" not in value and not intake.sensitive_text(value)
            and not re.search(r"(?:^|\s)(?:sk-|github_pat_|gh[pousr]_)\S{8,}", value, re.I))


def _provider(value):
    # Only pass identifiers to the UI. Provider names, endpoint URLs, auth
    # methods, environment variables and configuration layers are private.
    return _label(value) and re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]*", value) is not None


def _validate(data):
    if (not isinstance(data, dict) or set(data) != {"revision", *ROLES}
            or type(data["revision"]) is not int or not 0 <= data["revision"] < 2**53):
        raise ValueError(INVALID)
    for role in ROLES:
        choice = data[role]
        if choice is None:
            continue
        if (not isinstance(choice, dict) or set(choice) != {"provider", "model", "effort"}
                or not _label(choice["provider"]) or not _label(choice["model"])
                or choice["effort"] != "" and not _label(choice["effort"])):
            raise ValueError(INVALID)
    return data


def read(db):
    """Read without a native call, migration, or writes on older boards."""
    raw = ledger.meta(db, KEY)
    if raw is None:
        return dict(revision=0, coordinator=None, worker=None)
    try:
        return _validate(json.loads(raw))
    except (ValueError, TypeError, RecursionError):
        raise ValueError(INVALID) from None


def worker_providers(send):
    """Return the verified default and allowed new-thread IDs for this writer."""
    missing = (None, [], "unavailable")
    try:
        try:
            listing = send("modelProvider/list", {}, 241)
        except ValueError:
            # Older servers may expose only explicitly configured providers.
            config = send("config/read", dict(cwd=str(Path.cwd()), includeLayers=False), 242)
            provider = config["config"]["model_provider"]
            return (provider, [provider], "legacy") if _provider(provider) else missing
        default = listing["defaultProviderId"]
        rows = listing["data"]
        if (not _provider(default) or not isinstance(rows, list) or listing.get("nextCursor")
                or not all(isinstance(row, dict) for row in rows)):
            return missing
        ids = [row["id"] for row in rows if _provider(row.get("id"))]
        if default not in ids or len(ids) != len(set(ids)):
            return missing
        if len(ids) == 1:
            return default, [default], "single" if len(rows) == 1 else "limited"
        if listing.get("canChangeDefault") is not True:
            return default, [default], "locked"
        return default, [default, *(key for key in ids if key != default)], "multiple"
    except (ValueError, OSError, EOFError, KeyError, TypeError, AttributeError):
        return missing


def worker_provider(send):
    return worker_providers(send)[0]


def _catalog(send, provider):
    try:
        result = composer._catalog(send, provider)
    except (ValueError, OSError, EOFError):
        return dict(provider=provider, models=[], defaultModel=None)
    models = []
    for item in result["models"]:
        if not _label(item["id"]):
            continue
        efforts = [level for level in item["efforts"] if _label(level)]
        models.append(dict(item, efforts=efforts, name=item["name"] if _label(item["name"]) else item["id"],
                           defaultEffort=item["defaultEffort"] if item["defaultEffort"] in efforts else ""))
    default = result["defaultModel"]
    return dict(provider=provider, models=models,
                defaultModel=default if any(item["id"] == default for item in models) else None)


def _discover(owner):
    with threads.connection(experimental=True) as send:
        try:
            if owner not in threads._list(send, Path.cwd(), only=owner):
                raise ValueError
            info = send("thread/read", dict(threadId=owner, includeTurns=False), 240)["thread"]
            live.check_identity(info, owner)
            if info.get("attachedToThreadId"):
                raise ValueError
        except (ValueError, OSError, EOFError, KeyError, TypeError, AttributeError):
            raise ValueError(_local_text('model_defaults.discover')) from None
        current = {}
        for field, key in (("provider", "modelProvider"), ("model", "model"), ("effort", "reasoningEffort")):
            current[field] = info[key] if _label(info.get(key)) else None
        if not _provider(current["provider"]):
            current["provider"] = None
        worker, choices, access = worker_providers(send)
        providers = dict.fromkeys((current["provider"], *choices))
        catalogs = [_catalog(send, key) for key in providers if key]
        return dict(catalogs=catalogs, current=current, workerProvider=worker,
                    workerProviders=choices, providerAccess=access)


def _check_choice(choice, providers, catalogs):
    provider = choice["provider"]
    if provider not in providers:
        raise ValueError(_local_text('model_defaults.check_choice_2'))
    for catalog in catalogs:
        if catalog["provider"] == provider:
            for item in catalog["models"]:
                if item["id"] == choice["model"] and (not choice["effort"] or choice["effort"] in item["efforts"]):
                    return
    raise ValueError(_local_text('model_defaults.check_choice'))


def _guard(db, server, editor, changes):
    server.lifecycle._admin(db, server, editor)
    ledger.require_active(db)
    existing = read(db)
    if changes is not None:
        import lead_handoff
        import successor
        if existing["revision"] != changes["revision"]:
            raise ValueError(STALE)
        if lead_handoff.pending(db) or (successor._exists(db) and db.execute(
                "SELECT 1 FROM desk_successors WHERE state IN ('pending','unknown')").fetchone()):
            raise ValueError(_local_text('model_defaults.guard'))
    return existing


def process(db, request, server, editor):
    if request == {"op": "model-defaults-read"}:
        changes = None
    elif request.get("op") == "model-defaults-save":
        changes = _validate({k: v for k, v in request.items() if k != "op"})
    else:
        raise ValueError(INVALID)
    # Never hold a database write lock while starting or querying the CLI.
    _guard(db, server, editor, changes)
    native = _discover(server.owner)
    db.execute("BEGIN IMMEDIATE" if changes is not None else "BEGIN")
    saved = _guard(db, server, editor, changes)
    if changes is not None and changes != saved:
        for role, providers in (("coordinator", [native["current"]["provider"]]),
                                ("worker", native["workerProviders"])):
            # A missing catalog must not block clearing a role or retaining a stale choice.
            if changes[role] is not None and changes[role] != saved[role]:
                _check_choice(changes[role], providers, native["catalogs"])
        if changes["worker"] != saved["worker"]:
            import batch
            import timetable
            batch.pause_for_models(db, server.owner)
            timetable.pause_for_models(db, server.owner)
        saved = _validate(dict(changes, revision=saved["revision"] + 1))
        ledger.put(db, KEY, json.dumps(saved))
    return dict(saved, **native)
