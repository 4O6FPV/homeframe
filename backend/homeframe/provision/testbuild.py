"""Test builds of the screen agent: the admin's "Send a test build" (Device tab).

A test build is an agent bundle stamped so that a screen treats it as a test:

- its version is ``<version>+test.<built>`` (the build's Unix time), so the
  admin shows it is not a release, and the next normal update replaces it even
  when the release has the same version;
- it carries ``agent/hadash_agent/TEST_BUILD.json``:
  ``{"test": true, "built": <unix>, "expires": <unix>, "kind": "normal"|"broken"}``,
  inside the signed bundle. The screen's root helper installs a stamped build
  only from the test channel (``/agent/test/``), and only before it expires;
  a stamped build sent as a normal update is refused, so a test build can
  never be replayed as a release.

Kinds, for trying the update path on one screen:

- ``normal``: the agent this server ships, stamped;
- ``broken``: its ``__main__`` exits at once, so the new version never reports
  healthy and the screen must switch back by itself (the 3-minute rollback);
- a *tampered* build is not made here: ``tools/agent-test-build.py --tampered``
  stages a build with a signature that does not match it, and the screen must
  refuse it.

Standard library only: ``tools/agent-test-build.py`` imports this module from a
checkout, without the server's dependencies.
"""

from __future__ import annotations

import io
import json
import re
import tarfile
import time

#: How long a test build may be installed after it is made.
LIFE_S = 3600
#: Where the stamp goes in the bundle, and what the root helper reads.
STAMP = "agent/hadash_agent/TEST_BUILD.json"
_INIT = "agent/hadash_agent/__init__.py"
_MAIN = "agent/hadash_agent/__main__.py"
_VERSION_LINE = re.compile(r'^__version__\s*=\s*"([^"]+)"', re.MULTILINE)
#: The same shape the root helper accepts (agent/systemd/hadash-helper).
TEST_VERSION = re.compile(r"^[0-9A-Za-z.-]{1,18}\+test\.\d{1,12}$")
KINDS = ("normal", "broken")

_BROKEN_MAIN = b'''"""A test build that never starts, on purpose (homeframe provision/testbuild.py).

The screen's root helper waits for this version to report healthy, gives up
after three minutes and switches back to the version it ran before.
"""

raise SystemExit("homeframe test build: broken on purpose, so the screen rolls back")
'''


class TestBuildError(ValueError):
    """Not a test build this server can send."""

    __test__ = False  # not a pytest class, whatever its name says


def release_of(version: str) -> str:
    """The release a version is, or is a test build of."""
    return version.split("+", 1)[0]


def is_test_version(version: str | None) -> bool:
    return bool(version and TEST_VERSION.match(version))


def _members(data: bytes) -> list[tuple[tarfile.TarInfo, bytes | None]]:
    out = []
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as src:
        for member in src.getmembers():
            handle = src.extractfile(member) if member.isfile() else None
            out.append((member, handle.read() if handle else None))
    return out


def stamp(
    bundle: bytes, *, built: int | None = None, life_s: int = LIFE_S, kind: str = "normal"
) -> tuple[bytes, str]:
    """(the stamped bundle, its version) for an agent bundle (tar.gz)."""
    if kind not in KINDS:
        raise TestBuildError(f"kind must be one of {', '.join(KINDS)}")
    if not 0 < life_s <= 24 * 3600:
        raise TestBuildError("a test build lives between a second and a day")
    built = int(time.time()) if built is None else int(built)
    members = _members(bundle)
    files = {m.name: d for m, d in members}
    if _INIT not in files or files[_INIT] is None:
        raise TestBuildError("this is not an agent bundle (no hadash_agent/__init__.py)")
    init = files[_INIT].decode("utf-8")
    found = _VERSION_LINE.search(init)
    if not found:
        raise TestBuildError("the agent does not say its version")
    version = f"{release_of(found.group(1))}+test.{built}"
    if not TEST_VERSION.match(version):
        raise TestBuildError(f"{found.group(1)} is too long a version to stamp")
    replaced = {
        _INIT: _VERSION_LINE.sub(f'__version__ = "{version}"', init, count=1).encode(),
        STAMP: json.dumps(
            {"test": True, "built": built, "expires": built + life_s, "kind": kind}
        ).encode(),
    }
    if kind == "broken":
        replaced[_MAIN] = _BROKEN_MAIN
    out = io.BytesIO()
    with tarfile.open(fileobj=out, mode="w:gz") as dst:
        template = next(m for m, _ in members if m.name == _INIT)
        for member, data in members:
            if member.name in replaced:
                continue
            dst.addfile(member, io.BytesIO(data) if data is not None else None)
        for name, data in replaced.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            info.mode = 0o644
            info.mtime = built
            info.uid = info.gid = template.uid
            info.uname, info.gname = template.uname, template.gname
            dst.addfile(info, io.BytesIO(data))
    return out.getvalue(), version


def read_stamp(bundle: bytes) -> tuple[str, dict]:
    """(version, stamp) of a stamped bundle, or TestBuildError."""
    try:
        files = {m.name: d for m, d in _members(bundle)}
    except (tarfile.TarError, OSError, EOFError) as exc:
        raise TestBuildError("it is not a tar.gz") from exc
    raw, init = files.get(STAMP), files.get(_INIT)
    if raw is None or init is None:
        raise TestBuildError("it carries no test stamp")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise TestBuildError("its test stamp does not parse") from exc
    found = _VERSION_LINE.search(init.decode("utf-8", "replace"))
    version = found.group(1) if found else ""
    if not (
        isinstance(data, dict)
        and isinstance(data.get("built"), int)
        and isinstance(data.get("expires"), int)
        and 0 < data["expires"] - data["built"] <= 24 * 3600
        and is_test_version(version)
    ):
        raise TestBuildError("its test stamp does not parse")
    return version, data
