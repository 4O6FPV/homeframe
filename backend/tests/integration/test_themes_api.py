"""Themes over the API: shipped themes are read-only, Customize forks, a fork
reverts to its original, a house/room/screen wears a theme with one-click
revert, and the house keeps its look on upgrade (the migration)."""

from __future__ import annotations

from homeframe.models.appearance import Appearance
from homeframe.storage.json_store import JsonStore
from homeframe.themes.store import ThemeService
from tests.conftest import AdminClient
from tests.doubles.boards import window_board


def test_the_gallery_lists_the_eleven_shipped_themes(admin_client: AdminClient) -> None:
    body = admin_client.get("/api/themes").json()
    ids = [t["id"] for t in body["themes"]]
    assert ids[:2] == ["artifact", "bloom"] and len(ids) == 11
    assert all(t["shipped"] for t in body["themes"])
    assert body["assignments"]["house"] in ("artifact", "bloom")


def test_a_shipped_theme_cannot_be_edited_or_deleted(admin_client: AdminClient) -> None:
    theme = admin_client.get("/api/themes/paper").json()["theme"]
    theme["name"] = "Mine"
    assert admin_client.put("/api/themes/paper", json=theme).status_code == 403
    assert admin_client.delete("/api/themes/paper").status_code == 403


def test_customise_forks_and_revert_to_original_undoes_it(admin_client: AdminClient) -> None:
    fork = admin_client.post("/api/themes/artifact/fork").json()
    assert fork["theme"]["name"] == "Artifact (custom)"
    assert fork["shipped"] is False and fork["origin"]["from"] == "artifact"
    fid = fork["theme"]["id"]

    edited = fork["theme"]
    edited["tokens"]["stages"]["day"]["accent"] = "oklch(55% 0.15 150)"
    saved = admin_client.put(f"/api/themes/{fid}", json=edited)
    assert saved.status_code == 200, saved.text
    changes = admin_client.get(f"/api/themes/{fid}/compare").json()["changes"]
    assert [c["path"] for c in changes] == ["tokens.stages.day.accent"]

    reverted = admin_client.post(f"/api/themes/{fid}/revert").json()
    assert (
        reverted["theme"]["tokens"]["stages"]["day"]["accent"]
        == admin_client.get("/api/themes/artifact").json()["theme"]["tokens"]["stages"]["day"][
            "accent"
        ]
    )
    assert admin_client.get(f"/api/themes/{fid}/compare").json()["changes"] == []
    assert reverted["theme"]["name"] == "Artifact (custom)"


def test_an_invalid_theme_is_refused_not_saved(admin_client: AdminClient) -> None:
    fid = admin_client.post("/api/themes/mono/fork").json()["theme"]["id"]
    theme = admin_client.get(f"/api/themes/{fid}").json()["theme"]
    theme["tokens"]["stages"]["day"]["paper"] = "url(javascript:x)"
    assert admin_client.put(f"/api/themes/{fid}", json=theme).status_code == 422
    theme["tokens"]["stages"]["day"]["paper"] = "oklch(90% 0 0)"
    theme["css"] = "body{}"
    assert admin_client.put(f"/api/themes/{fid}", json=theme).status_code == 422


def test_check_and_fix_contrast(admin_client: AdminClient) -> None:
    theme = admin_client.get("/api/themes/paper").json()["theme"]
    theme["tokens"]["stages"]["day"]["dim"] = "oklch(85% 0.01 60)"
    report = admin_client.post("/api/themes/check", json=theme).json()
    assert report["contrast"]["ok"] is False
    fixed = admin_client.post("/api/themes/fix-contrast", json=theme).json()
    assert fixed["contrast"]["ok"] is True
    assert fixed["moves"] and fixed["moves"][0]["before"] == "oklch(85% 0.01 60)"


def test_house_room_and_screen_with_one_click_revert(admin_client: AdminClient) -> None:
    start = admin_client.get("/api/themes").json()["assignments"]["house"]
    a = admin_client.put(
        "/api/themes/assignments", json={"scope": "house", "theme": "paper"}
    ).json()
    assert a["house"] == "paper"
    a = admin_client.put(
        "/api/themes/assignments", json={"scope": "room", "target": "kitchen", "theme": "linen"}
    ).json()
    a = admin_client.put(
        "/api/themes/assignments", json={"scope": "screen", "target": "desk", "theme": "clear"}
    ).json()
    assert a["rooms"] == {"kitchen": "linen"} and a["screens"] == {"desk": "clear"}

    a = admin_client.post(
        "/api/themes/assignments/revert", json={"scope": "screen", "target": "desk"}
    ).json()
    assert a["screens"] == {}
    a = admin_client.post("/api/themes/assignments/revert", json={"scope": "house"}).json()
    assert a["house"] == start
    assert (
        admin_client.post(
            "/api/themes/assignments/revert", json={"scope": "screen", "target": "desk"}
        ).status_code
        == 409
    )


def test_a_theme_in_use_cannot_be_deleted(admin_client: AdminClient) -> None:
    fid = admin_client.post("/api/themes/linen/fork").json()["theme"]["id"]
    admin_client.put(
        "/api/themes/assignments", json={"scope": "room", "target": "hall", "theme": fid}
    )
    assert admin_client.delete(f"/api/themes/{fid}").status_code == 409
    admin_client.put(
        "/api/themes/assignments", json={"scope": "room", "target": "hall", "theme": None}
    )
    assert admin_client.delete(f"/api/themes/{fid}").status_code == 200


def test_unknown_theme_is_a_404(admin_client: AdminClient) -> None:
    assert admin_client.get("/api/themes/nope").status_code == 404
    assert (
        admin_client.put(
            "/api/themes/assignments", json={"scope": "house", "theme": "nope"}
        ).status_code
        == 404
    )


def _service(tmp_path) -> ThemeService:
    store = JsonStore(tmp_path)
    return ThemeService(store.collection("themes"), store.collection("config_t"))


def test_a_new_house_starts_on_the_shipped_theme_of_its_face(tmp_path) -> None:
    svc = _service(tmp_path)
    face = Appearance(face="bloom", accent_light="#ee95d1", accent_dark="#ee95d1")
    assert svc.adopt_appearance(face, existing=False) == "bloom"
    assert svc.adopt_appearance(face, existing=False) is None  # once
    assert svc.resolve(panel_id="kitchen", room_id="kitchen") == "bloom"
    assert [t["id"] for t in svc.list() if not t["shipped"]] == []


def test_a_house_with_screens_keeps_exactly_what_they_drew(tmp_path) -> None:
    """Bloom with today's settings: the closest shipped theme is Bloom, and the
    fork carries only what the screens drew differently from it."""
    svc = _service(tmp_path)
    chosen = svc.adopt_appearance(
        Appearance(face="bloom", accent_light="#ee95d1", accent_dark="#ee95d1", night_ink="#b9ab95")
    )
    assert chosen not in ("bloom", None)
    detail = svc.describe(chosen)
    assert detail["theme"]["name"] == "Your current look"
    assert detail["origin"]["from"] == "bloom"
    assert svc.list()[-1]["from"] == "bloom"
    assert svc.resolve(panel_id="kitchen", room_id="kitchen") == chosen
    changed = {d["path"]: d["custom"] for d in svc.compare(chosen)}
    bloom = svc.compiled("bloom")
    compiled = svc.compiled(chosen)
    # the window's own sheets, the TVs' own look
    assert changed["variants.sheets"] == "window"
    assert changed["variants.tv_look"] == "app"
    assert compiled["attrs"]["sheets"] == "window"
    # the night face's ink as the house set it; night keeps the evening palette
    assert compiled["base"]["--hd-night-ink"] == "#b9ab95"
    assert compiled["stages"]["night"] == bloom["stages"]["evening"]
    # the accent and the day/evening palettes are Bloom's own: nothing else moved
    for stage in ("day", "evening", "resting"):
        assert compiled["stages"][stage] == bloom["stages"][stage]
    assert compiled["base"]["--hd-motion-base"] == "220ms"
    untouched = ("tokens.type", "tokens.radius", "tokens.switches")
    assert not any(p.startswith(untouched) for p in changed)
    # a TV is sent no world: it draws as before themes
    assert svc.for_tv(tv_id="garage", room_id=None) is None
    # editable and revertible like any custom theme
    assert svc.revert_to_original(chosen).variants.sheets == "theme"
    assert svc.for_tv(tv_id="garage", room_id=None) is not None


def test_a_house_with_its_own_colours_keeps_them(tmp_path) -> None:
    svc = _service(tmp_path)
    chosen = svc.adopt_appearance(
        Appearance(
            face="artifact", accent_light="#2f6feb", accent_dark="#5b8def", night_ink="#a0a0a0"
        )
    )
    assert chosen != "artifact"
    compiled = svc.compiled(chosen)
    # Artifact's window boards were dark all day: the dark accent by day too
    assert compiled["stages"]["day"]["--hd-accent"] == "#5b8def"
    assert compiled["stages"]["evening"]["--hd-accent"] == "#5b8def"
    # the ember glow of the evening and the night palette, as the stylesheet had them
    assert compiled["stages"]["evening"]["--hd-bg"] == "#241816"
    assert compiled["stages"]["night"]["--hd-bg"] == "#05070c"
    # the night text is the night ink, so it needs no token of its own
    assert compiled["stages"]["night"]["--hd-text"] == "#a0a0a0"
    assert "--hd-night-ink" not in compiled["base"]
    assert compiled["attrs"]["window"] == "photos"
    assert svc.compare(chosen)  # a fork of Artifact


def test_a_screen_wears_its_own_then_its_rooms_then_the_houses(tmp_path) -> None:
    svc = _service(tmp_path)
    svc.assign("house", "paper")
    svc.assign("room", "mono", "office")
    svc.assign("screen", "clear", "desk")
    assert svc.resolve(panel_id="desk", room_id="office") == "clear"
    assert svc.resolve(panel_id="other", room_id="office") == "mono"
    assert svc.resolve(panel_id="other", room_id="kitchen") == "paper"
    assert svc.for_panel(panel_id="desk", room_id=None)["attrs"]["world"] == "clear"


def test_a_stored_theme_that_no_longer_validates_falls_back_rather_than_failing(tmp_path) -> None:
    svc = _service(tmp_path)
    fid = svc.fork("paper").id
    svc.assign("house", "mono")
    svc.assign("screen", fid, "hall")
    rec = svc._col.get(fid)
    rec["theme"]["tokens"]["stages"]["day"]["paper"] = "not a colour"
    svc._col.put(fid, rec)
    assert svc.get(fid) is None
    # the hall wears the house's theme instead of losing its hello
    assert svc.for_panel(panel_id="hall", room_id=None)["attrs"]["world"] == "mono"


def test_a_migration_whose_fork_fails_keeps_the_shipped_face_and_no_half_fork(
    tmp_path, monkeypatch
) -> None:
    svc = _service(tmp_path)

    def broken(theme):  # noqa: ANN001
        raise RuntimeError("disk full")

    monkeypatch.setattr(svc, "save", broken)
    chosen = svc.adopt_appearance(
        Appearance(face="artifact", accent_light="#2f6feb", accent_dark="#5b8def")
    )
    assert chosen == "artifact"
    assert [t["id"] for t in svc.list() if not t["shipped"]] == []
    assert svc.adopt_appearance(Appearance(face="artifact")) is None  # recorded: not tried again


def test_one_tvs_theme_does_not_reload_the_walls(admin_client: AdminClient) -> None:
    body = admin_client.put(
        "/api/themes/assignments",
        json={"scope": "screen", "target": "tv:office", "theme": "cinema"},
    ).json()
    assert body["screens"]["tv:office"] == "cinema"
    assert body["panels_reloaded"] == 0


def _two_screens(admin: AdminClient) -> tuple[list[dict], list[dict]]:
    admin.put("/api/dashboards/kitchen", json=window_board("kitchen"))
    admin.post("/api/dashboards/kitchen/publish")
    bus = admin.raw.app.state.ctx.directives
    seen: tuple[list[dict], list[dict]] = ([], [])
    for pid, got in zip(("hall", "desk"), seen):
        made = admin.post("/api/panels", json={"id": pid, "name": pid, "dashboard_id": "kitchen"})
        assert made.status_code == 201, made.text
        bus.subscribe(pid, got.append, kind="browser", dashboard_id="kitchen")
    return seen


def test_a_theme_for_one_screen_reloads_that_screen_only(admin_client: AdminClient) -> None:
    hall, desk = _two_screens(admin_client)
    body = admin_client.put(
        "/api/themes/assignments", json={"scope": "screen", "target": "hall", "theme": "clear"}
    ).json()
    assert body["panels_reloaded"] == 1
    assert hall == [{"type": "reload", "by": "person"}]
    assert desk == []
    admin_client.post("/api/themes/assignments/revert", json={"scope": "screen", "target": "hall"})
    assert len(hall) == 2 and desk == []


def test_a_house_theme_reloads_every_screen_as_a_persons_ask(admin_client: AdminClient) -> None:
    hall, desk = _two_screens(admin_client)
    body = admin_client.put(
        "/api/themes/assignments", json={"scope": "house", "theme": "paper"}
    ).json()
    assert body["panels_reloaded"] == 2
    assert hall == desk == [{"type": "reload", "by": "person"}]


def test_an_unknown_theme_compares_as_not_found(admin_client: AdminClient) -> None:
    assert admin_client.get("/api/themes/nope/compare").status_code == 404
