"""Check preview dimensions from container headers, without decoding image data."""
from desk_catalog import native as _local_text
import struct


def _jpeg(raw):
    pos = 2
    while pos < len(raw) and raw[pos] == 0xff:
        while pos < len(raw) and raw[pos] == 0xff:
            pos += 1
        if pos + 3 > len(raw):
            return
        marker = raw[pos]
        pos += 1
        if marker == 0 or 0xd0 <= marker <= 0xda:  # No frame before scan/end.
            return
        if marker == 1:  # Standalone TEM marker.
            continue
        length = struct.unpack_from(">H", raw, pos)[0]
        if length < 2 or pos + length > len(raw):
            return
        # Skip whole APP/EXIF segments, including any embedded thumbnail headers.
        if 0xc0 <= marker <= 0xcf and marker not in (0xc4, 0xc8, 0xcc):
            if length < 11 or length != 8 + 3 * raw[pos + 7]:
                return
            height, width = struct.unpack_from(">HH", raw, pos + 3)
            return width, height
        pos += length


def _webp(raw):
    if len(raw) < 20 or raw[:4] != b"RIFF" or raw[8:12] != b"WEBP":
        return
    total, kind, length = struct.unpack_from("<I4x4sI", raw, 4)
    if total + 8 != len(raw) or length > len(raw) - 20:
        return
    if kind == b"VP8X" and length == 10:
        return int.from_bytes(raw[24:27], "little") + 1, int.from_bytes(raw[27:30], "little") + 1
    if kind == b"VP8L" and length >= 5 and raw[20] == 0x2f:
        bits = struct.unpack_from("<I", raw, 21)[0]
        if bits >> 29 == 0:
            return (bits & 0x3fff) + 1, ((bits >> 14) & 0x3fff) + 1
    if kind == b"VP8 " and length >= 10 and not raw[20] & 1 and raw[23:26] == b"\x9d\x01\x2a":
        width, height = struct.unpack_from("<HH", raw, 26)
        return width & 0x3fff, height & 0x3fff


def validate(raw: bytes, mime: str) -> None:
    dimensions = None
    if isinstance(raw, bytes):
        if mime == "image/png" and len(raw) >= 33 and raw.startswith(b"\x89PNG\r\n\x1a\n\0\0\0\rIHDR"):
            dimensions = struct.unpack_from(">II", raw, 16)
        elif mime == "image/gif" and len(raw) >= 13 and raw.startswith((b"GIF87a", b"GIF89a")):
            dimensions = struct.unpack_from("<HH", raw, 6)
        elif mime == "image/jpeg" and raw.startswith(b"\xff\xd8"):
            dimensions = _jpeg(raw)
        elif mime == "image/webp":
            dimensions = _webp(raw)
    if not dimensions or min(dimensions) < 1:
        raise ValueError(_local_text('library_image.validate'))
    width, height = dimensions
    if max(width, height) > 16384 or width * height > 24_000_000:
        raise ValueError(_local_text('library_image.validate_2'))
