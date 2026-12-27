"""Read-only fixed-total caps. Never infer a model window from usable tokens."""
from functools import lru_cache
import json
from pathlib import Path
import re
import shutil
import subprocess

import live
import model_defaults
import threads

UNKNOWN = dict(resolvedWindow=None,fixedCap=None)
_ERRORS=(ValueError,KeyError,OSError,RuntimeError,TypeError,AttributeError,EOFError,subprocess.SubprocessError)


def facts(config):
    # The config reports the request, not a model's resolved window.
    return (config.get("model_context_window"),config.get("model"),config.get("model_provider"),
            bool(config.get("model_catalog_json")))


def _name(value):
    return isinstance(value,str) and re.fullmatch(r"[\w.:+/-]{1,100}",value,re.ASCII)


def _positive(value):
    return type(value) is int and 0<value<2**53


@lru_cache(maxsize=4)
def _bundled(binary, identity):
    # Same binary as the native client. --bundled disables catalog refresh.
    raw=subprocess.run([binary,"debug","models","--bundled"],check=True,stdout=subprocess.PIPE,
                       stderr=subprocess.DEVNULL,stdin=subprocess.DEVNULL,timeout=4,env=threads.client_env()).stdout
    if len(raw)>16*1024*1024:
        raise ValueError
    entries=json.loads(raw)["models"]
    if not isinstance(entries,list):
        raise ValueError
    catalog={}
    for item in entries:
        slug=item.get("slug")
        if _name(slug):
            catalog[slug]=None if slug in catalog else (
                item.get("context_window"),item.get("max_context_window"),item.get("effective_context_window_percent"))
    return catalog


def _catalog():
    binary=Path(shutil.which("codex") or threads.MAC_CLI).resolve(strict=True)
    f=binary.stat()
    return _bundled(str(binary),(f.st_dev,f.st_ino,f.st_size,f.st_mtime_ns))


def resolve(entry, requested, usable=None):
    if not entry:
        return UNKNOWN
    default,maximum,percent=entry
    if (not _positive(default) or not _positive(maximum) or default>maximum
            or requested is not None and not _positive(requested)):
        return UNKNOWN
    resolved=default if requested is None else min(requested,maximum)
    # The native usage window is secondary evidence only. Rounding cannot
    # safely be inverted (e.g. two raw windows can give the same reading).
    if usable is not None and (not _positive(usable) or not _positive(percent) or percent>100
                               or resolved*percent//100!=usable):
        return UNKNOWN
    if resolved<2:
        return UNKNOWN
    return dict(resolvedWindow=resolved,fixedCap=resolved*9//10)


def lookup(db,owner,project,config,thread=None):
    """Confirm the exact slug in the current provider before using bundled metadata."""
    try:
        requested,configured,provider,custom=config
        if custom or configured is not None and not _name(configured):
            return UNKNOWN
        if configured is None and provider is None and requested is None and not thread:
            return UNKNOWN
        defaults=model_defaults.read(db)
        with threads.connection(experimental=True) as send:
            verified=threads._list(send,Path.cwd(),only=owner,owner=owner)
            if owner not in verified or verified.account_project!=project:
                return UNKNOWN
            providers=send("modelProvider/list",{},247)
            native=providers["defaultProviderId"]
            if (not _name(native) or provider is not None and provider!=native
                    or sum(r.get("id")==native for r in providers["data"])!=1):
                return UNKNOWN
            if thread and thread.get("provider")!=native:
                return UNKNOWN
            page=send("model/list",dict(modelProvider=native,includeHidden=True,limit=100),248)
            if (page.get("modelProvider",native)!=native or page.get("nextCursor")
                    or not isinstance(page["data"],list)):
                return UNKNOWN
            available={}
            for m in page["data"]:
                slug=m.get("model")
                if not _name(slug) or m.get("modelProvider",native)!=native or slug in available:
                    return UNKNOWN
                available[slug]=m
            if configured is None:
                choices=[k for k,v in available.items() if v.get("isDefault") is True]
                configured=choices[0] if len(choices)==1 else None
            lead=None
            if not thread:
                try:
                    info=send("thread/read",dict(threadId=owner,includeTurns=False),249)["thread"]
                    live.check_identity(info,owner,project)
                    if info.get("modelProvider")==native:
                        lead=defaults["coordinator"] or dict(provider=native,model=info.get("model"))
                except _ERRORS:
                    pass
        catalog=_catalog()

        def check(choice):
            if not choice or choice.get("provider")!=native:
                return UNKNOWN
            model=choice.get("model")
            entry=catalog.get(model)
            if not entry or model not in available:
                return UNKNOWN
            row=available[model]
            for names,value in zip((("context_window","contextWindow"),("max_context_window","maxContextWindow"),
                                    ("effective_context_window_percent","effectiveContextWindowPercent")),entry):
                if any(k in row and row[k]!=value for k in names):
                    return UNKNOWN
            value=resolve(entry,requested,choice.get("window"))
            return dict(value,model=model,provider=native) if value["fixedCap"] else UNKNOWN

        if thread is not None:
            return check(thread)
        standard=dict(provider=native,model=configured)
        worker=check(defaults["worker"] or standard)
        return dict(worker,roleCaps=dict(worker=worker,coordinator=check(lead),native=check(standard)))
    except _ERRORS:
        return UNKNOWN
