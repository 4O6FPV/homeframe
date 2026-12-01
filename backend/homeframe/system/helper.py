"""The optional updater helper: one-tap server updates for a Docker install.

Runs in its own small container (deploy/updater, `docker compose --profile
updater up -d`), never inside the server. It holds the Docker socket, which
is root on the host, so it is built to be told as little as possible:

- The server can only *ask*, by writing `request.json` into a small volume the
  two share (`/updates`): `{"id", "action": "update", "version": "X.Y.Z"}` or
  `{"id", "action": "rollback"}`. There is no port, no API and no token.
- Nothing in a request is trusted beyond its shape. The image to install is
  found by the helper itself: only the *newest* release, and only when it is
  the `vX.Y.Z` asked for, of the repository it was
  configured with (`HOMEFRAME_REPOSITORY`, in compose, which the server cannot
  write), the server image's digest from that release's `image-digests.txt`,
  and `cosign verify` of that digest against that repository's release
  workflow *for that tag*. Only then is it pulled, by digest.
- A rollback goes only to the image this helper itself recorded before its
  last update, with the copy of the data volume it took then.

So a server that was taken over can make the helper install a genuine,
signed Homeframe release, or go back to the one before: nothing else.

An update: verify → pull → stop the server → copy the data volume →
`HOMEFRAME_IMAGE=<image>@<digest>` in the project's `.env` → start → wait for
the healthcheck. If the new version is not healthy within `HEALTH_WAIT_S`,
the helper puts the previous image and the data copy back by itself.

What it says is written to `status.json` beside the request, every few
seconds (`heartbeat`): the server shows "one-tap updates" only while that is
fresh. Standard library only: the image is Alpine with Python, the Docker CLI
with Compose, and cosign.
"""

from __future__ import annotations

import contextlib
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import tarfile
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path
from typing import Any

HELPER_VERSION = "1"

REQUEST = "request.json"
STATUS = "status.json"
#: What the server writes about itself (its version), read for the labels only.
SERVER = "server.json"
STATE = "state.json"

MAX_REQUEST_BYTES = 4096
MAX_DIGESTS_BYTES = 64 * 1024
MAX_RELEASE_BYTES = 2 * 1024 * 1024
HEALTH_WAIT_S = 240
POLL_S = 5
#: A request this soon after the last one ended is refused: a server taken
#: over cannot keep the helper (and GitHub's rate limit) busy.
MIN_GAP_S = 60
#: How long after an update "Roll back" stays possible. Later, the data has
#: moved on too far to throw away without a person deciding by hand.
ROLLBACK_DAYS = 30
SERVICES = ("server", "announce")
IMAGE_VAR = "HOMEFRAME_IMAGE"
OIDC_ISSUER = "https://token.actions.githubusercontent.com"

_REPO = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9-]{0,38})/[A-Za-z0-9._-]{1,100}$")
_VERSION = re.compile(r"^(0|[1-9]\d{0,4})\.(0|[1-9]\d{0,4})\.(0|[1-9]\d{0,4})$")
_REQUEST_ID = re.compile(r"^[0-9a-f]{32}$")
_DIGEST = re.compile(r"^sha256:[0-9a-f]{64}$")
_IMAGE_REF = re.compile(r"^ghcr\.io/[a-z0-9-]+/homeframe@sha256:[0-9a-f]{64}$")


class Refused(Exception):
    """A request, a release or a step that is not going ahead; the message is said."""


# --- what the server may ask ------------------------------------------------------


def valid_repository(value: str | None) -> str:
    if not value or not _REPO.fullmatch(value) or ".." in value:
        raise Refused("HOMEFRAME_REPOSITORY is not set to owner/repository.")
    return value


def parse_request(raw: bytes) -> dict[str, str]:
    """A request's shape, or Refused. Nothing else in it is read."""
    if len(raw) > MAX_REQUEST_BYTES:
        raise Refused("The request is too big.")
    try:
        body = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise Refused("The request is not JSON.") from exc
    if not isinstance(body, dict):
        raise Refused("The request is not an object.")
    rid = body.get("id")
    action = body.get("action")
    if not isinstance(rid, str) or not _REQUEST_ID.fullmatch(rid):
        raise Refused("The request has no id.")
    if action == "rollback":
        return {"id": rid, "action": "rollback"}
    if action == "update":
        version = body.get("version")
        if not isinstance(version, str) or not _VERSION.fullmatch(version):
            raise Refused("The request names no version.")
        return {"id": rid, "action": "update", "version": version}
    raise Refused("The request asks for something the helper does not do.")


def image_name(repository: str) -> str:
    """The server image the release workflow publishes: lower-case owner."""
    return f"ghcr.io/{repository.split('/')[0].lower()}/homeframe"


def parse_digests(text: str, image: str) -> str:
    """The digest `image-digests.txt` gives `image` (lines: `<digest>  <image>`)."""
    for line in text.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[1] == image and _DIGEST.fullmatch(parts[0]):
            return parts[0]
    raise Refused(f"The release does not list a digest for {image}.")


def identity_regexp(repository: str, version: str) -> str:
    """What the signature's certificate must name: this repository's release
    workflow, run for exactly this tag."""
    return (
        "^https://github\\.com/"
        + re.escape(repository)
        + "/\\.github/workflows/release\\.yml@refs/tags/v"
        + re.escape(version)
        + "$"
    )


def set_env_line(text: str, name: str, value: str) -> str:
    """`text` (a .env file) with `name=value` set, every other line kept."""
    if not re.fullmatch(r"[A-Z_][A-Z0-9_]*", name) or "\n" in value:
        raise Refused("Not a variable the helper writes.")
    lines = text.splitlines()
    out, done = [], False
    for line in lines:
        if re.match(rf"^\s*(export\s+)?{name}\s*=", line):
            if not done:
                out.append(f"{name}={value}")
                done = True
            continue
        out.append(line)
    if not done:
        out.append(f"{name}={value}")
    return "\n".join(out) + "\n"


def env_value(text: str, name: str) -> str | None:
    for line in text.splitlines():
        m = re.match(rf"^\s*(?:export\s+)?{name}\s*=\s*(.*)$", line)
        if m:
            return m.group(1).strip().strip("\"'") or None
    return None


# --- files in a directory the server can write ----------------------------------------


def read_nofollow(dir_fd: int, name: str, limit: int) -> bytes | None:
    """A regular file in the shared directory, never through a link."""
    try:
        fd = os.open(name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=dir_fd)
    except FileNotFoundError:
        return None
    except OSError as exc:  # a link (ELOOP), a fifo: not a request
        raise Refused("The request is not a plain file.") from exc
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise Refused("The request is not a plain file.")
        return os.read(fd, limit + 1)
    finally:
        os.close(fd)


def write_in(dir_fd: int, name: str, data: bytes, mode: int = 0o644) -> None:
    """Whole, then renamed over `name`: a link planted at `name` is replaced,
    never followed."""
    tmp = f".{name}.{secrets.token_hex(6)}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, mode, dir_fd=dir_fd)
    try:
        os.write(fd, data)
    finally:
        os.close(fd)
    os.replace(tmp, name, src_dir_fd=dir_fd, dst_dir_fd=dir_fd)


def unlink_in(dir_fd: int, name: str) -> None:
    with contextlib.suppress(FileNotFoundError):
        os.unlink(name, dir_fd=dir_fd)


# --- the data copy ----------------------------------------------------------------------


def data_size(data_dir: Path) -> int:
    """Bytes in the data folder, refusing anything but files and folders: a
    link, a pipe or a device has no business there, and a copy that held one
    could not be put back safely (it would have been planted)."""
    total = 0
    for root, dirs, files in os.walk(data_dir, followlinks=False):
        for name in dirs + files:
            info = os.lstat(os.path.join(root, name))
            if stat.S_ISSOCK(info.st_mode):
                continue  # a socket is left out of the copy, as tar does
            if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)):
                rel = os.path.relpath(os.path.join(root, name), data_dir)
                raise Refused(f"The data folder holds something that is not a file ({rel}).")
            if stat.S_ISREG(info.st_mode):
                total += info.st_size
    return total


def copy_data(data_dir: Path, archive: Path) -> None:
    """The data volume as it is. Refused before anything changes when it
    holds anything but files and folders, or when the copy may not fit."""
    size = data_size(data_dir)
    free = shutil.disk_usage(archive.parent).free
    if size > free * 0.9:
        raise Refused(
            f"Not enough space for a copy of the data ({size // 2**20} MB, "
            f"{free // 2**20} MB free). Free some space, or set HOMEFRAME_UPDATER_BACKUP=0."
        )
    tmp = archive.with_name(archive.name + ".part")
    try:
        with tarfile.open(tmp, "w:gz") as tar:
            for entry in sorted(os.listdir(data_dir)):
                tar.add(data_dir / entry, arcname=entry, recursive=True)
        _check_archive(tmp, data_dir)
    except BaseException:
        with contextlib.suppress(OSError):
            tmp.unlink()
        raise
    os.replace(tmp, archive)


def _check_archive(archive: Path, data_dir: Path) -> None:
    """Files and folders only, each inside the folder (tarfile's `data`
    filter on top): no link, hard link, pipe or device is ever recreated."""
    with tarfile.open(archive, "r:gz") as tar:
        for member in tar.getmembers():
            if not (member.isreg() or member.isdir()):
                raise Refused(f"The data copy holds something that is not a file ({member.name}).")
            try:
                _keep_owner(member, str(data_dir))
            except tarfile.FilterError as exc:
                raise Refused(f"The data copy holds something unsafe ({member.name}).") from exc


def _keep_owner(member: tarfile.TarInfo, path: str) -> tarfile.TarInfo:
    """tarfile's `data` filter (no absolute paths, nothing outside), with each
    file's owner kept: the server runs as its own user."""
    safe = tarfile.data_filter(member, path)
    return safe.replace(uid=member.uid, gid=member.gid, deep=False)


def restore_data(archive: Path, data_dir: Path) -> None:
    """The copy put back. Every member is checked before anything is removed:
    an unsafe archive is refused whole, and the data is left as it is."""
    _check_archive(archive, data_dir)
    for entry in os.listdir(data_dir):
        target = data_dir / entry
        if target.is_symlink() or not target.is_dir():
            target.unlink()
        else:
            shutil.rmtree(target)
    with tarfile.open(archive, "r:gz") as tar:
        tar.extractall(data_dir, numeric_owner=True, filter=_keep_owner)  # noqa: S202 - filtered


# --- the helper -------------------------------------------------------------------------


def _fetch(url: str, limit: int) -> bytes:
    if not url.startswith(("https://api.github.com/", "https://github.com/")):
        raise Refused("Not a GitHub address.")
    request = urllib.request.Request(  # noqa: S310 - https GitHub only, checked above
        url, headers={"User-Agent": "Homeframe-updater", "Accept": "application/vnd.github+json"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310
        data = response.read(limit + 1)
    if len(data) > limit:
        raise Refused("GitHub's answer is too big.")
    return data


def _run(
    args: list[str], cwd: str | None = None, timeout: int = 600, env: dict[str, str] | None = None
) -> str:
    done = subprocess.run(  # noqa: S603 - fixed programs, arguments checked above
        args, cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout, check=False
    )
    if done.returncode != 0:
        tail = (done.stderr or done.stdout or "").strip().splitlines()[-3:]
        raise Refused(
            f"{args[0]} {args[1] if len(args) > 1 else ''} failed: {' '.join(tail)[:300]}"
        )
    return done.stdout


class Helper:
    def __init__(
        self,
        *,
        repository: str,
        updates_dir: Path,
        state_dir: Path,
        data_dir: Path,
        project_dir: Path,
        run: Callable[..., str] = _run,
        fetch: Callable[[str, int], bytes] = _fetch,
        now: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        backup: bool = True,
    ) -> None:
        self.repository = valid_repository(repository)
        self.image = image_name(self.repository)
        self.updates_dir = updates_dir
        self.state_dir = state_dir
        self.data_dir = data_dir
        self.project_dir = project_dir
        self._run = run
        self._fetch = fetch
        self._now = now
        self._sleep = sleep
        self.backup = backup
        self.status: dict[str, Any] = {"state": "idle"}
        self._last_done = float("-inf")
        self._dir_fd = os.open(updates_dir, os.O_RDONLY | os.O_DIRECTORY)

    # --- state ---------------------------------------------------------------

    def state(self) -> dict[str, Any]:
        try:
            return json.loads((self.state_dir / STATE).read_text())
        except (OSError, ValueError):
            return {}

    def save_state(self, state: dict[str, Any]) -> None:
        tmp = self.state_dir / f".{STATE}.tmp"
        tmp.write_text(json.dumps(state, indent=1))
        os.replace(tmp, self.state_dir / STATE)

    def server_version(self) -> str | None:
        try:
            raw = read_nofollow(self._dir_fd, SERVER, 4096)
            version = json.loads(raw or b"{}").get("version")
        except (Refused, ValueError, AttributeError):
            return None
        return version if isinstance(version, str) and _VERSION.fullmatch(version) else None

    def say(self, **fields: Any) -> None:
        self.status.update(fields)
        state = self.state()
        body = {
            **self.status,
            "helper": HELPER_VERSION,
            "repository": self.repository,
            "heartbeat": int(self._now()),
            "current": state.get("current"),
            "previous": state.get("previous"),
            "can_roll_back": self.can_roll_back(state),
        }
        data = json.dumps(body).encode()
        try:
            write_in(self._dir_fd, STATUS, data)
        except IsADirectoryError:
            # The server owns the folder and made a folder of the name: gone.
            shutil.rmtree(STATUS, dir_fd=self._dir_fd)
            write_in(self._dir_fd, STATUS, data)

    def can_roll_back(self, state: dict[str, Any]) -> bool:
        previous = state.get("previous") or {}
        at = state.get("updated_at") or 0
        return bool(previous.get("image")) and self._now() - at <= ROLLBACK_DAYS * 86400

    # --- docker --------------------------------------------------------------

    def compose(self, *args: str, timeout: int = 600) -> str:
        # compose.release.yml names the folder by HOMEFRAME_DIR (or PWD), and
        # nothing sets either here: say it.
        folder = str(self.project_dir)
        return self._run(
            ["docker", "compose", "--project-directory", folder, *args],
            cwd=folder,
            timeout=timeout,
            env={**os.environ, "PWD": folder, "HOMEFRAME_DIR": folder},
        )

    def env_path(self) -> Path:
        return self.project_dir / ".env"

    def current_image(self) -> str | None:
        try:
            return env_value(self.env_path().read_text(), IMAGE_VAR)
        except OSError:
            return None

    def running_ref(self) -> str | None:
        """The server's image as it runs now, by digest: a tag (`:latest`)
        would move, and "go back" would not go back."""
        try:
            container = self.compose("ps", "-q", "server", timeout=60).strip()
            if container:
                image_id = self._run(
                    ["docker", "inspect", "-f", "{{.Image}}", container], timeout=60
                ).strip()
                digests = json.loads(
                    self._run(
                        ["docker", "image", "inspect", "-f", "{{json .RepoDigests}}", image_id],
                        timeout=60,
                    )
                    or "[]"
                )
                for ref in digests or []:
                    if isinstance(ref, str) and _IMAGE_REF.fullmatch(ref):
                        return ref
        except (Refused, ValueError, OSError, subprocess.SubprocessError):
            pass
        return self.current_image()

    def set_image(self, ref: str | None) -> None:
        """`.env` with HOMEFRAME_IMAGE set (or, None, removed: compose's
        default), its owner and mode kept."""
        path = self.env_path()
        try:
            text = path.read_text()
            info: os.stat_result | None = path.stat()
        except FileNotFoundError:
            text, info = "", None
        if ref is None:
            kept = [
                line
                for line in text.splitlines()
                if not re.match(rf"^\s*(export\s+)?{IMAGE_VAR}\s*=", line)
            ]
            out = "\n".join(kept) + ("\n" if kept else "")
        else:
            out = set_env_line(text, IMAGE_VAR, ref)
        tmp = path.with_name(".env.homeframe-updater.tmp")
        tmp.write_text(out)
        if info is not None:
            os.chmod(tmp, stat.S_IMODE(info.st_mode))
            with contextlib.suppress(PermissionError):
                os.chown(tmp, info.st_uid, info.st_gid)
        else:
            os.chmod(tmp, 0o600)
        os.replace(tmp, path)

    def healthy(self) -> bool:
        deadline = self._now() + HEALTH_WAIT_S
        while self._now() < deadline:
            container = self.compose("ps", "-q", "server", timeout=60).strip()
            if container:
                health = self._run(
                    ["docker", "inspect", "-f", "{{.State.Health.Status}}", container], timeout=60
                ).strip()
                if health == "healthy":
                    return True
                if health == "unhealthy":
                    return False
            self._sleep(5)
        return False

    def archive_for(self, version: str | None) -> Path:
        return self.state_dir / f"data-before-{version or 'unknown'}.tar.gz"

    # --- the two things it does ----------------------------------------------

    def verified_ref(self, version: str) -> str:
        # Only ever the newest release: a request for an older one (a server
        # taken over, asking for a version with a known hole) is refused here.
        release = json.loads(
            self._fetch(
                f"https://api.github.com/repos/{self.repository}/releases/latest",
                MAX_RELEASE_BYTES,
            )
        )
        if (
            release.get("tag_name") != f"v{version}"
            or release.get("draft")
            or release.get("prerelease")
        ):
            raise Refused(f"v{version} is not the newest published release.")
        prefix = f"https://github.com/{self.repository}/releases/download/"
        asset = next(
            (a for a in release.get("assets") or [] if a.get("name") == "image-digests.txt"), None
        )
        url = (asset or {}).get("browser_download_url") or ""
        if not url.startswith(prefix):
            raise Refused(f"v{version} has no image digests.")
        digest = parse_digests(self._fetch(url, MAX_DIGESTS_BYTES).decode(), self.image)
        ref = f"{self.image}@{digest}"
        if not _IMAGE_REF.fullmatch(ref):
            raise Refused("The image name is not one the helper installs.")
        self.say(step="verifying")
        self._run(
            [
                "cosign",
                "verify",
                ref,
                "--certificate-identity-regexp",
                identity_regexp(self.repository, version),
                "--certificate-oidc-issuer",
                OIDC_ISSUER,
            ],
            timeout=300,
        )
        return ref

    def update(self, version: str) -> None:
        state = self.state()
        running = (state.get("current") or {}).get("version") or self.server_version()
        if running and _key(version) <= _key(running):
            raise Refused(f"{running} is already as new as {version}.")
        ref = self.verified_ref(version)
        self.say(step="downloading")
        self._run(["docker", "pull", ref], timeout=1800)
        before = {"image": self.running_ref(), "version": running}
        archive = self.archive_for(running)
        # Only this attempt's own copy is ever put back: one left by an earlier
        # attempt, restored when this one failed before its own copy (no
        # space, the stop refused), would have replaced the data with the data
        # as it was then. A successful put-back removes its copy, so one still
        # here is from a put-back that did not finish: it may be the only
        # whole copy of the data, and is neither used nor thrown away.
        partial = archive.with_name(archive.name + ".new")
        if partial.exists():
            raise Refused(
                f"A copy of the data from an update that could not be put back is in the "
                f"helper's volume ({partial.name}). Check the data, then move that file "
                "away before updating."
            )
        copied: Path | None = None
        try:
            self.say(step="stopping")
            self.compose("stop", *SERVICES)
            if self.backup:
                self.say(step="copying_data")
                copy_data(self.data_dir, partial)
                copied = partial
            self.set_image(ref)
            self.say(step="starting")
            self.compose("up", "-d", *SERVICES)
            ok = self.healthy()
        except Exception:
            self._put_back(before, copied)
            _discard(partial)
            raise
        if not ok:
            self._put_back(before, copied)
            # Put back: the copy has done its work (only one copy is kept).
            _discard(partial)
            raise Refused(
                f"{version} did not start; the helper put {running or 'the previous version'} back."
            )
        if self.backup:
            os.replace(partial, archive)
        state["previous"] = before if before.get("image") else None
        state["previous_archive"] = archive.name if self.backup else None
        state["current"] = {"image": ref, "version": version}
        state["updated_at"] = self._now()
        self.save_state(state)
        # Only now: the copy the new state names is in place.
        for old in self.state_dir.glob("data-before-*.tar.gz"):
            if old.name != state["previous_archive"]:
                old.unlink()

    def _put_back(self, before: dict[str, Any], archive: Path | None) -> None:
        """The image and data from before, as far as each step goes, and the
        server started again whatever happened: never left stopped."""
        self.say(step="putting_back")
        try:
            with contextlib.suppress(Exception):
                self.compose("stop", *SERVICES)
            if archive is not None and archive.exists():
                restore_data(archive, self.data_dir)
            self.set_image(before.get("image"))
        finally:
            self.compose("up", "-d", *SERVICES)

    def rollback(self) -> None:
        state = self.state()
        previous = state.get("previous")
        if not previous or not previous.get("image"):
            raise Refused("There is no earlier version to go back to.")
        if not self.can_roll_back(state):
            raise Refused(
                f"The last update is more than {ROLLBACK_DAYS} days old: go back by hand "
                "(docs/help/server-updates.md)."
            )
        archive_name = state.get("previous_archive")
        archive = self.state_dir / archive_name if archive_name else None
        now_image = self.running_ref()
        # The data as it is now, kept: a rollback never throws it away for good.
        # Only a copy this rollback made is put back if it fails (as update).
        keep = self.state_dir / "data-before-rollback.tar.gz"
        kept: Path | None = None
        try:
            self.say(step="stopping")
            self.compose("stop", *SERVICES)
            if archive is not None and archive.exists():
                self.say(step="copying_data")
                copy_data(self.data_dir, keep)
                kept = keep
                self.say(step="restoring_data")
                restore_data(archive, self.data_dir)
            self.set_image(previous["image"])
            self.say(step="starting")
            self.compose("up", "-d", *SERVICES)
            ok = self.healthy()
        except Exception:
            self._put_back({"image": now_image}, kept)
            raise
        if not ok:
            self._put_back({"image": now_image}, kept)
            raise Refused("The earlier version did not start; the helper put this one back.")
        state["current"] = previous
        state["previous"] = None
        state["previous_archive"] = None
        state["rolled_back_at"] = self._now()
        self.save_state(state)

    # --- the loop ------------------------------------------------------------

    def once(self) -> None:
        try:
            self._once()
        except Exception as exc:  # noqa: BLE001 - the loop never dies on one bad turn
            with contextlib.suppress(Exception):
                self.say(state="failed", step=None, message=f"{type(exc).__name__}")

    def _once(self) -> None:
        try:
            raw = read_nofollow(self._dir_fd, REQUEST, MAX_REQUEST_BYTES)
        except Refused as exc:
            unlink_in(self._dir_fd, REQUEST)
            self.say(state="failed", step=None, message=str(exc), request=None)
            return
        if raw is None:
            self.say()
            return
        unlink_in(self._dir_fd, REQUEST)
        try:
            request = parse_request(raw)
        except Refused as exc:
            self.say(state="failed", step=None, message=str(exc), request=None)
            return
        if self._now() - self._last_done < MIN_GAP_S:
            self.say(state="failed", step=None, request=request["id"],
                     message="Too soon after the last one: ask again in a minute.")
            return
        self.say(
            state="working",
            step="checking",
            message=None,
            request=request["id"],
            action=request["action"],
            version=request.get("version"),
        )
        try:
            if request["action"] == "update":
                self.update(request["version"])
            else:
                self.rollback()
        except Refused as exc:
            self.say(state="failed", step=None, message=str(exc))
        except Exception as exc:  # noqa: BLE001 - said, and the loop goes on
            self.say(state="failed", step=None, message=f"{type(exc).__name__}: {str(exc)[:200]}")
        else:
            self.say(state="done", step=None, message=None)
        finally:
            self._last_done = self._now()

    def forever(self) -> None:
        while True:
            self.once()
            self._sleep(POLL_S)


def _discard(path: Path) -> None:
    with contextlib.suppress(FileNotFoundError):
        path.unlink()


def _key(version: str) -> tuple[int, ...]:
    return tuple(int(p) for p in version.split("."))


def prepare_shared(updates_dir: Path, uid: int) -> None:
    """The shared volume's root belongs to the server's user, so it can leave
    a request; the helper only ever reads it without following links."""
    os.chown(updates_dir, uid, uid)
    os.chmod(updates_dir, 0o755)  # noqa: S103 - the server reads, only its owner writes


def main() -> None:  # pragma: no cover - the container's entry point
    updates = Path(os.environ.get("HOMEFRAME_UPDATES_DIR", "/updates"))
    with contextlib.suppress(OSError):
        prepare_shared(updates, int(os.environ.get("HOMEFRAME_SERVER_UID", "10001")))
    helper = Helper(
        repository=os.environ.get("HOMEFRAME_REPOSITORY", ""),
        updates_dir=updates,
        state_dir=Path(os.environ.get("HOMEFRAME_UPDATER_STATE", "/state")),
        data_dir=Path(os.environ.get("HOMEFRAME_UPDATER_DATA", "/homeframe-data")),
        project_dir=Path(os.environ.get("HOMEFRAME_PROJECT_DIR") or os.getcwd()),
        backup=os.environ.get("HOMEFRAME_UPDATER_BACKUP", "1") != "0",
    )
    helper.forever()


if __name__ == "__main__":  # pragma: no cover
    main()
