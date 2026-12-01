"""Is there a newer Homeframe, and how does this install get it?

The update centre's server half (api/updates.py). How an update arrives
depends on how Homeframe was installed (`install_path`):

- ``addon``: the Home Assistant add-on. The Supervisor already knows the
  newest version and installs it; we ask it (`/addons/self/info`, allowed by
  the add-on's `hassio_api`) and link to the add-on's page in Home Assistant.
  No call to GitHub at all.
- ``docker``: a published image (`HOMEFRAME_IMAGE`, set by the release
  build). Once a day, unless the owner turned it off, one request to GitHub's
  API for the repository's latest release: no cookie, no token, no version,
  no id; the only header is a fixed `User-Agent`. Its notes are the
  CHANGELOG section. One tap installs it only through the optional helper
  (system/helper.py), which verifies the signature itself; otherwise the
  admin shows the commands.
- ``source``: built from a clone. The same check, and the commands are
  `git pull` and `deploy/build.sh`.
- ``demo``: nothing to update; no check.

The policy: ``notify`` (the default: check and say), ``security`` (also
install a release whose notes have a "Security" section, through the helper,
when it only changes the PATCH number), or ``off`` (no check, no call).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any, Literal

import httpx
from pydantic import BaseModel

from homeframe import __version__
from homeframe.core.env import getenv
from homeframe.core.logging import get_logger

log = get_logger(__name__)

COLLECTION = "server_update"
SETTINGS_ID = "settings"
CHECK_ID = "last_check"

Policy = Literal["notify", "security", "off"]
InstallPath = Literal["addon", "docker", "source", "demo"]

#: GitHub `owner/repository`, filled by scripts/set-owner.sh at publish time;
#: a release image also carries it (HOMEFRAME_REPOSITORY, release.yml).
REPOSITORY = "homeframe/homeframe"
# Spelled in two pieces so scripts/set-owner.sh, which fills the line above,
# leaves this one alone. (Written whole, it was filled too, and the published
# build then took every repository naming the owner for "not published".)
_UNSET = "REPLACE_" "OWNER"

CHECK_EVERY_S = 24 * 3600
FIRST_CHECK_AFTER_S = 15 * 60
NOTES_MAX = 20_000
API = "https://api.github.com"
USER_AGENT = "Homeframe-update-check"
HELPER_FRESH_S = 120

_VERSION = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
_SECURITY = re.compile(r"(?im)^#{2,4}\s*security\b")
_REPO = re.compile(r"^[A-Za-z0-9-]{1,39}/[A-Za-z0-9._-]{1,100}$")


class UpdateSettings(BaseModel):
    policy: Policy = "notify"


def install_path() -> InstallPath:
    if os.environ.get("SUPERVISOR_TOKEN"):
        return "addon"
    if getenv("INSTALL") == "demo":
        return "demo"
    if getenv("IMAGE"):
        return "docker"
    return "source"


def repository() -> str | None:
    """`owner/repo` to check, or None before the project is published."""
    value = getenv("REPOSITORY") or REPOSITORY
    if _UNSET in value or "REPLACE" in value or not _REPO.fullmatch(value):
        return None
    return value


def version_key(version: str | None) -> tuple[int, int, int] | None:
    m = _VERSION.fullmatch((version or "").strip())
    return (int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def newer(candidate: str | None, current: str | None) -> bool:
    a, b = version_key(candidate), version_key(current)
    return a is not None and b is not None and a > b


def patch_only(candidate: str | None, current: str | None) -> bool:
    a, b = version_key(candidate), version_key(current)
    return a is not None and b is not None and a[:2] == b[:2] and a > b


def is_security(notes: str | None) -> bool:
    return bool(_SECURITY.search(notes or ""))


def parse_release(body: dict[str, Any]) -> dict[str, Any] | None:
    tag = str(body.get("tag_name") or "")
    if body.get("draft") or body.get("prerelease") or version_key(tag) is None:
        return None
    notes = str(body.get("body") or "")[:NOTES_MAX]
    url = str(body.get("html_url") or "")
    return {
        "version": tag.removeprefix("v"),
        "notes": notes,
        "security": is_security(notes),
        "url": url if url.startswith("https://github.com/") else None,
        "published_at": body.get("published_at"),
    }


async def fetch_latest(
    repo: str, *, transport: httpx.AsyncBaseTransport | None = None
) -> dict[str, Any]:
    """GitHub's latest release of `repo`. The one call the check makes."""
    async with httpx.AsyncClient(
        timeout=15,
        follow_redirects=False,
        transport=transport,
        headers={"User-Agent": USER_AGENT, "Accept": "application/vnd.github+json"},
    ) as client:
        response = await client.get(f"{API}/repos/{repo}/releases/latest")
    if response.status_code == 404:
        raise LookupError("No release has been published yet.")
    response.raise_for_status()
    found = parse_release(response.json())
    if found is None:
        raise LookupError("The latest release is not a version this server understands.")
    return found


# --- the optional helper's shared folder --------------------------------------------


def updates_dir() -> Path:
    return Path(getenv("UPDATES_DIR", "/updates") or "/updates")


def helper_status(directory: Path | None = None, now: float | None = None) -> dict[str, Any] | None:
    """What the helper last said, while it is alive; else None."""
    path = (directory or updates_dir()) / "status.json"
    try:
        if path.stat().st_size > 64 * 1024:
            return None
        body = json.loads(path.read_text())
    except (OSError, ValueError):
        return None
    if not isinstance(body, dict):
        return None
    beat = body.get("heartbeat")
    if not isinstance(beat, (int, float)) or (now or time.time()) - beat > HELPER_FRESH_S:
        return None
    return body


def ask_helper(action: str, version: str | None = None, directory: Path | None = None) -> str:
    """Leave the helper a request; its id."""
    folder = directory or updates_dir()
    rid = secrets.token_hex(16)
    body: dict[str, Any] = {"id": rid, "action": action}
    if version:
        body["version"] = version
    tmp = folder / f".request.{rid}.tmp"
    tmp.write_text(json.dumps(body))
    os.replace(tmp, folder / "request.json")
    return rid


def running_version() -> str:
    """This server's version (one place, so the update centre and its tests agree)."""
    return __version__


def tell_helper_version(directory: Path | None = None) -> None:
    """This server's version, for the helper's labels ("go back to 0.4.1")."""
    folder = directory or updates_dir()
    if not folder.is_dir():
        return
    try:
        tmp = folder / ".server.json.tmp"
        tmp.write_text(json.dumps({"version": running_version()}))
        os.replace(tmp, folder / "server.json")
    except OSError:
        pass


# --- the Home Assistant add-on -------------------------------------------------------

SUPERVISOR_SELF = "http://supervisor/addons/self/info"


async def addon_info(*, transport: httpx.AsyncBaseTransport | None = None) -> dict[str, Any] | None:
    token = os.environ.get("SUPERVISOR_TOKEN")
    if not token:
        return None
    async with httpx.AsyncClient(timeout=10, transport=transport) as client:
        response = await client.get(SUPERVISOR_SELF, headers={"Authorization": f"Bearer {token}"})
    response.raise_for_status()
    data = (response.json() or {}).get("data") or {}
    slug = str(data.get("slug") or "")
    return {
        "version": data.get("version"),
        "latest": data.get("version_latest"),
        "update_available": bool(data.get("update_available")),
        "auto_update": bool(data.get("auto_update")),
        "slug": slug,
        # Opens this add-on's page in the owner's own Home Assistant.
        "link": (
            f"https://my.home-assistant.io/redirect/supervisor_addon/?addon={slug}"
            if re.fullmatch(r"[a-z0-9_]{1,64}", slug)
            else None
        ),
    }


# --- the record and the daily check ---------------------------------------------------

Fetch = Callable[[str], Awaitable[dict[str, Any]]]


class ServerUpdates:
    def __init__(
        self, store: Any, *, fetch: Fetch | None = None, now: Callable[[], float] = time.time
    ) -> None:
        self._col = store.collection(COLLECTION, revisions=False)
        # Looked up at each check when not given (tests replace the module's).
        self._fetch = fetch
        self._now = now
        self._task: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()

    def settings(self) -> UpdateSettings:
        try:
            return UpdateSettings.model_validate(self._col.get(SETTINGS_ID))
        except Exception:  # noqa: BLE001 - never set
            return UpdateSettings()

    def set_settings(self, value: UpdateSettings) -> UpdateSettings:
        self._col.put(SETTINGS_ID, value.model_dump())
        return value

    def last_check(self) -> dict[str, Any] | None:
        try:
            return dict(self._col.get(CHECK_ID))
        except Exception:  # noqa: BLE001 - never checked
            return None

    def checks(self) -> bool:
        """Whether this install asks GitHub at all."""
        return (
            self.settings().policy != "off"
            and install_path() in ("docker", "source")
            and repository() is not None
        )

    async def check(self) -> dict[str, Any] | None:
        if not self.checks():
            return self.last_check()
        repo = repository()
        assert repo is not None
        async with self._lock:
            record: dict[str, Any] = {"at": self._now()}
            try:
                record["latest"] = await (self._fetch or fetch_latest)(repo)
                record["ok"] = True
            except Exception as exc:  # noqa: BLE001 - said in the admin, tried again tomorrow
                record["ok"] = False
                record["error"] = (
                    str(exc)[:200]
                    if isinstance(exc, LookupError)
                    else "GitHub could not be reached."
                )
                previous = self.last_check() or {}
                if previous.get("latest"):
                    record["latest"] = previous["latest"]
                log.info("server_update_check_failed", error=type(exc).__name__)
            self._col.put(CHECK_ID, record)
            return record

    def available(self) -> dict[str, Any] | None:
        latest = (self.last_check() or {}).get("latest")
        return latest if latest and newer(latest.get("version"), running_version()) else None

    def due(self) -> bool:
        last = self.last_check()
        return last is None or self._now() - float(last.get("at") or 0) >= CHECK_EVERY_S

    def auto_install(self, ctx: Any) -> str | None:
        """Policy `security`: a PATCH release with security fixes, through the
        helper, when it is there and idle. The owner chose this in advance."""
        if self.settings().policy != "security" or install_path() != "docker":
            return None
        latest = self.available()
        if (
            not latest
            or not latest.get("security")
            or not patch_only(latest["version"], running_version())
        ):
            return None
        helper = helper_status()
        if helper is None or helper.get("state") == "working":
            return None
        if helper.get("version") == latest["version"] and helper.get("state") == "failed":
            return None  # tried and failed: the owner decides now
        rid = ask_helper("update", latest["version"])
        ctx.audit.record(
            actor="",
            action="server.auto_update",
            target=latest["version"],
            detail={"version": latest["version"]},
        )
        log.info("server_update_auto", version=latest["version"])
        return rid

    async def start(self, ctx: Any) -> None:
        # At once: the helper labels its data copy with the version it replaces.
        tell_helper_version()

        async def loop() -> None:
            await asyncio.sleep(FIRST_CHECK_AFTER_S)
            while True:
                try:
                    tell_helper_version()
                    if self.checks() and self.due():
                        await self.check()
                    self.auto_install(ctx)
                except Exception:  # noqa: BLE001 - the loop must outlive one bad check
                    log.exception("server_update_loop_failed")
                await asyncio.sleep(3600)

        self._task = asyncio.get_running_loop().create_task(loop())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001, S110 - stopping
                pass


def updates_of(ctx: Any) -> ServerUpdates:
    found = getattr(ctx, "_server_updates", None)
    if found is None:
        found = ServerUpdates(ctx.store)
        ctx._server_updates = found  # noqa: SLF001
    return found
