"""The community gallery in the admin (api/gallery.py), and sharing a theme as
a file (api/packages.py), which the gallery's themes install through.

The gallery is a stand-in served by httpx's MockTransport: the server asks for
`index.json`, a picture and a package, and nothing else; these tests check what
it asks, what it sends, and that a file the list does not vouch for is never
opened.
"""

from __future__ import annotations

import hashlib
import io
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from PIL import Image

from tests.conftest import AdminClient

BASE = "https://gallery.example.test/homeframe/gallery/"
CATALOG = Path(__file__).resolve().parents[2] / "homeframe" / "themes" / "catalog"


def _board() -> dict[str, Any]:
    return {
        "kind": "homeframe-board",
        "version": 1,
        "id": "counter-mornings",
        "name": "Counter mornings",
        "description": "Timers first, then the lights.",
        "author": "a-neighbor",
        "license": "CC0-1.0",
        "release": "1.0.0",
        "min_homeframe": "0.1.0",
        "device_classes": ["tablet"],
        "roles": {
            "timer": {"describe": "A timer in the room", "optional": True},
            "lights": {"describe": "The room's lights", "optional": False},
        },
        "layout": {
            "tiles": [{"widget": "timer", "bind": "timer"}, {"widget": "lights", "bind": "lights"}],
            "scenes": ["cooking"],
            "settings": {"rest": "photo"},
            "night_states": [],
        },
        "previews": [],
    }


def _theme() -> dict[str, Any]:
    doc = json.loads((CATALOG / "linen.json").read_text())
    doc.update(
        {"id": "linen-dusk", "name": "Linen dusk", "license": "CC0-1.0", "min_homeframe": "0.1.0"}
    )
    return doc


def _png() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (1200, 750), (230, 220, 200)).save(out, "PNG")
    return out.getvalue()


def _entry(entry_id: str, kind: str, blob: bytes, **over: Any) -> dict[str, Any]:
    out = {
        "id": entry_id,
        "kind": kind,
        "title": "Counter mornings" if kind == "board" else "Linen dusk",
        "author": "a-neighbor",
        "description": "Made for the gallery.",
        "devices": ["tablet"],
        "requires": ["home_assistant"] if kind == "board" else [],
        "license": "CC0-1.0",
        "package": {
            "path": f"{entry_id}/{entry_id}.homeframe",
            "sha256": hashlib.sha256(blob).hexdigest(),
            "size": len(blob),
        },
        "preview": {
            "path": f"{entry_id}/preview.png",
            "width": 1200,
            "height": 750,
            "alt": "A board.",
        },
        "demo": {"device": "tablet", "room": "kitchen"},
        "based_on": "linen" if kind == "theme" else None,
    }
    out.update(over)
    return out


class Stand:
    """The published gallery: what it serves, and every request it saw."""

    def __init__(self) -> None:
        self.board = json.dumps(_board(), indent=2).encode()
        self.theme = json.dumps(_theme(), indent=2).encode()
        self.files: dict[str, bytes] = {
            "counter-mornings/counter-mornings.homeframe": self.board,
            "counter-mornings/preview.png": _png(),
            "linen-dusk/linen-dusk.homeframe": self.theme,
            "linen-dusk/preview.png": _png(),
        }
        self.index: dict[str, Any] = {
            "format": "homeframe-gallery-index/v1",
            "entries": [
                _entry("counter-mornings", "board", self.board),
                _entry("linen-dusk", "theme", self.theme),
            ],
        }
        self.seen: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        path = request.url.path.removeprefix("/homeframe/gallery/")
        if path == "index.json":
            return httpx.Response(200, json=self.index)
        if path in self.files:
            return httpx.Response(200, content=self.files[path])
        return httpx.Response(404)


@pytest.fixture
def stand(admin_client: AdminClient, monkeypatch: pytest.MonkeyPatch) -> Stand:
    monkeypatch.setenv("HOMEFRAME_GALLERY_URL", BASE)
    served = Stand()
    admin_client.raw.app.state.gallery_transport = httpx.MockTransport(served)
    # A new install starts with only the core on; the gallery is switched on.
    on = admin_client.put("/api/features/community_gallery", json={"enabled": True})
    assert on.status_code == 200, on.text
    return served


def test_a_new_install_has_the_gallery_off(
    admin_client: AdminClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOMEFRAME_GALLERY_URL", BASE)
    assert admin_client.get("/api/gallery").status_code == 403


def _stage(client: AdminClient, entry_id: str) -> Any:
    return client.post(f"/api/gallery/{entry_id}/stage", json={})


# --- browsing ------------------------------------------------------------------------


def test_the_gallery_lists_its_entries_with_demo_links(
    admin_client: AdminClient, stand: Stand
) -> None:
    out = admin_client.get("/api/gallery")
    assert out.status_code == 200, out.text
    body = out.json()
    assert body["source"] == "gallery.example.test"
    board, theme = body["entries"]
    assert board["id"] == "counter-mornings" and board["installed"] is False
    assert board["requires"] == [{"id": "home_assistant", "name": "Home Assistant"}]
    assert board["demo"] == (
        "https://gallery.example.test/homeframe/demo/"
        "?device=tablet&room=kitchen&gallery=counter-mornings"
    )
    assert board["preview"] == "/api/gallery/counter-mornings/preview"
    assert theme["based_on_name"] == "Linen"


def test_the_server_asks_with_nothing_that_identifies_the_house(
    admin_client: AdminClient, stand: Stand
) -> None:
    admin_client.get("/api/gallery")
    admin_client.get("/api/gallery/counter-mornings/preview")
    assert [r.url.path for r in stand.seen] == [
        "/homeframe/gallery/index.json",
        "/homeframe/gallery/counter-mornings/preview.png",
    ]
    for request in stand.seen:
        assert request.url.query == b""
        assert request.headers["user-agent"] == "Homeframe-gallery"
        assert "cookie" not in request.headers
        assert "referer" not in request.headers
        assert "authorization" not in request.headers


def test_the_list_is_read_once_in_a_while(admin_client: AdminClient, stand: Stand) -> None:
    admin_client.get("/api/gallery")
    admin_client.get("/api/gallery")
    assert [r.url.path for r in stand.seen].count("/homeframe/gallery/index.json") == 1
    admin_client.get("/api/gallery", params={"fresh": "true"})
    assert [r.url.path for r in stand.seen].count("/homeframe/gallery/index.json") == 2


def test_a_preview_is_reencoded_here(admin_client: AdminClient, stand: Stand) -> None:
    out = admin_client.get("/api/gallery/counter-mornings/preview")
    assert out.status_code == 200
    assert out.headers["content-type"] == "image/webp"
    assert out.content[:4] == b"RIFF"


def test_switched_off_the_server_never_asks(admin_client: AdminClient, stand: Stand) -> None:
    off = admin_client.put("/api/features/community_gallery", json={"enabled": False})
    assert off.status_code == 200, off.text
    out = admin_client.get("/api/gallery")
    assert out.status_code == 403
    assert "Turn it on under Features" in out.json()["detail"]
    assert _stage(admin_client, "counter-mornings").status_code == 403
    assert stand.seen == []


def test_an_unreachable_gallery_is_said_in_words(
    admin_client: AdminClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("HOMEFRAME_GALLERY_URL", BASE)
    admin_client.put("/api/features/community_gallery", json={"enabled": True})

    def down(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    admin_client.raw.app.state.gallery_transport = httpx.MockTransport(down)
    out = admin_client.get("/api/gallery")
    assert out.status_code == 502
    assert out.json()["detail"].startswith("Couldn't reach the gallery")


def test_a_copy_without_a_gallery_address_says_so(
    admin_client: AdminClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from homeframe.api import gallery as gallery_api

    monkeypatch.delenv("HOMEFRAME_GALLERY_URL", raising=False)
    monkeypatch.delenv("HADASH_GALLERY_URL", raising=False)
    # A copy before set-owner has run. Spelled in parts so set-owner, which
    # fills the real DEFAULT_URL at publish, leaves this test's value alone.
    monkeypatch.setattr(gallery_api, "DEFAULT_URL",
                        "https://" + "replace_" + "owner.github.io/" + "REPLACE_" + "REPO/gallery/")
    admin_client.put("/api/features/community_gallery", json={"enabled": True})
    out = admin_client.get("/api/gallery")
    assert out.status_code == 503
    assert "no gallery address" in out.json()["detail"]


def test_a_list_that_is_not_an_index_is_refused(admin_client: AdminClient, stand: Stand) -> None:
    stand.index = {"format": "something-else"}
    out = admin_client.get("/api/gallery")
    assert out.status_code == 502
    assert "isn't one this Homeframe can read" in out.json()["detail"]


def test_the_index_cannot_send_the_server_elsewhere(
    admin_client: AdminClient, stand: Stand
) -> None:
    evil = _entry("counter-mornings", "board", stand.board)
    evil["package"]["path"] = "../../../admin/secrets.json"
    stand.index["entries"] = [evil]
    assert admin_client.get("/api/gallery").json()["entries"] == []
    assert _stage(admin_client, "counter-mornings").status_code == 404


# --- installing ----------------------------------------------------------------------


def test_a_board_from_the_gallery_goes_through_the_usual_review(
    admin_client: AdminClient, stand: Stand
) -> None:
    staged = _stage(admin_client, "counter-mornings")
    assert staged.status_code == 200, staged.text
    summary = staged.json()["summary"]
    assert summary["kind"] == "board"
    assert summary["source"] == "gallery"
    assert summary["gallery"]["id"] == "counter-mornings"
    assert summary["privacy"]["never"]
    token = staged.json()["token"]
    dry = admin_client.post(f"/api/packages/staged/{token}/install", json={"dry_run": True})
    assert dry.json()["changes"][0] == "Adds the template “Counter mornings”."
    out = admin_client.post(f"/api/packages/staged/{token}/install", json={})
    assert out.status_code == 200, out.text
    listed = {t["id"]: t for t in admin_client.get("/api/packages/templates").json()["templates"]}
    assert listed["counter-mornings"]["origin"]["source"] == "gallery"
    assert listed["counter-mornings"]["origin"]["entry"] == "counter-mornings"
    entries = admin_client.get("/api/gallery").json()["entries"]
    assert entries[0]["installed"] is True
    sentences = [i["sentence"] for i in admin_client.get("/api/activity").json()["items"]]
    assert "Admin added the template “Counter mornings” from the community gallery." in sentences


def test_a_file_the_list_does_not_vouch_for_is_never_opened(
    admin_client: AdminClient, stand: Stand
) -> None:
    stand.files["counter-mornings/counter-mornings.homeframe"] = stand.board.replace(
        b"Counter mornings", b"Counter evenings"
    )
    out = _stage(admin_client, "counter-mornings")
    assert out.status_code == 409
    assert "doesn't match the gallery's list" in out.json()["detail"]


def test_a_file_that_is_not_what_the_list_says_is_refused(
    admin_client: AdminClient, stand: Stand
) -> None:
    stand.index["entries"][0] = _entry("counter-mornings", "theme", stand.board)
    out = _stage(admin_client, "counter-mornings")
    assert out.status_code == 422
    assert "isn't what the gallery says" in out.json()["detail"]


def test_a_hostile_file_is_refused_by_the_importers_reader(
    admin_client: AdminClient, stand: Stand
) -> None:
    hostile = json.dumps({**_board(), "name": "<script>x</script>"}).encode()
    stand.files["counter-mornings/counter-mornings.homeframe"] = hostile
    stand.index["entries"][0] = _entry("counter-mornings", "board", hostile)
    out = _stage(admin_client, "counter-mornings")
    assert out.status_code == 422
    assert "markup" in out.json()["detail"]


def test_a_theme_from_the_gallery_installs_beside_the_others(
    admin_client: AdminClient, stand: Stand
) -> None:
    staged = _stage(admin_client, "linen-dusk").json()
    summary = staged["summary"]
    assert summary["kind"] == "theme"
    assert summary["contrast"]["ok"] is True
    assert set(summary["swatch"]) == {"day", "evening", "night", "resting"}
    assert summary["conflict"] is None
    token = staged["token"]
    # A theme has no room and no tiles.
    assert (
        admin_client.post(f"/api/packages/staged/{token}/bindings", json={"room": "x"}).status_code
        == 422
    )
    dry = admin_client.post(f"/api/packages/staged/{token}/install", json={"dry_run": True}).json()
    assert dry["changes"][0] == "Adds the theme “Linen dusk”."
    out = admin_client.post(f"/api/packages/staged/{token}/install", json={})
    assert out.status_code == 200, out.text
    assert out.json()["theme"] == {"id": "linen-dusk", "name": "Linen dusk"}
    described = admin_client.get("/api/themes/linen-dusk").json()
    assert described["shipped"] is False
    assert described["origin"]["source"] == "gallery"
    assert described["origin"]["entry"] == "linen-dusk"
    # Worn by nothing until someone chooses it.
    assert admin_client.get("/api/themes").json()["assignments"]["house"] != "linen-dusk"
    sentences = [i["sentence"] for i in admin_client.get("/api/activity").json()["items"]]
    assert "Admin added the theme “Linen dusk” from the community gallery." in sentences


def test_the_same_theme_twice_asks_keep_both_or_replace(
    admin_client: AdminClient, stand: Stand
) -> None:
    first = _stage(admin_client, "linen-dusk").json()["token"]
    admin_client.post(f"/api/packages/staged/{first}/install", json={})
    staged = _stage(admin_client, "linen-dusk").json()
    assert staged["summary"]["conflict"] == {
        "id": "linen-dusk",
        "name": "Linen dusk",
        "builtin": False,
    }
    token = staged["token"]
    assert admin_client.post(f"/api/packages/staged/{token}/install", json={}).status_code == 409
    both = admin_client.post(
        f"/api/packages/staged/{token}/install", json={"on_conflict": "keep_both"}
    ).json()
    assert both["theme"] == {"id": "linen-dusk-2", "name": "Linen dusk (2)"}
    token = _stage(admin_client, "linen-dusk").json()["token"]
    replaced = admin_client.post(
        f"/api/packages/staged/{token}/install", json={"on_conflict": "replace"}
    )
    assert replaced.status_code == 200, replaced.text
    items = admin_client.get("/api/activity").json()["items"]
    assert any(i["sentence"].startswith("Admin replaced the theme") for i in items)


def test_a_shipped_theme_is_never_replaced(admin_client: AdminClient) -> None:
    shipped = json.loads((CATALOG / "linen.json").read_text()) | {"min_homeframe": "0.1.0"}
    staged = admin_client.post(
        "/api/packages/inspect",
        params={"name": "linen.homeframe"},
        content=json.dumps(shipped).encode(),
        headers={"Content-Type": "application/octet-stream"},
    ).json()
    assert staged["summary"]["conflict"] == {"id": "linen", "name": "Linen", "builtin": True}
    token = staged["token"]
    assert (
        admin_client.post(
            f"/api/packages/staged/{token}/install", json={"on_conflict": "replace"}
        ).status_code
        == 409
    )
    kept = admin_client.post(
        f"/api/packages/staged/{token}/install", json={"on_conflict": "keep_both"}
    ).json()
    assert kept["theme"]["id"] == "linen-2"
    assert admin_client.get("/api/themes/linen").json()["shipped"] is True


# --- sharing a theme ------------------------------------------------------------------


def test_a_custom_theme_shares_as_a_file_another_homeframe_reads(
    admin_client: AdminClient,
) -> None:
    fork = admin_client.post("/api/themes/linen/fork", json={"name": "Our linen"}).json()
    theme_id = fork["theme"]["id"]
    out = admin_client.post(
        "/api/packages/export",
        json={
            "theme": theme_id,
            "name": "Linen dusk",
            "author": "a-neighbor",
            "license": "CC0-1.0",
        },
    )
    assert out.status_code == 200, out.text
    body = out.json()
    assert body["file_name"] == "linen-dusk.homeframe"
    doc = body["document"]
    assert doc["kind"] == "homeframe-theme"
    assert doc["min_homeframe"] == "0.1.0"
    assert doc["license"] == "CC0-1.0"
    assert "$schema" not in doc
    assert body["privacy"]["never"]
    again = admin_client.post(
        "/api/packages/inspect",
        params={"name": body["file_name"]},
        content=json.dumps(doc).encode(),
        headers={"Content-Type": "application/octet-stream"},
    )
    assert again.status_code == 200, again.text
    assert again.json()["summary"]["name"] == "Linen dusk"


def test_a_theme_shared_with_markup_in_its_name_is_refused(admin_client: AdminClient) -> None:
    out = admin_client.post("/api/packages/export", json={"theme": "linen", "name": "<i>Linen</i>"})
    assert out.status_code == 422
    assert "markup" in out.json()["detail"]


def test_a_redirect_is_not_followed(admin_client: AdminClient, stand: Stand) -> None:
    def moved(request: httpx.Request) -> httpx.Response:
        stand.seen.append(request)
        return httpx.Response(302, headers={"Location": "http://169.254.169.254/latest/"})

    admin_client.raw.app.state.gallery_transport = httpx.MockTransport(moved)
    admin_client.raw.app.state.gallery = None
    assert admin_client.get("/api/gallery").status_code == 502
    assert [r.url.host for r in stand.seen] == ["gallery.example.test"]


@pytest.mark.parametrize("declared", [True, False])
def test_an_oversized_answer_is_cut_off(
    admin_client: AdminClient, stand: Stand, declared: bool
) -> None:
    big = b"{" + b" " * (600 * 1024) + b"}"

    async def chunks() -> Any:
        for at in range(0, len(big), 65536):
            yield big[at : at + 65536]

    def huge(request: httpx.Request) -> httpx.Response:
        if declared:
            return httpx.Response(200, content=big)
        # No Content-Length: the size is only known as it streams.
        return httpx.Response(200, content=chunks())

    admin_client.raw.app.state.gallery_transport = httpx.MockTransport(huge)
    admin_client.raw.app.state.gallery = None
    out = admin_client.get("/api/gallery")
    assert out.status_code == 502
    assert "more than it should" in out.json()["detail"]


def test_an_address_outside_the_gallery_is_refused() -> None:
    from homeframe.api.gallery import Gallery, GalleryUnavailable

    gallery = Gallery(BASE)
    assert gallery.url("kitchen/kitchen.homeframe") == BASE + "kitchen/kitchen.homeframe"
    for escape in ("//evil.example.test/x", "https://evil.example.test/", "../../admin/secret"):
        with pytest.raises(GalleryUnavailable):
            gallery.url(escape)


def test_replacing_a_theme_keeps_the_old_one_in_activity(
    admin_client: AdminClient, stand: Stand
) -> None:
    first = _stage(admin_client, "linen-dusk").json()["token"]
    admin_client.post(f"/api/packages/staged/{first}/install", json={})
    changed = _theme() | {"description": "A darker dusk."}
    stand.theme = json.dumps(changed, indent=2).encode()
    stand.files["linen-dusk/linen-dusk.homeframe"] = stand.theme
    stand.index["entries"][1] = _entry("linen-dusk", "theme", stand.theme)
    admin_client.get("/api/gallery", params={"fresh": "true"})
    token = _stage(admin_client, "linen-dusk").json()["token"]
    out = admin_client.post(
        f"/api/packages/staged/{token}/install", json={"on_conflict": "replace"}
    )
    assert out.status_code == 200, out.text
    assert admin_client.get("/api/themes/linen-dusk").json()["theme"]["description"] == (
        "A darker dusk."
    )
    items = admin_client.get("/api/activity").json()["items"]
    assert any(
        i["sentence"] == "Admin deleted the theme “Linen dusk”." and i["undo"] for i in items
    ), [i["sentence"] for i in items]
