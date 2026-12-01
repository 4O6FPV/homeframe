"""The optional updater helper (system/helper.py), with Docker, cosign and
GitHub played by fakes: it only takes requests of the right shape, installs
only the newest release, verified for exactly that tag, by digest; it copies
the data first and puts everything back when the new version does not start;
it never follows a link planted in the folder the server can write.
"""

from __future__ import annotations

import json
import os
import tarfile
from pathlib import Path

import pytest

from homeframe.system import helper as h

REPO = "Some-Org/homeframe"
DIGEST = "sha256:" + "a" * 64
OTHER = "sha256:" + "b" * 64
REF = f"ghcr.io/some-org/homeframe@{DIGEST}"
#: What the server runs before the update, by digest (`docker image inspect`).
RUNNING = "ghcr.io/some-org/homeframe@sha256:" + "d" * 64


# --- shapes -----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "raw",
    [
        b"not json",
        b"[]",
        b'{"action": "update", "version": "1.2.3"}',
        b'{"id": "x", "action": "update", "version": "1.2.3"}',
        b'{"id": "' + b"0" * 32 + b'", "action": "update"}',
        b'{"id": "' + b"0" * 32 + b'", "action": "update", "version": "1.2.3; rm -rf /"}',
        b'{"id": "' + b"0" * 32 + b'", "action": "update", "version": "../1.2.3"}',
        b'{"id": "' + b"0" * 32 + b'", "action": "exec", "cmd": "sh"}',
        b"{" + b" " * 5000 + b"}",
    ],
)
def test_a_request_of_any_other_shape_is_refused(raw: bytes) -> None:
    with pytest.raises(h.Refused):
        h.parse_request(raw)


def test_the_two_requests() -> None:
    rid = "0" * 32
    assert h.parse_request(
        json.dumps({"id": rid, "action": "rollback", "image": "evil"}).encode()
    ) == {"id": rid, "action": "rollback"}
    assert h.parse_request(
        json.dumps({"id": rid, "action": "update", "version": "0.4.1", "image": "evil"}).encode()
    ) == {"id": rid, "action": "update", "version": "0.4.1"}


@pytest.mark.parametrize("repo", ["", "x", "a/b/c", "../x", "a b/c", "-a/b", "a/.."])
def test_the_repository_must_be_owner_slash_name(repo: str) -> None:
    with pytest.raises(h.Refused):
        h.valid_repository(repo)


def test_the_digest_comes_from_the_servers_own_line() -> None:
    text = (
        f"{OTHER}  ghcr.io/some-org/homeframe-addon\n"
        f"{DIGEST}  ghcr.io/some-org/homeframe\n"
        f"{OTHER}  ghcr.io/some-org/homeframe-updater\n"
    )
    assert h.parse_digests(text, "ghcr.io/some-org/homeframe") == DIGEST
    with pytest.raises(h.Refused):
        h.parse_digests("sha256:short  ghcr.io/some-org/homeframe\n", "ghcr.io/some-org/homeframe")


def test_the_signature_must_name_this_repositorys_workflow_for_this_tag() -> None:
    import re

    rx = re.compile(h.identity_regexp(REPO, "0.4.1"))
    good = f"https://github.com/{REPO}/.github/workflows/release.yml@refs/tags/v0.4.1"
    assert rx.fullmatch(good)
    for bad in (
        f"https://github.com/{REPO}/.github/workflows/release.yml@refs/tags/v0.4.10",
        f"https://github.com/{REPO}/.github/workflows/release.yml@refs/heads/main",
        f"https://github.com/{REPO}x/.github/workflows/release.yml@refs/tags/v0.4.1",
        f"https://github.com/{REPO}/.github/workflows/other.yml@refs/tags/v0.4.1",
        f"https://github.comX{REPO}/.github/workflows/release.yml@refs/tags/v0.4.1",
    ):
        assert not rx.search(bad), bad


def test_the_env_file_keeps_every_other_line() -> None:
    text = "# mine\nTZ=Europe/London\nHOMEFRAME_IMAGE=old\nexport HOMEFRAME_IMAGE=older\n"
    out = h.set_env_line(text, "HOMEFRAME_IMAGE", REF)
    assert out == f"# mine\nTZ=Europe/London\nHOMEFRAME_IMAGE={REF}\n"
    assert h.env_value(out, "HOMEFRAME_IMAGE") == REF
    assert h.set_env_line("", "HOMEFRAME_IMAGE", "x") == "HOMEFRAME_IMAGE=x\n"
    with pytest.raises(h.Refused):
        h.set_env_line("", "HOMEFRAME_IMAGE", "x\nEVIL=1")


# --- the shared folder ----------------------------------------------------------------


def test_a_link_planted_as_the_request_is_not_followed(tmp_path: Path) -> None:
    shared = tmp_path / "updates"
    shared.mkdir()
    secret = tmp_path / "secret"
    secret.write_text("root only")
    (shared / "request.json").symlink_to(secret)
    fd = os.open(shared, os.O_RDONLY | os.O_DIRECTORY)
    try:
        with pytest.raises(h.Refused):
            h.read_nofollow(fd, "request.json", 100)
    finally:
        os.close(fd)


def test_a_link_planted_as_the_status_is_replaced_not_written_through(tmp_path: Path) -> None:
    shared = tmp_path / "updates"
    shared.mkdir()
    victim = tmp_path / "victim"
    victim.write_text("keep me")
    (shared / "status.json").symlink_to(victim)
    fd = os.open(shared, os.O_RDONLY | os.O_DIRECTORY)
    try:
        h.write_in(fd, "status.json", b"{}")
    finally:
        os.close(fd)
    assert victim.read_text() == "keep me"
    assert not (shared / "status.json").is_symlink()
    assert (shared / "status.json").read_text() == "{}"


def test_the_data_copy_keeps_links_as_links_and_restores_only_inside(tmp_path: Path) -> None:
    data = tmp_path / "data"
    (data / "sub").mkdir(parents=True)
    (data / "sub" / "a.json").write_text("1")
    outside = tmp_path / "outside"
    outside.write_text("host file")
    (data / "link").symlink_to(outside)
    archive = tmp_path / "copy.tar.gz"
    # A link out of the data folder: the copy is refused, so the update stops
    # before anything changes.
    with pytest.raises(h.Refused):
        h.copy_data(data, archive)
    assert not archive.exists() and not archive.with_name("copy.tar.gz.part").exists()
    # An archive that holds one anyway is refused whole, before anything is
    # removed: nothing lands outside and nothing is lost.
    import tarfile

    with tarfile.open(archive, "w:gz") as tar:
        tar.add(data / "sub", arcname="sub")
        tar.add(data / "link", arcname="link")
    (data / "sub" / "a.json").write_text("changed")
    with pytest.raises(h.Refused):
        h.restore_data(archive, data)
    assert outside.read_text() == "host file"
    assert (data / "sub" / "a.json").read_text() == "changed"


def test_the_data_copy_round_trips(tmp_path: Path) -> None:
    data = tmp_path / "data"
    (data / "sub").mkdir(parents=True)
    (data / "sub" / "a.json").write_text("1")
    archive = tmp_path / "copy.tar.gz"
    h.copy_data(data, archive)
    (data / "sub" / "a.json").write_text("changed")
    (data / "new").write_text("since")
    h.restore_data(archive, data)
    assert (data / "sub" / "a.json").read_text() == "1"
    assert not (data / "new").exists()


# --- an update, end to end, with fakes ---------------------------------------------------


class Fakes:
    def __init__(
        self, *, latest: str = "v0.4.1", healthy: list[str] | None = None, cosign_ok: bool = True
    ) -> None:
        self.calls: list[list[str]] = []
        self.latest = latest
        self.health = list(healthy or ["healthy"])
        self.cosign_ok = cosign_ok
        self.clock = 1_000.0

    def run(
        self,
        args: list[str],
        cwd: str | None = None,
        timeout: int = 600,
        env: dict[str, str] | None = None,
    ) -> str:
        self.calls.append(args)
        if args[:2] == ["docker", "compose"]:
            # compose.release.yml needs the folder named: nothing else sets it.
            assert env and env["HOMEFRAME_DIR"] == cwd == env["PWD"]
        if args[0] == "cosign" and not self.cosign_ok:
            raise h.Refused("cosign verify failed: no matching signatures")
        if args[:2] == ["docker", "compose"] and "ps" in args:
            return "abc123\n"
        if args[:2] == ["docker", "inspect"] and "{{.Image}}" in args:
            return "sha256:" + "c" * 64 + "\n"
        if args[:3] == ["docker", "image", "inspect"]:
            return json.dumps(["other.example/x@sha256:" + "e" * 64, RUNNING]) + "\n"
        if args[:2] == ["docker", "inspect"]:
            return (self.health.pop(0) if self.health else "healthy") + "\n"
        return ""

    def fetch(self, url: str, limit: int) -> bytes:
        if url.endswith("/releases/latest"):
            download = f"https://github.com/{REPO}/releases/download/{self.latest}"
            return json.dumps(
                {
                    "tag_name": self.latest,
                    "draft": False,
                    "prerelease": False,
                    "assets": [
                        {
                            "name": "image-digests.txt",
                            "browser_download_url": f"{download}/image-digests.txt",
                        }
                    ],
                }
            ).encode()
        if url.endswith("image-digests.txt"):
            return f"{DIGEST}  ghcr.io/some-org/homeframe\n".encode()
        raise AssertionError(url)

    def now(self) -> float:
        return self.clock

    def sleep(self, seconds: float) -> None:
        self.clock += seconds


def _helper(tmp_path: Path, fakes: Fakes) -> h.Helper:
    for name in ("updates", "state", "data", "project"):
        (tmp_path / name).mkdir(exist_ok=True)
    (tmp_path / "data" / "store.json").write_text("before")
    env = tmp_path / "project" / ".env"
    env.write_text("TZ=UTC\nHOMEFRAME_IMAGE=ghcr.io/some-org/homeframe:0.4.0\n")
    env.chmod(0o600)
    (tmp_path / "updates" / "server.json").write_text('{"version": "0.4.0"}')
    return h.Helper(
        repository=REPO,
        updates_dir=tmp_path / "updates",
        state_dir=tmp_path / "state",
        data_dir=tmp_path / "data",
        project_dir=tmp_path / "project",
        run=fakes.run,
        fetch=fakes.fetch,
        now=fakes.now,
        sleep=fakes.sleep,
    )


def _ask(tmp_path: Path, body: dict) -> None:
    (tmp_path / "updates" / "request.json").write_text(json.dumps({"id": "1" * 32, **body}))


def _status(tmp_path: Path) -> dict:
    return json.loads((tmp_path / "updates" / "status.json").read_text())


def _env(tmp_path: Path) -> str:
    return (tmp_path / "project" / ".env").read_text()


def _started_last(fakes: Fakes) -> bool:
    last_compose = [c for c in fakes.calls if c[:2] == ["docker", "compose"] and "ps" not in c]
    return last_compose[-1][-3:] == ["-d", "server", "announce"]


def test_an_update_verifies_pulls_by_digest_copies_and_switches(tmp_path: Path) -> None:
    fakes = Fakes()
    helper = _helper(tmp_path, fakes)
    _ask(tmp_path, {"action": "update", "version": "0.4.1"})
    helper.once()
    status = _status(tmp_path)
    assert status["state"] == "done", status
    programs = [c[:2] for c in fakes.calls]
    cosign = next(c for c in fakes.calls if c[0] == "cosign")
    assert cosign[2] == REF
    assert h.identity_regexp(REPO, "0.4.1") in cosign
    # Verified before anything is pulled; pulled by digest.
    assert programs.index(["cosign", "verify"]) < fakes.calls.index(["docker", "pull", REF])
    assert f"HOMEFRAME_IMAGE={REF}" in _env(tmp_path)
    assert "TZ=UTC" in _env(tmp_path)
    # .env keeps its owner's mode: it may hold secrets.
    assert (tmp_path / "project" / ".env").stat().st_mode & 0o777 == 0o600
    assert (tmp_path / "state" / "data-before-0.4.0.tar.gz").exists()
    assert status["can_roll_back"] is True
    # Recorded by digest, not by the tag in .env: a tag can move.
    assert status["previous"] == {"image": RUNNING, "version": "0.4.0"}
    assert not (tmp_path / "updates" / "request.json").exists()


def test_only_the_newest_release_is_installed(tmp_path: Path) -> None:
    fakes = Fakes(latest="v0.5.0")
    helper = _helper(tmp_path, fakes)
    _ask(tmp_path, {"action": "update", "version": "0.4.1"})
    helper.once()
    assert _status(tmp_path)["state"] == "failed"
    assert not any(c[0] == "cosign" or c[:2] == ["docker", "pull"] for c in fakes.calls)


def test_an_older_version_is_refused(tmp_path: Path) -> None:
    fakes = Fakes(latest="v0.3.9")
    helper = _helper(tmp_path, fakes)
    _ask(tmp_path, {"action": "update", "version": "0.3.9"})
    helper.once()
    assert "already as new" in _status(tmp_path)["message"]
    assert fakes.calls == []


def test_a_bad_signature_stops_before_the_pull(tmp_path: Path) -> None:
    fakes = Fakes(cosign_ok=False)
    helper = _helper(tmp_path, fakes)
    _ask(tmp_path, {"action": "update", "version": "0.4.1"})
    helper.once()
    status = _status(tmp_path)
    assert status["state"] == "failed" and "cosign" in status["message"]
    assert not any(c[:2] == ["docker", "pull"] or "stop" in c for c in fakes.calls)
    assert "ghcr.io/some-org/homeframe:0.4.0" in _env(tmp_path)


def test_a_new_version_that_does_not_start_is_put_back(tmp_path: Path) -> None:
    fakes = Fakes(healthy=["unhealthy"])
    helper = _helper(tmp_path, fakes)
    _ask(tmp_path, {"action": "update", "version": "0.4.1"})

    real_copy = h.copy_data

    def copy_then_change(data_dir: Path, archive: Path) -> None:
        real_copy(data_dir, archive)
        (data_dir / "store.json").write_text("migrated by 0.4.1")

    h.copy_data = copy_then_change
    try:
        helper.once()
    finally:
        h.copy_data = real_copy
    status = _status(tmp_path)
    assert status["state"] == "failed" and "put" in status["message"]
    assert f"HOMEFRAME_IMAGE={RUNNING}" in _env(tmp_path)
    assert (tmp_path / "data" / "store.json").read_text() == "before"
    assert status["can_roll_back"] is False
    assert _started_last(fakes)  # never left stopped


def test_a_put_back_leaves_no_second_copy(tmp_path: Path) -> None:
    # Found end to end (tools/updater-e2e): the copy taken for an update that
    # was put back stayed in the helper's volume, a second full copy of the data.
    fakes = Fakes(healthy=["unhealthy"])
    helper = _helper(tmp_path, fakes)
    _ask(tmp_path, {"action": "update", "version": "0.4.1"})
    helper.once()
    assert _status(tmp_path)["state"] == "failed"
    assert sorted(p.name for p in (tmp_path / "state").iterdir()) == []


def test_an_update_that_fails_before_its_copy_puts_no_copy_back(tmp_path: Path) -> None:
    # Fails before its own copy (here: no room for it): nothing is restored.
    fakes = Fakes()
    helper = _helper(tmp_path, fakes)
    (tmp_path / "data" / "store.json").write_text("today")

    def no_room(data_dir: Path, archive: Path) -> None:
        raise h.Refused("Not enough space for a copy of the data.")

    real_copy = h.copy_data
    h.copy_data = no_room
    try:
        _ask(tmp_path, {"action": "update", "version": "0.4.1"})
        helper.once()
    finally:
        h.copy_data = real_copy
    status = _status(tmp_path)
    assert status["state"] == "failed" and "space" in status["message"]
    assert (tmp_path / "data" / "store.json").read_text() == "today"
    assert "ghcr.io/some-org/homeframe:0.4.0" in _env(tmp_path) or RUNNING in _env(tmp_path)
    assert _started_last(fakes)


def test_a_copy_left_by_an_unfinished_put_back_is_kept_and_stops_the_update(tmp_path: Path) -> None:
    # Never restored over today's data, never thrown away: it may be the only whole copy.
    fakes = Fakes()
    helper = _helper(tmp_path, fakes)
    (tmp_path / "data" / "store.json").write_text("today")
    with tarfile.open(tmp_path / "state" / "data-before-0.4.0.tar.gz.new", "w:gz") as tar:
        stale = tmp_path / "stale.json"
        stale.write_text("last month")
        tar.add(stale, arcname="store.json")

    _ask(tmp_path, {"action": "update", "version": "0.4.1"})
    helper.once()
    status = _status(tmp_path)
    assert status["state"] == "failed" and "could not be put back" in status["message"]
    assert (tmp_path / "data" / "store.json").read_text() == "today"
    assert (tmp_path / "state" / "data-before-0.4.0.tar.gz.new").exists()
    assert not any("stop" in c for c in fakes.calls)


def test_a_data_folder_with_a_link_stops_the_update_and_starts_the_server(tmp_path: Path) -> None:
    fakes = Fakes()
    helper = _helper(tmp_path, fakes)
    (tmp_path / "data" / "evil").symlink_to("/")
    _ask(tmp_path, {"action": "update", "version": "0.4.1"})
    helper.once()
    status = _status(tmp_path)
    assert status["state"] == "failed" and "not a file" in status["message"]
    assert f"HOMEFRAME_IMAGE={REF}" not in _env(tmp_path)
    assert _started_last(fakes)


def test_roll_back_goes_only_to_what_it_replaced(tmp_path: Path) -> None:
    fakes = Fakes()
    helper = _helper(tmp_path, fakes)
    _ask(tmp_path, {"action": "rollback"})
    helper.once()
    assert "no earlier version" in _status(tmp_path)["message"]

    fakes.clock += 120
    _ask(tmp_path, {"action": "update", "version": "0.4.1"})
    helper.once()
    (tmp_path / "data" / "store.json").write_text("after")
    fakes.clock += 120
    _ask(tmp_path, {"action": "rollback"})
    helper.once()
    status = _status(tmp_path)
    assert status["state"] == "done", status
    assert f"HOMEFRAME_IMAGE={RUNNING}" in _env(tmp_path)
    assert (tmp_path / "data" / "store.json").read_text() == "before"
    assert status["can_roll_back"] is False
    # The data it replaced is kept, not thrown away.
    assert (tmp_path / "state" / "data-before-rollback.tar.gz").exists()


def test_roll_back_expires(tmp_path: Path) -> None:
    fakes = Fakes()
    helper = _helper(tmp_path, fakes)
    _ask(tmp_path, {"action": "update", "version": "0.4.1"})
    helper.once()
    assert _status(tmp_path)["can_roll_back"] is True
    fakes.clock += (h.ROLLBACK_DAYS + 1) * 86400
    _ask(tmp_path, {"action": "rollback"})
    helper.once()
    status = _status(tmp_path)
    assert status["state"] == "failed" and "days old" in status["message"]
    assert status["can_roll_back"] is False


def test_requests_too_close_together_are_refused(tmp_path: Path) -> None:
    fakes = Fakes(latest="v0.3.0")
    helper = _helper(tmp_path, fakes)
    _ask(tmp_path, {"action": "update", "version": "0.3.0"})
    helper.once()
    _ask(tmp_path, {"action": "update", "version": "0.3.0"})
    helper.once()
    assert "Too soon" in _status(tmp_path)["message"]


def test_a_folder_planted_as_the_status_does_not_stop_the_helper(tmp_path: Path) -> None:
    fakes = Fakes()
    helper = _helper(tmp_path, fakes)
    (tmp_path / "updates" / "status.json").mkdir()
    helper.once()
    assert _status(tmp_path)["state"] == "idle"


def test_an_idle_helper_keeps_saying_it_is_alive(tmp_path: Path) -> None:
    fakes = Fakes()
    helper = _helper(tmp_path, fakes)
    helper.once()
    first = _status(tmp_path)["heartbeat"]
    fakes.clock += 30
    helper.once()
    assert _status(tmp_path)["heartbeat"] == first + 30
    assert _status(tmp_path)["repository"] == REPO
