"""The application id an APK installs as, read from the APK itself.

An uploaded build says which app it is in its compiled AndroidManifest.xml
(Android's binary XML: a string pool, then one chunk per element). Only the
`package` attribute of the `<manifest>` element is read — enough for a deploy
to know whether the build is the TV app's current id or an older one, without
the Android build tools in the server image.
"""

from __future__ import annotations

import struct
import zipfile

_XML = 0x0003
_STRING_POOL = 0x0001
_START_ELEMENT = 0x0102
_UTF8 = 1 << 8
_NO_INDEX = 0xFFFFFFFF
_TYPE_STRING = 0x03


def _strings(data: bytes, at: int) -> list[str]:
    _, header, _, count, _, flags, start, _ = struct.unpack_from("<HHIIIIII", data, at)
    utf8 = bool(flags & _UTF8)
    out = []
    for i in range(count):
        (offset,) = struct.unpack_from("<I", data, at + header + 4 * i)
        pos = at + start + offset
        if utf8:
            # Two lengths (characters, then bytes), each one byte, or two with the high bit set.
            for _ in range(2):
                length = data[pos]
                pos += 1
                if length & 0x80:
                    length = ((length & 0x7F) << 8) | data[pos]
                    pos += 1
            out.append(data[pos : pos + length].decode("utf-8", "replace"))
        else:
            (length,) = struct.unpack_from("<H", data, pos)
            pos += 2
            if length & 0x8000:
                (low,) = struct.unpack_from("<H", data, pos)
                length = ((length & 0x7FFF) << 16) | low
                pos += 2
            out.append(data[pos : pos + 2 * length].decode("utf-16-le", "replace"))
    return out


def manifest_package(data: bytes) -> str | None:
    """`package` of the `<manifest>` element in a binary AndroidManifest.xml."""
    if len(data) < 8 or struct.unpack_from("<H", data, 0)[0] != _XML:
        return None
    strings: list[str] = []
    at = struct.unpack_from("<H", data, 2)[0]
    while at + 8 <= len(data):
        kind, header, size = struct.unpack_from("<HHI", data, at)
        if size < 8:
            return None
        if kind == _STRING_POOL:
            strings = _strings(data, at)
        elif kind == _START_ELEMENT:
            _, name, attr_start, attr_size, attr_count = struct.unpack_from(
                "<IIHHH", data, at + header
            )
            if strings[name] != "manifest":
                return None  # the first element of every manifest is <manifest>
            first = at + header + attr_start
            for i in range(attr_count):
                ns, attr, raw, _, _, kind_, value = struct.unpack_from(
                    "<IIIHBBI", data, first + i * attr_size
                )
                if ns == _NO_INDEX and strings[attr] == "package":
                    if raw != _NO_INDEX:
                        return strings[raw]
                    return strings[value] if kind_ == _TYPE_STRING else None
            return None
        at += size
    return None


def package(apk: str) -> str | None:
    """The id `apk` installs as, or None when it can't be read (not an APK, damaged)."""
    try:
        with zipfile.ZipFile(apk) as zf:
            return manifest_package(zf.read("AndroidManifest.xml"))
    except (OSError, KeyError, zipfile.BadZipFile, struct.error, IndexError):
        return None
