"""Validate optional live turn input. Never resolve a client path, URI or file ID."""
from desk_catalog import native as _local_text
import base64
import binascii
import json
from pathlib import Path
from typing import NamedTuple, Optional

import library_image
import local_inputs


MAX_BYTES = 3 * 1024 * 1024
MAX_TEXT = 64 * 1024
IMAGE_TYPES = ("image/png", "image/jpeg", "image/webp")
HEADER = _local_text('composer.labels')


def _label(value, limit=255):
    return (isinstance(value, str) and 0 < len(value) <= limit and value.isprintable()
            and value == value.strip())


def _catalog(send, provider):
    """Use the turn model slug, which need not match the picker's opaque id."""
    # Missing modelProvider means the server default, not the current thread.
    if not _label(provider):
        raise ValueError(_local_text('composer.catalog_2'))
    params = dict(limit=100, includeHidden=False, modelProvider=provider)
    available, cursors, default = {}, set(), None
    for number in range(300, 320):
        page = send("model/list", params.copy(), number)
        if (not isinstance(page, dict) or not isinstance(page.get("data"), list)
                or page.get("modelProvider", provider) != provider):
            raise ValueError(_local_text('composer.catalog_3'))
        for row in page["data"]:
            if (not isinstance(row, dict) or row.get("hidden", False) is not False
                    or row.get("modelProvider", provider) != provider):
                continue
            slug = row.get("model")
            # The protocol defaults inputModalities to text and image.
            modes = row.get("inputModalities", ["text", "image"])
            choices = row.get("supportedReasoningEfforts", [])
            if (not _label(slug) or not isinstance(modes, list) or "text" not in modes
                    or not isinstance(choices, list)):
                continue
            # Keep the provider's order and exact IDs, including future levels.
            # Catalog entries describe capabilities, not account entitlements.
            efforts = []
            for choice in choices:
                value = choice.get("reasoningEffort") if isinstance(choice, dict) else None
                if _label(value) and value not in efforts:
                    efforts.append(value)
            name = row.get("displayName")
            effort = row.get("defaultReasoningEffort")
            item = dict(id=slug, name=name if _label(name) else slug, efforts=efforts,
                        defaultEffort=effort if effort in efforts else "", image="image" in modes)
            if slug in available and available[slug] != item:
                raise ValueError(_local_text('composer.catalog_4'))
            available[slug] = item
            if row.get("isDefault") is True:
                default = slug
        cursor = page.get("nextCursor")
        if not cursor:
            return dict(models=list(available.values()), defaultModel=default)
        if not isinstance(cursor, str) or cursor in cursors:
            break
        cursors.add(cursor)
        params["cursor"] = cursor
    raise ValueError(_local_text('composer.catalog'))


def model_settings(info):
    """Safe to compare on each thread read, without reloading the catalog."""
    def configured(key):
        value = info.get(key)
        return value if _label(value) else None

    return dict(provider=configured("modelProvider"), currentModel=configured("model"),
                currentEffort=configured("reasoningEffort"))


def models(send, info):
    """Only expose current settings from thread/read and that provider's picker."""
    result = dict(models=[], defaultModel=None, **model_settings(info))
    provider = result["provider"]
    if provider:
        try:
            result.update(_catalog(send, provider))
        except (ValueError, OSError, EOFError):
            # A provider may have no catalog. Never substitute another one.
            pass
    return result


class Options(NamedTuple):
    model: Optional[str]
    effort: Optional[str]
    appendix: str
    images: list
    provider: Optional[str]
    batch: Optional[local_inputs.Batch] = None

    def for_thread(self, provider):
        # Older servers may omit provider identity entirely. Only a text-only
        # request without an explicit provider can use that legacy path.
        if provider is None and not (self.provider or self.model or self.effort or self.images):
            return self
        if not _label(provider) or self.provider not in (None, provider):
            raise ValueError(_local_text('composer.for_thread'))
        # Bind even attachment-only requests before opening the writer.
        return self._replace(provider=provider)

    def verify(self, send, current, provider):
        if self.provider is not None and self.provider != provider:
            raise ValueError(_local_text('composer.verify'))
        # Plain text attachments work even if the provider has no model picker.
        if not (self.model or self.effort or self.images):
            return
        catalog = _catalog(send, provider)
        model = next((m for m in catalog["models"] if m["id"] == (self.model or current)), None)
        if not model:
            raise ValueError(_local_text('composer.verify_2'))
        if self.effort and self.effort not in model["efforts"]:
            raise ValueError(_local_text('composer.verify_3'))
        if self.images and not model["image"]:
            raise ValueError(_local_text('composer.verify_4'))


def _decode(data, remaining):
    if not isinstance(data, str) or not data or len(data) > 4 * ((remaining + 2) // 3):
        raise ValueError(_local_text('composer.decode'))
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError):
        raise ValueError(_local_text('composer.decode_3')) from None
    if len(raw) > remaining:
        raise ValueError(_local_text('composer.decode_2'))
    if base64.b64encode(raw).decode("ascii") != data:
        raise ValueError(_local_text('composer.decode_3'))
    return raw


def _local(data, batch):
    """Only server-staged copies. Documents stay out of the context until read."""
    images, labels = [], []
    for item in batch.files:
        name = json.dumps(item.name, ensure_ascii=False)
        if item.type in IMAGE_TYPES:
            images.append(dict(type="localImage", path=str(item.path)))
            labels.append(_local_text('composer.local_2').format(len(images), name))
        else:
            path = item.path.relative_to(Path.cwd()).as_posix()
            labels.append(_local_text('composer.local_3').format(name, item.size, json.dumps(path)))
    appendix = (HEADER + _local_text('composer.local') + "\n".join(labels))
    return Options(data.get("model"), data.get("effort"), appendix, images, data.get("provider"), batch)


def parse(data):
    if data is None:
        return None
    if not isinstance(data, dict) or data.keys() - {"model", "effort", "provider", "attachments"}:
        raise ValueError(_local_text('composer.parse'))
    if any(k in data and not _label(data[k]) for k in ("model", "effort", "provider")):
        raise ValueError(_local_text('composer.parse_2'))
    if ("model" in data or "effort" in data) and "provider" not in data:
        raise ValueError(_local_text('composer.parse_3'))
    files = data.get("attachments", [])
    if isinstance(files, local_inputs.Batch):
        return _local(data, files)
    if not isinstance(files, list) or len(files) > 4:
        raise ValueError(_local_text('composer.parse_4'))
    if not files and "model" not in data and "effort" not in data:
        return None
    images, labels, quotes = [], [], []
    remaining, text_left = MAX_BYTES, MAX_TEXT
    for file in files:
        if not isinstance(file, dict) or file.keys() != {"name", "type", "data"}:
            raise ValueError(_local_text('composer.parse_5'))
        name, kind, encoded = file["name"], file["type"], file["data"]
        if not _label(name) or name in (".", "..") or any(c in name for c in "/\\:"):
            raise ValueError(_local_text('composer.parse_6'))
        if kind not in ("text", *IMAGE_TYPES):
            raise ValueError(_local_text('composer.parse_7'))
        raw = _decode(encoded, remaining)
        remaining -= len(raw)
        if kind == "text":
            text_left -= len(raw)
            if text_left < 0:
                raise ValueError(_local_text('composer.parse_11'))
            try:
                content = raw.decode("utf-8")
            except UnicodeDecodeError:
                raise ValueError(_local_text('composer.parse_13')) from None
            if any((ord(c) < 32 and c not in "\r\n\t") or ord(c) == 127 for c in content):
                raise ValueError(_local_text('composer.parse_12'))
            quotes.append(content)
            label = _local_text('composer.parse_8') + str(len(quotes))
        else:
            library_image.validate(raw, kind)
            images.append(dict(type="image", url="data:" + kind + ";base64," + encoded))
            label = _local_text('composer.parse_9') + str(len(images))
        labels.append(label + " · " + json.dumps(name, ensure_ascii=False))
    appendix = ""
    if labels:
        # Keep all names before long bodies. JSON quoting prevents file contents
        # from adding unquoted lines or forging a project-context separator.
        appendix = HEADER + _local_text('composer.parse_10') + "\n".join(labels)
        for index, content in enumerate(quotes, 1):
            appendix += _local_text('composer.parse_14').format(index) + json.dumps(content, ensure_ascii=False)
    return Options(data.get("model"), data.get("effort"), appendix, images, data.get("provider"))


def display(parts):
    """Display user messages without copying embedded image bytes, URLs or paths."""
    text = "\n".join(p["text"] for p in parts if p.get("type") == "text" and isinstance(p.get("text"), str))
    images = sum(p.get("type") in ("image", "localImage") for p in parts)
    if images and not text:
        text = _local_text('composer.display').format(images)
    return text
