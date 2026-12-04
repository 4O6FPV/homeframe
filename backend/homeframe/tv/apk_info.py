"""Which app an APK installs as, and which version, read from the APK itself.

An uploaded build says which app it is in its compiled AndroidManifest.xml
(Android's binary XML: a string pool, then one chunk per element). Only the
`<manifest>` element's `package`, `android:versionCode` and
`android:versionName` are read: enough for a deploy to know whether the build
is the TV app's current id or an older one, and for the app's self-update
(#111, panels/app_update.py) to say which version the store holds, without the
Android build tools in the server image.
"""

from __future__ import annotations

import struct
import zipfile
from typing import Any

_XML = 0x0003
_STRING_POOL = 0x0001
_START_ELEMENT = 0x0102
_UTF8 = 1 << 8
_NO_INDEX = 0xFFFFFFFF
_RESOURCE_MAP = 0x0180
_TYPE_STRING = 0x03
_TYPE_INT_DEC = 0x10
_TYPE_INT_HEX = 0x11
# android:versionCode and android:versionName, by resource id: a shrunk
# manifest may leave the attribute's name in the pool empty.
_VERSION_CODE = 0x0101021B
_VERSION_NAME = 0x0101021C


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


def manifest_info(data: bytes) -> dict[str, Any] | None:
    """`package`, `version_code` and `version_name` of the `<manifest>` element
    in a binary AndroidManifest.xml (each None when absent), or None when it is
    not one."""
    if len(data) < 8 or struct.unpack_from("<H", data, 0)[0] != _XML:
        return None
    strings: list[str] = []
    ids: list[int] = []
    at = struct.unpack_from("<H", data, 2)[0]
    while at + 8 <= len(data):
        kind, header, size = struct.unpack_from("<HHI", data, at)
        if size < 8:
            return None
        if kind == _STRING_POOL:
            strings = _strings(data, at)
        elif kind == _RESOURCE_MAP:
            ids = list(struct.unpack_from(f"<{(size - header) // 4}I", data, at + header))
        elif kind == _START_ELEMENT:
            _, name, attr_start, attr_size, attr_count = struct.unpack_from(
                "<IIHHH", data, at + header
            )
            if strings[name] != "manifest":
                return None  # the first element of every manifest is <manifest>
            out: dict[str, Any] = {"package": None, "version_code": None, "version_name": None}
            first = at + header + attr_start
            for i in range(attr_count):
                ns, attr, raw, _, _, kind_, value = struct.unpack_from(
                    "<IIIHBBI", data, first + i * attr_size
                )
                text = (
                    strings[raw] if raw != _NO_INDEX
                    else strings[value] if kind_ == _TYPE_STRING
                    else None
                )
                if ns == _NO_INDEX:
                    if strings[attr] == "package":
                        out["package"] = text
                    continue
                res = ids[attr] if attr < len(ids) else None
                if res == _VERSION_CODE or strings[attr] == "versionCode":
                    if kind_ in (_TYPE_INT_DEC, _TYPE_INT_HEX):
                        out["version_code"] = value
                    elif text and text.isdigit():
                        out["version_code"] = int(text)
                elif res == _VERSION_NAME or strings[attr] == "versionName":
                    out["version_name"] = text
            return out
        at += size
    return None


def manifest_package(data: bytes) -> str | None:
    """`package` of the `<manifest>` element in a binary AndroidManifest.xml."""
    found = manifest_info(data)
    return found["package"] if found else None


def info(apk: str) -> dict[str, Any] | None:
    """What `apk` installs as (`package`, `version_code`, `version_name`), or
    None when it can't be read (not an APK, damaged)."""
    try:
        with zipfile.ZipFile(apk) as zf:
            return manifest_info(zf.read("AndroidManifest.xml"))
    except (OSError, KeyError, zipfile.BadZipFile, struct.error, IndexError):
        return None


def package(apk: str) -> str | None:
    """The id `apk` installs as, or None when it can't be read (not an APK, damaged)."""
    found = info(apk)
    return found["package"] if found else None
