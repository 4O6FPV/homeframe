"""go2rtc's RTSP login on the Frigate connection: the URL the server's own
RTSP reads use, and the store that keeps the login (FR-SEC-3)."""

from __future__ import annotations

import json

import pytest

from homeframe.frigate.client import FrigateClient, mask_rtsp_url
from homeframe.frigate.config import (
    FRIGATE_RECORD_ID,
    FrigateConfigStore,
    FrigateConnection,
    RtspAuthError,
)
from homeframe.storage.json_store import JsonStore
from homeframe.storage.secrets import SecretStore

PASSWORD = "p@ss:w/rd #1%"  # noqa: S105 - a test value, with every awkward char


@pytest.fixture
def store(tmp_path) -> FrigateConfigStore:
    secrets = SecretStore(tmp_path / "secrets.enc", tmp_path / "secret.key")
    collection = JsonStore(tmp_path / "store").collection("config", current_version=1)
    frigate = FrigateConfigStore(collection, secrets)
    frigate.save("http://frigate.example:5000")
    return frigate


# --- the URL ----------------------------------------------------------------


def test_no_login_is_a_bare_url(store) -> None:
    assert FrigateClient(store)._restream_url("door") == "rtsp://frigate.example:8554/door"


def test_a_login_is_in_the_url_percent_encoded(store) -> None:
    store.set_rtsp_auth("vi ew@er", PASSWORD)
    url = FrigateClient(store)._restream_url("door")
    assert url == "rtsp://vi%20ew%40er:p%40ss%3Aw%2Frd%20%231%25@frigate.example:8554/door"


def test_a_cleared_login_leaves_the_url_bare(store) -> None:
    store.set_rtsp_auth("viewer", PASSWORD)
    store.set_rtsp_auth("", "")
    assert FrigateClient(store)._restream_url("door") == "rtsp://frigate.example:8554/door"


def test_a_config_without_rtsp_logins_still_builds_a_url() -> None:
    """The minimal stand-ins other tests hand the client have no RTSP login."""

    class Minimal:
        def get(self):
            return FrigateConnection(base_url="http://[fd00::5]:5000")

        def credentials(self):
            return None

    assert FrigateClient(Minimal())._restream_url("door") == "rtsp://[fd00::5]:8554/door"


def test_the_mask_never_shows_the_login(store) -> None:
    store.set_rtsp_auth("viewer", PASSWORD)
    masked = mask_rtsp_url(FrigateClient(store)._restream_url("door"))
    assert masked == "rtsp://***@frigate.example:8554/door"
    assert mask_rtsp_url("rtsp://frigate.example:8554/door") == "rtsp://frigate.example:8554/door"
    assert mask_rtsp_url(None) is None


# --- the store --------------------------------------------------------------


def test_the_login_is_in_the_secret_store_not_the_record(store, tmp_path) -> None:
    store.set_rtsp_auth("viewer", PASSWORD)
    assert store.rtsp_credentials() == ("viewer", PASSWORD)
    record = store._col.get(FRIGATE_RECORD_ID)
    assert PASSWORD not in json.dumps(record) and "viewer" not in json.dumps(record)
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert PASSWORD.encode() not in path.read_bytes(), f"leak in {path}"


def test_the_public_answer_has_the_username_never_the_password(store) -> None:
    assert store.to_public()["rtsp_auth"] is False
    assert store.to_public()["rtsp_username"] is None
    store.set_rtsp_auth("viewer", PASSWORD)
    public = store.to_public()
    assert public["rtsp_auth"] is True and public["rtsp_username"] == "viewer"
    assert PASSWORD not in json.dumps(public)


def test_nothing_given_keeps_it_and_a_username_alone_keeps_the_password(store) -> None:
    store.set_rtsp_auth("viewer", PASSWORD)
    store.save("http://frigate.example:5000", verified=True)
    assert store.rtsp_credentials() == ("viewer", PASSWORD)
    store.set_rtsp_auth("watcher", "")
    assert store.rtsp_credentials() == ("watcher", PASSWORD)


def test_half_a_new_login_is_refused_without_repeating_it(store) -> None:
    with pytest.raises(RtspAuthError) as refused:
        store.set_rtsp_auth("", PASSWORD)
    assert PASSWORD not in str(refused.value)
    with pytest.raises(RtspAuthError):
        store.set_rtsp_auth("viewer", "")  # no password stored to keep
    assert store.rtsp_credentials() is None


def test_forgetting_frigate_forgets_the_login(store) -> None:
    store.set_rtsp_auth("viewer", PASSWORD)
    store.clear()
    assert store.rtsp_credentials() is None
