"""The Homeframe app updating itself from the server (#111, panels/app_update.py).

Pinned:

- an APK's version is read from its own manifest (binary XML), by name or by
  the attribute's resource id;
- the app, with its device key, is told the store's newest tablet build (its
  version, size and SHA-256) and downloads exactly those bytes; a TV build in
  the store is never offered, a device that is not the tablet app has no
  build, and an app from Google Play is told Play updates it;
- the first-install download needs no key on the house's own network, and a
  sign-in from outside it.
"""

from __future__ import annotations

import hashlib
import io
import os
import struct
import zipfile
from pathlib import Path

import pytest

from homeframe.api import app_update as app_update_api
from homeframe.panels import android, app_update
from homeframe.tv import apk_info
from tests.conftest import AdminClient, without_session

TABLET = "app.homeframe.tablet"
ANDROID_NS = "http://schemas.android.com/apk/res/android"


def _pool(strings: list[str]) -> bytes:
    pool = b""
    offsets = []
    for s in strings:
        offsets.append(len(pool))
        raw = s.encode()
        pool += bytes([len(s), len(raw)]) + raw + b"\x00"
    pool += b"\x00" * (-len(pool) % 4)
    header = 28
    start = header + 4 * len(strings)
    return (
        struct.pack(
            "<HHIIIIII", 0x0001, header, start + len(pool), len(strings), 0, 0x100, start, 0
        )
        + b"".join(struct.pack("<I", o) for o in offsets)
        + pool
    )


def _manifest(package: str, code: int, name: str, *, named: bool = True) -> bytes:
    """<manifest package=… android:versionCode=… android:versionName=…>, as aapt2
    writes it: the android attributes first in the pool, matched to the resource
    map; `named=False` leaves their names empty, as a shrunk manifest may."""
    strings = [
        "versionCode" if named else "",
        "versionName" if named else "",
        "manifest",
        package,
        "package",
        ANDROID_NS,
        name,
    ]
    resmap = struct.pack("<HHI", 0x0180, 8, 8 + 8) + struct.pack("<II", 0x0101021B, 0x0101021C)
    attrs = [
        struct.pack("<IIIHBBI", 5, 0, 0xFFFFFFFF, 8, 0, 0x10, code),
        struct.pack("<IIIHBBI", 5, 1, 6, 8, 0, 0x03, 6),
        struct.pack("<IIIHBBI", 0xFFFFFFFF, 4, 3, 8, 0, 0x03, 3),
    ]
    body = struct.pack("<IIHHHHHH", 0xFFFFFFFF, 2, 20, 20, len(attrs), 0, 0, 0) + b"".join(attrs)
    element = struct.pack("<HHIII", 0x0102, 16, 16 + len(body), 1, 0xFFFFFFFF) + body
    chunks = _pool(strings) + resmap + element
    return struct.pack("<HHI", 0x0003, 8, 8 + len(chunks)) + chunks


def _apk(
    path: Path, package: str = TABLET, code: int = 1_000_170_009, name: str = "0.17.0"
) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("AndroidManifest.xml", _manifest(package, code, name))
        zf.writestr("classes.dex", os.urandom(256))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(buf.getvalue())
    return buf.getvalue()


@pytest.fixture(autouse=True)
def store(tmp_path, monkeypatch) -> Path:
    monkeypatch.setenv("HOMEFRAME_TABLET_DATA", str(tmp_path / "tablet"))
    monkeypatch.setenv("HOMEFRAME_TABLET_APK_DIR", str(tmp_path / "no-bundle"))
    app_update._read.clear()
    return Path(android.apk_dir())


def _app(admin: AdminClient, panel_id: str = "sams-pixel", **report) -> str:
    """A panel that is the Homeframe tablet app, and its device key."""
    made = admin.post("/api/panels", json={"id": panel_id, "name": "Sam's Pixel"})
    assert made.status_code == 201
    token = admin.post(f"/api/panels/{panel_id}/token").json()["token"]
    with without_session(admin) as anon:
        said = anon.post(
            "/api/agent/report",
            json={"platform": "android", "screen_state": "on", **report},
            headers={"X-Panel-Token": token},
        )
    assert said.status_code == 200, said.text
    return token


# --- reading the version --------------------------------------------------------------


@pytest.mark.parametrize("named", [True, False])
def test_an_apks_version_is_read_from_its_manifest(named: bool) -> None:
    found = apk_info.manifest_info(_manifest(TABLET, 1_000_170_009, "0.17.0", named=named))
    assert found == {"package": TABLET, "version_code": 1_000_170_009, "version_name": "0.17.0"}
    assert apk_info.manifest_package(_manifest(TABLET, 1, "x")) == TABLET


def test_a_damaged_apk_has_no_version(tmp_path) -> None:
    bad = tmp_path / "bad.apk"
    bad.write_bytes(b"PK\x03\x04 not really")
    assert apk_info.info(str(bad)) is None


# --- the app asks ---------------------------------------------------------------------


def test_the_app_is_offered_the_newest_tablet_build_and_downloads_it(
    admin_client: AdminClient, store: Path
) -> None:
    token = _app(admin_client)
    old = store / "homeframe-tablet-20261101-000000.apk"
    _apk(old, code=1_000_160_009, name="0.16.0")
    os.utime(old, (1_700_000_000, 1_700_000_000))
    data = _apk(store / "homeframe-tablet-20261203-000000.apk")

    with without_session(admin_client) as anon:
        offer = anon.get("/api/agent/app-update", headers={"X-Panel-Token": token})
        assert offer.status_code == 200, offer.text
        build = offer.json()["build"]
        assert build == {
            "package": TABLET,
            "version_code": 1_000_170_009,
            "version_name": "0.17.0",
            "size": len(data),
            "sha256": hashlib.sha256(data).hexdigest(),
            "download": "/api/agent/app-update/apk",
        }
        got = anon.get(build["download"], headers={"X-Panel-Token": token})
    assert got.status_code == 200
    assert got.content == data
    assert got.headers["content-type"] == "application/vnd.android.package-archive"
    assert got.headers["x-content-sha256"] == build["sha256"]
    assert "store" not in offer.text and "tablet/apk" not in offer.text, "never the store's path"

    # The admin sees the same version on the store.
    listed = admin_client.get("/api/panels/android/apk").json()
    assert listed["newest_build"]["version_name"] == "0.17.0"


def _get(admin: AdminClient, path: str, token: str | None = None):
    with without_session(admin) as anon:
        return anon.get(path, headers={"X-Panel-Token": token} if token else {})


CHECK, APK = "/api/agent/app-update", "/api/agent/app-update/apk"


def test_nothing_is_offered_without_a_tablet_build(admin_client: AdminClient, store: Path) -> None:
    token = _app(admin_client)
    assert _get(admin_client, CHECK, token).json()["build"] is None
    assert _get(admin_client, APK, token).status_code == 404
    # A TV build uploaded to the tablet's store is not the tablet app.
    _apk(store / "homeframe-tablet-20261203-000000.apk", package="app.homeframe.tv")
    assert _get(admin_client, CHECK, token).json()["build"] is None
    assert admin_client.get("/api/panels/android/apk").json()["newest_build"] is None


def test_only_the_tablet_app_with_its_key_is_answered(
    admin_client: AdminClient, store: Path
) -> None:
    _apk(store / "homeframe-tablet-20261203-000000.apk")
    assert _get(admin_client, CHECK).status_code == 401
    assert _get(admin_client, APK, "nope").status_code == 401
    # A Pi (no platform in its report) has no app build.
    assert admin_client.post("/api/panels", json={"id": "desk", "name": "Desk"}).status_code == 201
    pi = admin_client.post("/api/panels/desk/token").json()["token"]
    assert _get(admin_client, CHECK, pi).status_code == 404
    assert _get(admin_client, APK, pi).status_code == 404


def test_an_app_from_google_play_is_updated_by_play(admin_client: AdminClient, store: Path) -> None:
    _apk(store / "homeframe-tablet-20261203-000000.apk")
    token = _app(admin_client, distribution="play")
    said = _get(admin_client, CHECK, token)
    assert said.status_code == 409 and "Google Play" in said.json()["detail"]
    assert _get(admin_client, APK, token).status_code == 409


def test_an_app_from_the_amazon_appstore_is_updated_by_the_appstore(
    admin_client: AdminClient, store: Path
) -> None:
    """#91: Amazon signs it with its own key, so the server's build could not install over it."""
    _apk(store / "homeframe-tablet-20261203-000000.apk")
    token = _app(admin_client, distribution="amazon")
    said = _get(admin_client, CHECK, token)
    assert said.status_code == 409 and "the Amazon Appstore" in said.json()["detail"]
    assert _get(admin_client, APK, token).status_code == 409


# --- the first install ----------------------------------------------------------------


def test_the_first_install_downloads_on_the_home_network(
    admin_client: AdminClient, store: Path, monkeypatch
) -> None:
    with without_session(admin_client) as anon:
        assert anon.get("/app/homeframe.apk").status_code == 404, "nothing uploaded yet"
    data = _apk(store / "homeframe-tablet-20261203-000000.apk")
    with without_session(admin_client) as anon:
        got = anon.get("/app/homeframe.apk")
    assert got.status_code == 200 and got.content == data
    assert 'filename="homeframe-0.17.0.apk"' in got.headers["content-disposition"]

    # From outside the house: only to someone signed in.
    monkeypatch.setattr(app_update_api, "classify_network", lambda ip, networks: "remote")
    with without_session(admin_client) as anon:
        refused = anon.get("/app/homeframe.apk")
    assert refused.status_code == 403 and "home network" in refused.json()["detail"]
    assert admin_client.get("/app/homeframe.apk").content == data
