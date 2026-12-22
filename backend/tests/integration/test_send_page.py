""""Send to a screen" (`/send`, api/send.py): a phone's page with no app.
Signed out it sends the person to sign in and brings back what was shared;
signed in it is the runtime's shell with its own manifest, which Android's
share sheet reads (pages/send-manifest.json). And the YouTube routes it calls
take what a share sends: a playlist, a YouTube Music link, a link in words."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from homeframe.api.pages import PAGES_DIR
from homeframe.core.logging import configure_logging
from homeframe.core.settings import Settings
from tests.conftest import AdminClient, without_session
from tests.integration.test_wallwatch_api import VIDEO, as_panel, kitchen, patch, screen  # noqa: F401
from tests.integration.test_youtube_api import turn_on

LIST = "PLrAXtmErZgOeiKm4sgNOknGvNjby9efdf"
SHELL = (
    '<!doctype html>\n<html lang="en"><head><link rel="icon" href="data:," />'
    "<title>Dashboard</title></head><body><main id=\"hd-root\"></main>"
    '<script type="module" src="./assets/runtime-abc.js"></script></body></html>'
)


@pytest.fixture
def settings(tmp_path: Path) -> Settings:
    """A shell of its own: never the real built bundle (test_build_id.py)."""
    runtime = tmp_path / "runtime"
    runtime.mkdir()
    (runtime / "index.html").write_text(SHELL, encoding="utf-8")
    s = Settings(data_dir=tmp_path, runtime_dir=runtime)
    configure_logging(s)
    return s


def test_signed_out_it_asks_for_a_sign_in_and_keeps_the_share(admin_client: AdminClient) -> None:
    with without_session(admin_client) as raw:
        answer = raw.get("/send", params={"text": f"Look https://youtu.be/{VIDEO}", "other": "x"},
                         follow_redirects=False)
    assert answer.status_code == 307
    where = urlsplit(answer.headers["location"])
    assert where.path == "/login"
    back = parse_qs(where.query)["next"][0]
    assert back.startswith("/send?")
    assert parse_qs(urlsplit(back).query) == {"text": [f"Look https://youtu.be/{VIDEO}"]}


def test_signed_in_it_is_the_runtime_with_its_own_manifest(admin_client: AdminClient) -> None:
    page = admin_client.get("/send", params={"url": f"https://youtu.be/{VIDEO}"})
    assert page.status_code == 200, page.text
    assert '"surface": "send"' in page.text
    assert "/pages/send-manifest.json" in page.text and "/pages/manifest.json" not in page.text
    assert page.headers["cache-control"] == "no-store"
    manifest = json.loads((PAGES_DIR / "send-manifest.json").read_text(encoding="utf-8"))
    assert manifest["display"] == "standalone"
    assert manifest["share_target"] == {
        "action": "../send", "method": "GET",
        "params": {"title": "title", "text": "text", "url": "url"}}
    served = admin_client.get("/pages/send-manifest.json")
    assert served.status_code == 200


def test_a_phone_sends_a_playlist_or_a_shared_link_to_a_screen(
    admin_client: AdminClient, kitchen: str  # noqa: F811
) -> None:
    turn_on(admin_client)
    phone = screen(admin_client, "phone")
    got: list[dict] = []
    admin_client.raw.app.state.ctx.directives.subscribe("kitchen", got.append)
    with without_session(admin_client) as raw:
        for url in (f"https://www.youtube.com/playlist?list={LIST}",
                    f"Watch this! https://music.youtube.com/watch?v={VIDEO}&si=x",
                    f"https://www.youtube.com/watch?v={VIDEO}&list={LIST}"):
            sent = raw.post("/api/media/youtube/play", headers=as_panel(raw, phone),
                            json={"url": url, "screen": "kitchen"})
            assert sent.status_code == 200, sent.text
    assert [d["item"] for d in got] == [
        {"kind": "youtube", "list_id": LIST, "start_s": 0},
        {"kind": "youtube", "video_id": VIDEO, "start_s": 0},
        {"kind": "youtube", "video_id": VIDEO, "list_id": LIST, "start_s": 0},
    ]
    recent = admin_client.get("/api/media/youtube").json()["recent"]
    assert [row.get("video_id") or row.get("list_id") for row in recent] == [VIDEO, LIST]


def test_youtube_music_routes_say_when_music_assistant_has_none(admin_client: AdminClient) -> None:
    assert admin_client.get("/api/music/youtube").json() == {"available": False}
    refused = admin_client.get("/api/music/youtube/search", params={"q": "song"})
    assert refused.status_code == 409
    assert refused.json()["detail"]["code"] == "no_youtube_music"
    refused = admin_client.get("/api/music/youtube/link", params={"text": "hello"})
    assert refused.status_code == 422
    assert refused.json()["detail"]["code"] == "not_youtube"


def test_the_apps_token_in_the_address_becomes_a_cookie(
    admin_client: AdminClient, kitchen: str  # noqa: F811
) -> None:
    with without_session(admin_client) as raw:
        answer = raw.get("/send", params={"token": kitchen, "text": f"https://youtu.be/{VIDEO}"},
                         follow_redirects=False)
        assert answer.status_code == 303
        assert answer.headers["location"] == f"/send?text=https%3A%2F%2Fyoutu.be%2F{VIDEO}"
        assert "token" not in answer.headers["location"]
        assert "set-cookie" in answer.headers
