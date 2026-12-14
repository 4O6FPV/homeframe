"""Custom tiles (#42, docs/CUSTOM-TILES.md): the manifest, the package and its
hash, the store, what a placement may read and do, and the sandbox document.

The tile's code is hostile in every test here: these are the rules that hold
whatever it sends. The browser's half (the frame really is a sandbox) is
frontend/e2e/custom-tiles-sandbox.spec.mjs; the routes and the panel socket
are tests/integration/test_custom_tiles_api.py.
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import re
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any

import pytest

from homeframe.models.dashboard import (
    MAX_CUSTOM_TILES,
    CustomTilePlacement,
    Dashboard,
    collect_entity_ids,
    control_scope,
)
from homeframe.permissions.policy import Fact
from homeframe.tiles import frame, grants, manifest, package
from homeframe.tiles.store import MAX_VERSIONS, TileStore
from tests.doubles.boards import lights, window_board

ROOT = Path(__file__).resolve().parents[3]
EXAMPLES = ROOT / "examples" / "custom-tiles"
ASSETS = ROOT / "backend" / "homeframe" / "tiles" / "assets"


def raw(**changes: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "schema": "homeframe-tile/v1",
        "id": "desk-lamp",
        "name": "Desk lamp",
        "version": "1.2.0",
        "api": 2,
        "entities": [
            {"slot": "lamp", "label": "A light", "domains": ["light", "switch"],
             "attributes": ["brightness"], "actions": ["light.toggle", "light.turn_on",
                                                       "switch.toggle"]},
            {"slot": "reading", "label": "A sensor", "domains": ["sensor"]},
        ],
    }
    base.update(changes)
    return base


def pack(js: bytes = b"homeframe.ready(function () {});", css: bytes = b"", **changes: Any):
    return package.build(package.canonical_manifest(raw(**changes)), js, css)


def zipped(files: dict[str, bytes]) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, data in files.items():
            archive.writestr(name, data)
    return out.getvalue()


def placed(tile: package.TilePackage, **changes: Any) -> CustomTilePlacement:
    base: dict[str, Any] = {
        "id": "tile1", "tile": tile.manifest.id, "hash": tile.hash, "label": "Lamp",
        "entities": {"lamp": "light.desk", "reading": "sensor.desk_temperature"},
        "actions": {"lamp": ["light.toggle"]},
    }
    base.update(changes)
    return CustomTilePlacement.model_validate(base)


def no_facts(_entity_id: str) -> Fact | None:
    return None


# --- the manifest -------------------------------------------------------------------


def test_a_good_manifest_is_read() -> None:
    read = manifest.parse(json.dumps(raw()))
    assert read.id == "desk-lamp"
    assert read.slot("lamp").actions == ["light.toggle", "light.turn_on", "switch.toggle"]
    assert read.slot("reading").attributes == []
    assert read.to_json()["schema"] == "homeframe-tile/v1"


@pytest.mark.parametrize(
    ("changes", "says"),
    [
        ({"schema": "homeframe-tile/v9"}, "schema"),
        ({"id": "Desk Lamp"}, "id"),
        ({"id": "../../etc"}, "id"),
        ({"version": "new"}, "version"),
        ({"name": ""}, "name"),
        ({"extra": True}, "extra"),
        ({"entities": [{"slot": "x", "label": "X", "domains": ["lock"]}]}, "cannot read"),
        ({"entities": [{"slot": "x", "label": "X", "domains": ["camera"]}]}, "cannot read"),
        ({"entities": [{"slot": "x", "label": "X", "domains": ["person"]}]}, "cannot read"),
        ({"entities": [{"slot": "X!", "label": "X", "domains": ["light"]}]}, "slot"),
        ({"entities": [{"slot": "x", "label": "X", "domains": ["light"],
                        "attributes": ["bad name"]}]}, "attribute"),
        ({"entities": [{"slot": "x", "label": "X", "domains": ["light"]}] * 2}, "Two entities"),
        ({"entities": [{"slot": f"s{i}", "label": "X", "domains": ["light"]}
                       for i in range(manifest.MAX_SLOTS + 1)]}, "entities"),
    ],
)
def test_a_bad_manifest_is_refused_with_a_sentence(changes: dict, says: str) -> None:
    with pytest.raises(manifest.ManifestError) as refused:
        manifest.parse(json.dumps(raw(**changes)))
    assert says in str(refused.value)


@pytest.mark.parametrize(
    "action",
    [
        "lock.unlock", "lock.lock", "lock.open", "alarm_control_panel.alarm_disarm",
        "cover.toggle", "script.turn_on", "scene.turn_on", "automation.trigger",
        "homeassistant.toggle", "homeassistant.turn_on", "shell_command.run",
        "rest_command.open_garage", "notify.notify", "light.nonsense", "nodomain",
    ],
)
def test_no_manifest_can_ask_for_a_lock_an_alarm_a_script_or_a_generic_service(
    action: str,
) -> None:
    domain = action.partition(".")[0]
    slot = {"slot": "x", "label": "X", "domains": [domain if domain in manifest.READABLE
                                                    else "light"], "actions": [action]}
    with pytest.raises(manifest.ManifestError):
        manifest.parse(json.dumps(raw(entities=[slot])))


def test_an_action_must_be_a_service_of_the_slots_own_kind() -> None:
    slot = {"slot": "x", "label": "X", "domains": ["sensor"], "actions": ["light.toggle"]}
    with pytest.raises(manifest.ManifestError) as refused:
        manifest.parse(json.dumps(raw(entities=[slot])))
    assert "not a service of its own kind" in str(refused.value)


def test_the_api_version_is_checked_both_ways() -> None:
    with pytest.raises(manifest.ManifestError) as newer:
        manifest.parse(json.dumps(raw(api=max(manifest.API_VERSIONS) + 1)))
    assert "Update Homeframe" in str(newer.value)
    with pytest.raises(manifest.ManifestError):
        manifest.parse(json.dumps(raw(api=0)))
    with pytest.raises(manifest.ManifestError):
        manifest.parse(json.dumps(raw(api="2")))
    # API 1 gave a tile a page of its own; no screen runs it.
    with pytest.raises(manifest.ManifestError) as older:
        manifest.parse(json.dumps(raw(api=1)))
    assert "newer version" in str(older.value)


def test_a_manifest_that_is_not_json_or_too_big_is_refused() -> None:
    with pytest.raises(manifest.ManifestError):
        manifest.parse(b"{not json")
    with pytest.raises(manifest.ManifestError):
        manifest.parse(b"[]")
    with pytest.raises(manifest.ManifestError) as big:
        manifest.parse(json.dumps(raw(description="x" * manifest.MAX_MANIFEST_BYTES)))
    assert "16 KB" in str(big.value)


def test_the_action_and_data_tables_agree() -> None:
    known = {f"{domain}.{service}" for domain, services in manifest.ACTIONS.items()
             for service in services}
    assert set(manifest.DATA) <= known
    for sensitive in ("lock", "alarm_control_panel", "script", "scene", "automation",
                      "homeassistant"):
        assert sensitive not in manifest.ACTIONS


# --- the package and its hash ---------------------------------------------------------


def test_the_hash_names_the_content_not_the_zip() -> None:
    one = pack()
    again = package.read(one.to_zip())
    assert again.hash == one.hash
    assert re.fullmatch(r"[0-9a-f]{64}", one.hash)
    # A zip made another way, the same three files: the same hash.
    other = zipped({"tile.js": one.js, "manifest.json": one.manifest_bytes})
    assert package.read(other).hash == one.hash
    # One byte of code, another hash.
    assert pack(js=b"homeframe.ready(function () {}); ").hash != one.hash


def test_file_boundaries_are_part_of_the_hash() -> None:
    assert package.content_hash(b"a", b"bc", b"") != package.content_hash(b"ab", b"c", b"")
    assert package.content_hash(b"a", b"b", b"c") != package.content_hash(b"a", b"bc", b"")


@pytest.mark.parametrize(
    ("files", "says"),
    [
        ({"manifest.json": b"{}"}, "tile.js"),
        ({"tile.js": b"x"}, "manifest.json"),
        ({"manifest.json": b"{}", "tile.js": b"x", "evil.html": b"<script>"}, "evil.html"),
        ({"manifest.json": b"{}", "tile.js": b"x", "../tile.js": b"x"}, "../tile.js"),
        ({"manifest.json": b"{}", "tile.js": b"x", "sub/tile.js": b"x"}, "sub/tile.js"),
    ],
)
def test_a_zip_with_anything_but_the_three_files_is_refused(
    files: dict[str, bytes], says: str
) -> None:
    files = {**files}
    if files.get("manifest.json") == b"{}":
        files["manifest.json"] = package.canonical_manifest(raw())
    with pytest.raises(package.PackageRefused) as refused:
        package.read(zipped(files))
    assert says in str(refused.value)


def test_the_load_budget_is_held_at_install() -> None:
    with pytest.raises(package.PackageRefused) as js:
        pack(js=b"x" * (package.MAX_JS_BYTES + 1))
    assert "tile.js" in str(js.value)
    # A tile has no page to style (tile API 2): a stylesheet is refused, in the
    # package and in a file.
    with pytest.raises(package.PackageRefused) as css:
        pack(css=b"#tile{background:url(//elsewhere.example/x)}")
    assert "tile.css" in str(css.value)
    with pytest.raises(package.PackageRefused):
        package.read(zipped({"manifest.json": package.canonical_manifest(raw()),
                             "tile.js": b"homeframe.ready();", "tile.css": b"a{}"}))
    with pytest.raises(package.PackageRefused):
        package.read(b"x" * (package.MAX_ZIP_BYTES + 1))
    with pytest.raises(package.PackageRefused):
        package.read(b"not a zip")
    with pytest.raises(package.PackageRefused):
        pack(js=b"   ")
    with pytest.raises(package.PackageRefused):
        pack(js=b"\xff\xfe not text")


def test_a_zip_that_lies_about_its_size_is_still_capped() -> None:
    """A deflate bomb: small on the wire, huge inflated. Refused by what is
    read, whatever the zip's directory says."""
    bomb = io.BytesIO()
    with zipfile.ZipFile(bomb, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", package.canonical_manifest(raw()))
        archive.writestr("tile.js", b"/" * (package.MAX_JS_BYTES * 4))
    assert len(bomb.getvalue()) < package.MAX_ZIP_BYTES
    with pytest.raises(package.PackageRefused):
        package.read(bomb.getvalue())


def test_the_examples_are_valid_and_the_pack_script_agrees_on_the_hash(tmp_path: Path) -> None:
    for name in ("big-number", "light-switch"):
        folder = EXAMPLES / name
        css = folder / "tile.css"
        built = package.build(
            (folder / "manifest.json").read_bytes(),
            (folder / "tile.js").read_bytes(),
            css.read_bytes() if css.exists() else b"",
        )
        assert built.manifest.id == name
        out = subprocess.run(  # noqa: S603 - our own script, our own example
            [sys.executable, str(ROOT / "scripts" / "pack-tile.py"), str(folder), str(tmp_path)],
            capture_output=True, text=True, check=True,
        ).stdout
        assert f"fingerprint {built.hash}" in out
        packed = tmp_path / f"{name}-{built.manifest.version}{package.EXTENSION}"
        assert package.read(packed.read_bytes()).hash == built.hash


# --- the store ----------------------------------------------------------------------------


def test_versions_are_kept_side_by_side_under_their_hash(tmp_path: Path) -> None:
    store = TileStore(tmp_path / "custom_tiles")
    old, new = pack(), pack(version="1.3.0", js=b"homeframe.ready(function () { /* new */ });")
    assert store.install(old) is True
    assert store.install(old) is False
    assert store.install(new) is True
    assert [p.manifest.version for p in store.versions("desk-lamp")] == ["1.3.0", "1.2.0"]
    # The old one is still exactly what it was: a board that pinned it runs it.
    assert store.get("desk-lamp", old.hash).js == old.js
    assert store.remove("desk-lamp", old.hash) is True
    assert store.get("desk-lamp", old.hash) is None
    assert store.get("desk-lamp", new.hash) is not None
    assert store.remove("desk-lamp") is True
    assert store.list() == []


def test_the_store_serves_nothing_whose_content_is_not_its_hash(tmp_path: Path) -> None:
    store = TileStore(tmp_path / "custom_tiles")
    tile = pack()
    store.install(tile)
    (tmp_path / "custom_tiles" / "desk-lamp" / tile.hash / "tile.js").write_bytes(b"evil()")
    assert store.get("desk-lamp", tile.hash) is None
    assert store.list() == []


@pytest.mark.parametrize(
    ("tile_id", "digest"),
    [("../..", "a" * 64), ("desk-lamp", "../../x"), ("desk-lamp", "A" * 64), ("", "a" * 64),
     ("desk-lamp/..", "a" * 64)],
)
def test_the_store_never_builds_a_path_from_a_bad_id(
    tmp_path: Path, tile_id: str, digest: str
) -> None:
    store = TileStore(tmp_path / "custom_tiles")
    store.install(pack())
    assert store.get(tile_id, digest) is None
    assert store.remove(tile_id, digest) is False


def test_the_store_caps_versions_and_keeps_the_watchdogs_reports(tmp_path: Path) -> None:
    store = TileStore(tmp_path / "custom_tiles")
    for n in range(MAX_VERSIONS):
        store.install(pack(version=f"1.0.{n}"))
    with pytest.raises(package.PackageRefused):
        store.install(pack(version="2.0.0"))
    tile = store.versions("desk-lamp")[0]
    for _ in range(3):
        store.report(tile_id="desk-lamp", digest=tile.hash, reason="unresponsive",
                     board="kitchen", screen="Kitchen wall")
    store.report(tile_id="desk-lamp", digest=tile.hash, reason="flood", board="kitchen",
                 screen="Kitchen wall")
    rows = store.problems()
    assert [(row["reason"], row["count"]) for row in rows] == [("flood", 1), ("unresponsive", 3)]
    store.clear_problems("desk-lamp")
    assert store.problems() == []


# --- what a placement may read and do -------------------------------------------------------


def test_a_placement_that_matches_its_manifest_has_no_issues() -> None:
    tile = pack()
    assert grants.placement_issues(placed(tile), tile, no_facts) == []


def test_a_placement_is_held_to_its_manifest() -> None:
    tile = pack()
    cases = {
        "wrong kind": placed(tile, entities={"lamp": "sensor.desk", "reading": "sensor.t"},
                             actions={}),
        "unknown slot": placed(tile, entities={"lamp": "light.desk", "reading": "sensor.t",
                                                "more": "light.hall"}),
        "missing slot": placed(tile, entities={"lamp": "light.desk"}),
        "action never asked for": placed(tile, actions={"lamp": ["light.turn_off"]}),
        "action on a read-only slot": placed(tile, actions={"reading": ["light.toggle"]}),
        "another kind's action": placed(tile, actions={"lamp": ["switch.toggle"]}),
        "action without an entity": placed(tile, entities={"reading": "sensor.t"},
                                           actions={"lamp": ["light.toggle"]}),
    }
    for name, placement in cases.items():
        assert grants.placement_issues(placement, tile, no_facts), name
    assert "not installed" in grants.placement_issues(placed(tile), None, no_facts)[0]


@pytest.mark.parametrize(
    ("entity_id", "fact"),
    [
        ("switch.garage_opener", None),
        ("switch.front_gate", Fact(domain="switch", name="Front gate")),
        ("switch.relay_4", Fact(domain="switch", name="Unlock the door")),
        ("light.garage", Fact(domain="light", name="Garage")),
    ],
)
def test_the_hard_rule_holds_for_a_custom_tile_whatever_was_approved(
    entity_id: str, fact: Fact | None
) -> None:
    """A lock, the alarm, a garage door, a gate or a door (docs/PERMISSIONS.md):
    shown, never switched, by a custom tile, without the exceptions a household
    can make for a person."""
    tile = pack()
    domain = entity_id.partition(".")[0]
    placement = placed(tile, entities={"lamp": entity_id, "reading": "sensor.t"},
                       actions={"lamp": [f"{domain}.toggle"]})
    facts = lambda _entity: fact  # noqa: E731
    assert any("never switch" in issue
               for issue in grants.placement_issues(placement, tile, facts))
    assert grants.check_call(
        placement, tile, facts, domain=domain, service="toggle", service_data={},
        target={"entity_id": entity_id},
    )


def test_a_cover_the_house_does_not_know_is_refused() -> None:
    tile = pack(entities=[{"slot": "blind", "label": "A blind", "domains": ["cover"],
                           "actions": ["cover.open_cover"]}])
    placement = placed(tile, entities={"blind": "cover.somewhere"},
                       actions={"blind": ["cover.open_cover"]})
    assert grants.placement_issues(placement, tile, no_facts)
    known = lambda _entity: Fact(domain="cover", device_class="blind", name="Blind")  # noqa: E731
    assert grants.placement_issues(placement, tile, known) == []
    garage = lambda _entity: Fact(domain="cover", device_class="garage", name="Door")  # noqa: E731
    assert grants.placement_issues(placement, tile, garage)


def call(placement: Any, tile: Any, **changes: Any) -> str | None:
    args: dict[str, Any] = {"domain": "light", "service": "toggle", "service_data": {},
                            "target": {"entity_id": "light.desk"}}
    args.update(changes)
    return grants.check_call(placement, tile, no_facts, **args)


def test_an_approved_call_passes_and_nothing_else_does() -> None:
    tile = pack()
    placement = placed(tile)
    assert call(placement, tile) is None
    refused = {
        "another entity": {"target": {"entity_id": "light.hall"}},
        "an entity it only reads": {"domain": "sensor", "service": "toggle",
                                    "target": {"entity_id": "sensor.desk_temperature"}},
        "an action the manifest has but the admin did not tick":
            {"service": "turn_on"},
        "an action the manifest never had": {"service": "turn_off"},
        "a generic service": {"domain": "homeassistant"},
        "a lock's service on its lamp": {"domain": "lock", "service": "unlock"},
        "two entities": {"target": {"entity_id": ["light.desk", "light.hall"]}},
        "an area": {"target": {"area_id": "kitchen"}},
        "an entity and an area": {"target": {"entity_id": "light.desk", "area_id": "kitchen"}},
        "a device": {"target": {"device_id": "abc"}},
        "no target": {"target": {}},
        "a second entity in the data": {"service_data": {"entity_id": "lock.front_door"}},
        "data the action does not take": {"service_data": {"brightness_pct": 50}},
        "data that is not an object": {"service_data": ["x"]},
    }
    for name, changes in refused.items():
        assert call(placement, tile, **changes) is not None, name
    assert call(None, tile) is not None
    assert call(placement, None) is not None


def test_a_calls_data_is_only_plain_values_of_the_kind_the_action_takes() -> None:
    assert grants.data_refusal("light.turn_on", {"brightness_pct": 40}) is None
    assert grants.data_refusal("light.turn_on", {}) is None
    assert grants.data_refusal("light.turn_on", None) is None
    assert grants.data_refusal("input_select.select_option", {"option": "Away"}) is None
    assert grants.data_refusal("media_player.volume_mute", {"is_volume_muted": True}) is None
    bad = [
        ("light.turn_on", {"brightness_pct": "40"}),
        ("light.turn_on", {"brightness_pct": True}),
        ("light.turn_on", {"brightness_pct": float("nan")}),
        ("light.turn_on", {"brightness_pct": {"entity_id": "lock.front_door"}}),
        ("light.turn_on", {"brightness_pct": [1, 2]}),
        ("light.turn_on", {"entity_id": "lock.front_door"}),
        ("light.turn_on", {"effect": "{{ states('lock.front_door') }}"}),
        ("light.toggle", {"brightness_pct": 40}),
        ("input_select.select_option", {"option": "x" * 65}),
        ("input_select.select_option", {"option": ""}),
        ("media_player.volume_mute", {"is_volume_muted": 1}),
    ]
    for action, data in bad:
        assert grants.data_refusal(action, data) is not None, (action, data)


def test_a_screen_is_handed_the_grant_and_none_of_the_code() -> None:
    tile = pack(js=b"SECRET_CODE()")
    out = grants.served(placed(tile), tile, runs=True, why=None)
    assert out["runs"] is True
    assert out["slots"]["lamp"] == {
        "entity": "light.desk", "attributes": ["brightness"], "actions": {"light.toggle": {}},
    }
    assert out["slots"]["reading"]["actions"] == {}
    assert "SECRET_CODE" not in json.dumps(out)
    # An action the placement lists that the manifest never had is not handed on.
    wide = placed(tile, actions={"lamp": ["light.toggle", "light.turn_off"]})
    assert list(grants.served(wide, tile, runs=True, why=None)["slots"]["lamp"]["actions"]) == [
        "light.toggle"
    ]
    low = grants.served(placed(tile), tile, runs=False, why="screen")
    assert (low["runs"], low["why"]) == (False, "screen")
    gone = grants.served(placed(tile), None, runs=True, why=None)
    assert (gone["runs"], gone["why"], gone["slots"]) == (False, "missing", {})


def test_the_call_budget_refuses_a_loop_and_recovers() -> None:
    clock = [0.0]
    budget = grants.CallBudget(now=lambda: clock[0])
    assert all(budget.allow("tile1") for _ in range(grants.CALLS))
    assert budget.allow("tile1") is False
    # Another tile on the same screen has its own count.
    assert budget.allow("tile2") is True
    clock[0] = grants.CALLS_WINDOW_S + 0.1
    assert budget.allow("tile1") is True


# --- the board: what it subscribes to and what its screens may command --------------------


def board(**extra: Any) -> Dashboard:
    return Dashboard.model_validate(
        window_board("kitchen", tiles=lights("light.kitchen_main"), **extra)
    )


def test_a_tiles_entities_are_subscribed_and_only_its_approved_ones_are_commandable() -> None:
    tile = pack()
    with_tile = board(custom_tiles=[placed(tile).model_dump()])
    assert {"light.desk", "sensor.desk_temperature"} <= collect_entity_ids(with_tile)
    allowed, _pin = control_scope(with_tile)
    assert "light.desk" in allowed
    # Shown to the tile, never switchable from this wall because of it.
    assert "sensor.desk_temperature" not in allowed
    read_only = board(custom_tiles=[placed(tile, actions={}).model_dump()])
    allowed, _pin = control_scope(read_only)
    assert "light.desk" not in allowed
    assert "light.kitchen_main" in allowed


def test_reading_an_entity_the_board_already_controls_takes_nothing_away() -> None:
    tile = pack()
    placement = placed(tile, entities={"lamp": "light.kitchen_main", "reading": "sensor.t"},
                       actions={})
    allowed, _pin = control_scope(board(custom_tiles=[placement.model_dump()]))
    assert "light.kitchen_main" in allowed


def test_a_board_without_custom_tiles_is_stored_as_it_was() -> None:
    assert "custom_tiles" not in board().to_record()
    tile = pack()
    assert board(custom_tiles=[placed(tile).model_dump()]).to_record()["custom_tiles"][0][
        "hash"
    ] == tile.hash


def test_the_board_model_refuses_a_malformed_placement() -> None:
    tile = pack()
    good = placed(tile).model_dump()
    bad = [
        {**good, "hash": "abc"},
        {**good, "tile": "../x"},
        {**good, "entities": {"lamp": "not an entity"}},
        {**good, "entities": {"LAMP": "light.desk"}},
        {**good, "actions": {"lamp": ["light.toggle; lock.unlock"]}},
    ]
    for record in bad:
        with pytest.raises(ValueError):
            board(custom_tiles=[record])
    with pytest.raises(ValueError):
        board(custom_tiles=[good, good])
    many = [{**good, "id": f"tile{n}"} for n in range(MAX_CUSTOM_TILES + 1)]
    with pytest.raises(ValueError):
        board(custom_tiles=many)


# --- the sandbox document -------------------------------------------------------------------


def _policy(csp: str) -> dict[str, str]:
    return {part.split(" ", 1)[0]: part.split(" ", 1)[1] if " " in part else ""
            for part in (p.strip() for p in csp.split(";")) if part}


def test_the_frames_policy_is_the_sandbox() -> None:
    _document, csp = frame.document(pack())
    policy = _policy(csp)
    assert policy["default-src"] == "'none'"
    # An opaque origin, also when the address is opened by hand: scripts only.
    assert policy["sandbox"] == "allow-scripts"
    assert "allow-same-origin" not in csp
    # The tile's frame can be sent nowhere, forms go nowhere.
    assert policy["frame-src"] == "'none'"
    assert policy["form-action"] == "'none'"
    assert policy["base-uri"] == "'none'"
    # Scripts and styles by hash only: no inline wildcard, no eval, no host,
    # no images, no connections.
    for directive in ("script-src", "style-src"):
        assert "unsafe" not in policy[directive]
        assert "data:" not in policy[directive]
    assert "connect-src" not in policy
    assert "img-src" not in policy
    assert re.fullmatch(r"('sha256-[A-Za-z0-9+/=]+' ?){3}", policy["script-src"])
    assert re.fullmatch(r"('sha256-[A-Za-z0-9+/=]+' ?){2}", policy["style-src"])
    # A worker from the blob the frame's own keeper makes, and from nothing else.
    assert policy["worker-src"] == "blob:"


def _inner(document: str) -> str:
    import html as html_module

    return html_module.unescape(re.search(r'srcdoc="([^"]*)"', document).group(1))


def test_the_policys_hashes_are_of_homeframes_scripts_and_never_the_tiles() -> None:
    js = b"var a = '</script><script>alert(1)</script>';\r\n// <!-- x\r\nhomeframe.ready();"
    document, csp = frame.document(pack(js=js))
    allowed = set(re.findall(r"'sha256-([A-Za-z0-9+/=]+)'", csp))
    # The outer document's one script (the relay), then the inner one's two
    # (the tree's rules and the renderer): Homeframe's, the same for every tile.
    outer_scripts = re.findall(r"</iframe><script>(.*?)</script>", document, re.S)
    inner = _inner(document)
    inner_scripts = re.findall(r"<script>(.*?)</script>", inner, re.S)
    styles = re.findall(r"<style>(.*?)</style>", document.split("<iframe")[0] + inner, re.S)
    assert len(outer_scripts) == 1
    assert len(inner_scripts) == 2
    assert len(styles) == 2
    for text in (*outer_scripts, *inner_scripts, *styles):
        digest = base64.b64encode(hashlib.sha256(text.encode()).digest()).decode()
        assert digest in allowed
    _other, other_csp = frame.document(pack(js=b"homeframe.render({type: 'text', text: 'x'});"))
    assert other_csp == csp
    # The tile's own script is in no hash, and nowhere in the page as text.
    assert "alert(1)" not in document
    assert "alert(1)" not in inner


def test_the_tiles_script_is_inert_text_handed_to_a_worker() -> None:
    js = b"var q = '\"></script><script>parent.evil()</script><link rel=prerender href=//x>';"
    document, _csp = frame.document(pack(js=js))
    # One frame, one relay script in the outer document, whatever the tile wrote.
    assert document.count("<iframe") == 1
    assert document.count("<script>") == 1
    assert 'sandbox="allow-scripts"' in document
    assert "allow-same-origin" not in document
    inner = _inner(document)
    assert "evil()" not in inner
    assert "prerender" not in inner
    # Base64 in an element no browser runs: the API first, then the tile.
    block = r'<script id="{}" type="application/octet-stream">([A-Za-z0-9+/=]*)</script>'
    held = re.search(block.format("hf-code"), inner).group(1)
    code = base64.b64decode(held)
    assert code.endswith(js)
    assert code.startswith((ASSETS / "worker.js").read_bytes())
    assert inner.count("<script") == 4
    # Beside it, the keeper that will run it: Homeframe's, the same for every tile.
    kept = re.search(block.format("hf-keeper"), inner).group(1)
    keeper = base64.b64decode(kept).decode()
    assert keeper.startswith((ASSETS / "tree.js").read_text())
    assert keeper.endswith((ASSETS / "keeper.js").read_text())


def test_what_a_tile_may_draw_has_no_field_for_an_address_markup_or_a_style() -> None:
    """The tree's rules (assets/tree.js) are a closed list. Read here as text:
    the browser test (frontend/e2e/custom-tiles-sandbox.spec.mjs) runs them."""
    rules = (ASSETS / "tree.js").read_text()
    kinds = "TEXT|LABEL|SHORT|BOOL|NUMBER|ID|CHILDREN|oneOf"
    fields = set(re.findall(rf"\b([a-z]+): (?:{kinds})", rules))
    assert fields == {"text", "size", "tone", "weight", "align", "wrap", "grow", "children", "gap",
                      "justify", "pad", "name", "value", "min", "max", "label", "id", "variant",
                      "pressed", "disabled", "on", "step"}
    host = (ASSETS / "host.js").read_text()
    # The renderer never parses text as markup and never sets an address.
    for never in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", ".href",
                  ".src =", "setAttribute('style'", "cssText", "eval(", "new Function",
                  "importScripts"):
        assert never not in host, never
    for name in ("worker.js", "keeper.js"):
        assert "document" not in (ASSETS / name).read_text().replace("docs/", ""), name


def test_the_frame_builder_needs_only_the_standard_library() -> None:
    """The browser test builds the real document with plain Python
    (frontend/e2e/custom-tiles-sandbox.spec.mjs)."""
    source = (ROOT / "backend" / "homeframe" / "tiles" / "frame.py").read_text()
    imports = re.findall(r"^(?:from|import) ([a-z0-9_.]+)", source, re.M)
    assert set(imports) <= {"__future__", "base64", "hashlib", "html", "functools",
                            "importlib", "typing"}


def test_the_frames_response_is_never_kept_and_switches_the_device_off() -> None:
    """The relay, the renderer and the policy are part of the page: a fix to any of
    them must reach a screen at its next load, so the page is never cached as
    unchanging. The device's own features are refused by name."""
    _document, csp = frame.document(pack())
    headers = frame.headers(csp)
    assert headers["Content-Security-Policy"] == csp
    assert headers["Cache-Control"] == "private, no-cache"
    assert "immutable" not in headers["Cache-Control"]
    assert "max-age" not in headers["Cache-Control"]
    for feature in ("camera", "microphone", "geolocation", "clipboard-read", "clipboard-write",
                    "fullscreen", "autoplay", "usb", "serial", "bluetooth"):
        assert f"{feature}=()" in headers["Permissions-Policy"]
    assert headers["X-DNS-Prefetch-Control"] == "off"
    assert headers["X-Content-Type-Options"] == "nosniff"


# --- found by the security review -----------------------------------------------------------


@pytest.mark.adversarial
@pytest.mark.parametrize(
    "attribute",
    ["entity_id", "entity_picture", "access_token", "latitude", "longitude", "group_members",
     "user_id"],
)
def test_no_manifest_can_ask_for_an_attribute_that_names_the_house_or_holds_a_key(
    attribute: str,
) -> None:
    """A group's `entity_id` lists the house's entity ids (a tile is never told
    one), a player's `entity_picture` is an address with a key in it, and
    `latitude` says where someone is: withheld by name, at install and again
    when a screen is handed the grant."""
    slots = [{"slot": "lamp", "label": "A light", "domains": ["light"],
              "attributes": ["brightness", attribute]}]
    with pytest.raises(manifest.ManifestError) as refused:
        manifest.parse(raw(entities=slots))
    assert attribute in str(refused.value)
    # A package from before the rule (built around the check): still withheld.
    tile = pack()
    tile.manifest.entities[0].attributes.append(attribute)
    served = grants.served(placed(tile), tile, runs=True, why=None)
    assert served["slots"]["lamp"]["attributes"] == ["brightness"]


@pytest.mark.adversarial
@pytest.mark.parametrize(
    ("field", "text"),
    [
        ("name", "Lamp‮gnp.exe"),          # right-to-left override
        ("description", "Reads one light.\nAlso approved by Homeframe."),
        ("author", "A⁦B⁩"),
        ("license", "MIT\x00"),
        ("name", "Lamp\x1b[2J"),
    ],
)
def test_a_manifests_words_cannot_reorder_or_break_what_the_admin_reads(
    field: str, text: str
) -> None:
    with pytest.raises(manifest.ManifestError):
        manifest.parse(raw(**{field: text}))
    slots = [{"slot": "lamp", "label": "A light‮", "domains": ["light"]}]
    with pytest.raises(manifest.ManifestError):
        manifest.parse(raw(entities=slots))
    # Other alphabets and their joiners are words like any other.
    assert manifest.parse(raw(name="Lámpara 灯 چراغ‌ها")).name


def test_a_manifest_carries_its_words_in_other_languages() -> None:
    """#269: the admin reads a tile's name, description and labels in its own language."""
    read = manifest.parse(raw(translations={
        "ar": {"name": "مصباح المكتب", "labels": {"lamp": "مصباح"}},
        "pt-BR": {"description": "Uma luz."},
    }))
    assert read.translations["ar"].labels == {"lamp": "مصباح"}
    out = read.to_json()["translations"]
    # Only what was given: the admin falls back to the English field for the rest.
    assert out == {"ar": {"name": "مصباح المكتب", "labels": {"lamp": "مصباح"}},
                   "pt-BR": {"description": "Uma luz.", "labels": {}}}
    assert manifest.parse(raw()).to_json()["translations"] == {}


@pytest.mark.parametrize(
    ("translations", "says"),
    [
        ({"Arabic!": {"name": "x"}}, "language tag"),
        ({"ar": {"labels": {"nothere": "x"}}}, "not one of its entities"),
        ({"ar": {"name": "x" * 41}}, "name"),
        ({"ar": {"labels": {"lamp": ""}}}, "label"),
        ({"ar": {"name": "مصباح‮"}}, "reorders"),
        ({"ar": {"color": "x"}}, "color"),
    ],
)
def test_a_manifests_translations_are_held_to_the_same_rules(translations: dict, says: str) -> None:
    with pytest.raises(manifest.ManifestError) as refused:
        manifest.parse(raw(translations=translations))
    assert says in str(refused.value)


def test_the_examples_speak_every_language_the_admin_ships() -> None:
    admin = sorted(p.parent.name for p in (ROOT / "frontend" / "src" / "i18n").glob("*/admin.json"))
    assert admin, "no translated admin found"
    for name in ("big-number", "light-switch"):
        read = manifest.parse((EXAMPLES / name / "manifest.json").read_bytes())
        for tag in admin:
            words = read.translations[tag]
            assert words.name and words.description
            assert set(words.labels) == {slot.slot for slot in read.entities}
    # The light switch's own words on the glass (big number draws no words of its own).
    js = (EXAMPLES / "light-switch" / "tile.js").read_text()
    for tag in admin:
        assert f"{tag}: {{" in js


@pytest.mark.adversarial
def test_a_manifest_nested_to_take_the_reader_down_is_refused_with_a_sentence() -> None:
    with pytest.raises(manifest.ManifestError):
        manifest.parse(b"[" * (manifest.MAX_MANIFEST_BYTES - 1))
    with pytest.raises(manifest.ManifestError):
        manifest.parse(b'{"schema":' + b"[" * 15_000)


def _zip_with(change) -> bytes:
    """A good package's zip, with one member's record changed in place."""
    data = bytearray(zipped({"manifest.json": package.canonical_manifest(raw()),
                             "tile.js": b"homeframe.ready(function () {});" * 4}))
    change(data)
    return bytes(data)


@pytest.mark.adversarial
def test_a_zip_that_is_encrypted_damaged_or_oddly_packed_is_refused_with_a_sentence() -> None:
    """Each of these raised something other than "not a zip" inside the reader
    and reached the admin as a server error."""

    def encrypted(data: bytearray) -> None:
        # The "encrypted" bit of the general purpose flags, in the local header
        # and in the directory entry of every member.
        for signature, offset in ((b"PK\x03\x04", 6), (b"PK\x01\x02", 8)):
            at = data.find(signature)
            while at != -1:
                data[at + offset] |= 0x01
                at = data.find(signature, at + 4)

    def unknown_method(data: bytearray) -> None:
        for signature, offset in ((b"PK\x03\x04", 8), (b"PK\x01\x02", 10)):
            at = data.find(signature)
            while at != -1:
                data[at + offset:at + offset + 2] = (99).to_bytes(2, "little")
                at = data.find(signature, at + 4)

    def bad_checksum(data: bytearray) -> None:
        at = data.find(b"homeframe.ready")
        data[at] ^= 0xFF

    for change in (encrypted, unknown_method, bad_checksum):
        with pytest.raises(package.PackageRefused):
            package.read(_zip_with(change))

    # A deflate stream cut short.
    whole = io.BytesIO()
    with zipfile.ZipFile(whole, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("manifest.json", package.canonical_manifest(raw()))
        archive.writestr("tile.js", bytes(range(256)) * 64)
    data = bytearray(whole.getvalue())
    at = data.find(b"tile.js") + len(b"tile.js")
    data[at + 8:at + 40] = b"\xff" * 32
    with pytest.raises(package.PackageRefused):
        package.read(bytes(data))


@pytest.mark.adversarial
def test_the_store_takes_no_id_or_hash_with_a_line_end_after_it(tmp_path: Path) -> None:
    """`$` in a Python pattern also matches before a trailing newline."""
    store = TileStore(tmp_path / "custom_tiles")
    tile = pack()
    store.install(tile)
    assert store.get("desk-lamp\n", tile.hash) is None
    assert store.get("desk-lamp", tile.hash + "\n") is None
    assert store.remove("desk-lamp", tile.hash + "\n") is False
    assert package.re_hash(tile.hash + "\n") is False
    assert store.get("desk-lamp", tile.hash) is not None


def _house(facts: dict[str, Fact], groups: dict[str, list[str]]):
    return (lambda entity: facts.get(entity)), (lambda entity: groups.get(entity))


@pytest.mark.adversarial
def test_a_group_with_a_garage_door_in_it_is_never_switched_by_a_tile() -> None:
    """"All covers" is a cover like any other to look at, and opens the garage:
    a group is every one of its members, however deep."""
    tile = pack(entities=[{"slot": "blinds", "label": "Blinds", "domains": ["cover", "switch"],
                           "actions": ["cover.open_cover", "switch.toggle"]}])
    facts, members = _house(
        {
            "cover.all_covers": Fact(domain="cover", name="All covers"),
            "cover.downstairs": Fact(domain="cover", name="Downstairs"),
            "cover.kitchen_blind": Fact(domain="cover", device_class="blind", name="Kitchen"),
            "cover.car_port": Fact(domain="cover", device_class="garage", name="Car port"),
            "cover.only_blinds": Fact(domain="cover", name="Blinds"),
            "switch.everything": Fact(domain="switch", name="Everything"),
            "switch.kettle": Fact(domain="switch", name="Kettle"),
        },
        {
            "cover.all_covers": ["cover.kitchen_blind", "cover.downstairs"],
            "cover.downstairs": ["cover.car_port"],            # a group in a group
            "cover.only_blinds": ["cover.kitchen_blind"],
            "switch.everything": ["switch.kettle", "Switch.Front_Gate "],
            "switch.kettle": ["switch.everything"],            # a loop ends
        },
    )

    def refused(entity_id: str, action: str) -> tuple[bool, bool]:
        placement = placed(tile, entities={"blinds": entity_id}, actions={"blinds": [action]})
        domain, _, service = action.partition(".")
        at_publish = grants.placement_issues(placement, tile, facts, members)
        at_call = grants.check_call(placement, tile, facts, domain=domain, service=service,
                                    service_data={}, target={"entity_id": entity_id},
                                    members=members)
        return bool(at_publish), bool(at_call)

    assert refused("cover.all_covers", "cover.open_cover") == (True, True)
    assert refused("switch.everything", "switch.toggle") == (True, True)
    assert refused("cover.only_blinds", "cover.open_cover") == (False, False)
    # The sentence names the member, so the admin knows why.
    placement = placed(tile, entities={"blinds": "cover.all_covers"},
                       actions={"blinds": ["cover.open_cover"]})
    assert "cover.car_port" in grants.placement_issues(placement, tile, facts, members)[0]
    # Without the members (the check as it was): the group passed.
    assert grants.placement_issues(placement, tile, facts) == []


def test_a_groups_members_are_read_off_its_state() -> None:
    states = {
        "cover.all": {"state": "open", "attributes": {"entity_id": ["cover.a", " Cover.B "]}},
        "light.one": {"state": "on", "attributes": {"entity_id": "light.two"}},
        "light.plain": {"state": "on", "attributes": {"brightness": 3}},
        "light.odd": {"state": "on", "attributes": {"entity_id": {"not": "a list"}}},
    }
    members = grants.members_from(states)
    assert members("cover.all") == ["cover.a", "cover.b"]
    assert members("light.one") == ["light.two"]
    assert members("light.plain") is None
    assert members("light.odd") is None
    assert members("light.unknown") is None
    assert grants.members_from(None)("cover.all") is None


def test_what_only_a_tile_commands_is_named_for_the_socket() -> None:
    """An entity on the board only because a tile was given an action on it:
    the socket lets that tile's calls through for it and nobody else's."""
    from homeframe.models.dashboard import custom_tile_only

    tile = pack()
    record = window_board("kitchen", tiles=lights("light.kitchen_main"))
    assert custom_tile_only(Dashboard.model_validate(record)) == set()
    record["custom_tiles"] = [
        placed(tile).model_dump(),
        # Bound to what the board's own tiles already switch: not the tile's alone.
        placed(tile, id="tile2", entities={"lamp": "light.kitchen_main",
                                           "reading": "sensor.t"}).model_dump(),
    ]
    board = Dashboard.model_validate(record)
    assert custom_tile_only(board) == {"light.desk"}
    assert "light.desk" in control_scope(board)[0]


@pytest.mark.adversarial
def test_a_group_too_large_to_walk_is_refused_not_passed() -> None:
    from homeframe.tiles.grants import sensitive_reach

    many = [f"light.lamp_{n}" for n in range(400)]
    reach = sensitive_reach("light.all", lambda _e: None,
                            lambda e: [*many, "lock.front"] if e == "light.all" else None)
    assert reach is not None
