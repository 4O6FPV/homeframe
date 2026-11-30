"""The agent as it travels to a Pi: where its source is, and the tarball of it.

Split from `install.py` so the thing being sent and the act of sending it are
read apart. The agent ships with the server on purpose — see install.py.
"""

from __future__ import annotations

import io
import tarfile
from pathlib import Path

from homeframe.core.env import getenv
from homeframe.provision.remote import InstallError

#: Where the agent source lives in the image. Overridable for tests and for
#: running the server from a checkout, where it sits beside the backend.
#: `Path("")` is `Path(".")`, which is truthy — so `Path(env) or fallback` would
#: silently resolve to the current working directory whenever the variable is
#: unset, and tar up whatever the server happened to be started from.
_AGENT_DIR_ENV = (getenv("AGENT_DIR") or "").strip()
AGENT_DIR = (
    Path(_AGENT_DIR_ENV)
    if _AGENT_DIR_ENV
    else Path(__file__).resolve().parents[3] / "agent"
)


def build_tarball(source: Path = AGENT_DIR, extra: dict[str, bytes] | None = None) -> bytes:
    """The agent source as a tarball, built in memory, with `extra` files added
    under `agent/` (the server's update key, provision/updatekey.py).

    Excludes the things that make a source tree bigger than the thing it
    describes — a `.venv` from somebody's laptop is tens of megabytes over SSH
    to a Pi Zero, and `__pycache__` compiled for the wrong architecture is
    worse than useless.
    """
    if not source.is_dir():
        raise InstallError(
            f"No agent source at {source}. The server image should carry it; "
            "set HOMEFRAME_AGENT_DIR if it lives elsewhere.",
            code="no_agent_source",
        )

    skip = {"__pycache__", ".venv", "venv", ".pytest_cache", "build", "dist", ".git"}

    def keep(entry: tarfile.TarInfo) -> tarfile.TarInfo | None:
        parts = set(Path(entry.name).parts)
        if parts & skip or entry.name.endswith((".pyc", ".pyo")):
            return None
        # Owned by root in the tarball rather than by whoever built the image.
        # A uid that does not exist on the Pi is not an error, but it does
        # leave files owned by a number, which is the sort of thing somebody
        # finds a year later and cannot explain.
        entry.uid = entry.gid = 0
        entry.uname = entry.gname = "root"
        return entry

    buffer = io.BytesIO()
    with tarfile.open(fileobj=buffer, mode="w:gz") as archive:
        archive.add(source, arcname="agent", filter=keep)
        for name, data in sorted((extra or {}).items()):
            info = tarfile.TarInfo(f"agent/{name}")
            info.size = len(data)
            info.mode = 0o644
            archive.addfile(keep(info), io.BytesIO(data))
    return buffer.getvalue()
