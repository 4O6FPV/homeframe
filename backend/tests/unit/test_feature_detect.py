"""The detector runtime (homeframe/features/detect.py) and the feature states.

Detection only reads what the server already holds, so these run against a
fake context: a Home Assistant registry with a few entities, the connection
records, the screens. The rule under test throughout: a check that cannot be
told from here never counts against a dependency.
"""

from __future__ import annotations

import time
from types import SimpleNamespace
from typing import Any

import pytest

from homeframe.core.forwarded import ProxyEvidence
from homeframe.features import detect, registry
from homeframe.features.gates import NeedState, feature_state, need_state
from homeframe.features.help import articles


def entity(entity_id: str, platform: str = "", device_class: str | None = None) -> SimpleNamespace:
    return SimpleNamespace(
        entity_id=entity_id,
        domain=entity_id.split(".")[0],
        platform=platform,
        device_class=device_class,
        disabled=False,
    )


class FakeRegistry:
    is_synced = True

    def __init__(self, entities: list[SimpleNamespace]) -> None:
        self.entities = entities

    def search(self, domains: list[str] | None = None, **_: Any) -> list[SimpleNamespace]:
        return [e for e in self.entities if not domains or e.domain in domains]


def fake_ctx(
    entities: list[SimpleNamespace] | None = None,
    *,
    connected: bool = True,
    version: str = "2026.11.1",
    **over: Any,
) -> SimpleNamespace:
    # `is_configured` is a property on every real store.
    none = SimpleNamespace(is_configured=False, get=lambda: None)
    ctx = SimpleNamespace(
        registry=FakeRegistry(entities or []),
        ha=SimpleNamespace(
            is_connected=connected, info=lambda: SimpleNamespace(ha_version=version)
        ),
        ha_config=SimpleNamespace(is_configured=True),
        mqtt_config=none,
        frigate_config=none,
        music_config=none,
        overseerr_config=none,
        mealie_config=none,
        immich_config=SimpleNamespace(url=lambda: ""),
        proxy_signin=SimpleNamespace(get=lambda: SimpleNamespace(enabled=False)),
        mqtt=SimpleNamespace(connected=False),
        frigate=SimpleNamespace(cached_cameras=lambda: None),
        settings=SimpleNamespace(
            trusted_local_cidrs="", trusted_proxy_ips="", allowed_hosts_list=[]
        ),
        seasons=SimpleNamespace(store=SimpleNamespace(plex_url=lambda: "", plex_token=lambda: "")),
        ha_hooks=SimpleNamespace(get=lambda: SimpleNamespace(scripts={})),
        panels=SimpleNamespace(list=lambda: [], list_rooms=lambda: []),
        people=SimpleNamespace(list=lambda: []),
        api_tokens=SimpleNamespace(list=lambda: []),
        proxy_evidence=ProxyEvidence(),
    )
    for key, value in over.items():
        setattr(ctx, key, value)
    return ctx


def state(ctx: SimpleNamespace, dep_id: str, screens: list | None = None) -> detect.DependencyState:
    reg = registry.load()
    return detect.evaluate(
        detect.Probe(ctx=ctx, screens=screens), dep_id, reg.dependencies[dep_id].detect
    )


def test_music_assistant_in_home_assistant_is_found_by_its_players_platform() -> None:
    ctx = fake_ctx([entity("media_player.kitchen", platform="music_assistant")])
    assert state(ctx, "ha_music_assistant").state == "working"
    assert state(fake_ctx(), "ha_music_assistant").state == "missing"


def test_home_assistant_reads_working_when_connected_and_new_enough() -> None:
    assert state(fake_ctx(), "home_assistant").state == "working"
    assert state(fake_ctx(connected=False), "home_assistant").state == "found"
    assert state(fake_ctx(version="2023.1.0"), "home_assistant").state == "not_working"


def test_a_check_that_cannot_be_told_never_counts_against_it() -> None:
    # Frigate's face recognition: "found" needs Frigate's raw config, which the
    # server does not keep. Not a failure: the state is what could be told.
    found = state(fake_ctx(), "frigate_face_recognition")
    assert found.checked is False
    assert found.state in detect.STATES


def test_a_service_record_saved_but_not_answering_reads_not_working_from_the_board() -> None:
    # The status board's shape (core/dependency_status.py, on graceful-degrade).
    pushed = SimpleNamespace(
        state="degraded",
        message="The broker refused the sign-in.",
        fix="Check the password.",
        since=1.0,
    )
    board = SimpleNamespace(get=lambda key: pushed if key == "mqtt" else None)
    ctx = fake_ctx(
        [entity("sensor.broker", platform="mqtt")],
        mqtt_config=SimpleNamespace(is_configured=True, get=lambda: None),
        mqtt=SimpleNamespace(connected=True),
        status=board,
    )
    found = state(ctx, "mqtt_broker")
    assert found.state == "not_working"
    assert found.message == "The broker refused the sign-in."
    assert found.fix == "Check the password."


def test_screens_by_kind() -> None:
    screens = [{"kind": "tv", "status": {"state": "ok"}}]
    assert state(fake_ctx(), "android_tv", screens).state == "working"
    assert state(fake_ctx(), "android_tv", []).state == "missing"


def test_a_request_through_the_trusted_proxy_makes_the_reverse_proxy_working() -> None:
    evidence = ProxyEvidence()
    ctx = fake_ctx(
        settings=SimpleNamespace(
            trusted_local_cidrs="", trusted_proxy_ips="10.0.0.1", allowed_hosts_list=[]
        ),
        proxy_evidence=evidence,
    )
    # Opened at home, straight to the port: set up, not checked; never "not working".
    lan = state(ctx, "reverse_proxy")
    assert (lan.state, lan.checked) == ("configured", False)
    evidence.note_proxied({"headers": [(b"x-forwarded-proto", b"https")]})
    assert state(ctx, "reverse_proxy").state == "working"


def test_not_set_up_without_a_way_to_see_it_never_claims_found() -> None:
    # A clean install: no reverse proxy configured, and nothing in the registry
    # can tell whether one exists. The admin must say "Not set up", not "Found".
    fresh = state(fake_ctx(), "reverse_proxy")
    assert fresh.state == "found" and fresh.presence_known is False
    assert fresh.public()["presence_known"] is False
    # A dependency with a `found` stage that passed keeps saying so.
    seen = state(fake_ctx(connected=False), "home_assistant")
    assert seen.state == "found" and seen.presence_known is True
    assert "presence_known" not in seen.public()


@pytest.mark.parametrize("dep_id", sorted(registry.load().dependencies))
def test_every_dependency_evaluates_on_an_empty_house(dep_id: str) -> None:
    found = state(fake_ctx(connected=False), dep_id, screens=[])
    assert found.state in detect.STATES


def _missing(dep_id: str) -> detect.DependencyState:
    return detect.DependencyState(dep_id, "missing")


@pytest.mark.parametrize("feature_id", sorted(registry.load().features))
def test_every_feature_says_what_it_needs_when_a_need_is_missing(feature_id: str) -> None:
    """§16.2's test: each need missing renders its sentence and a help link,
    never an error and never silence."""
    reg = registry.load()
    feature = reg.features[feature_id]
    probe = detect.Probe(ctx=fake_ctx())
    help_names = set(articles())
    for need in feature.needs:
        deps = {dep_id: _missing(dep_id) for dep_id in reg.dependencies}
        ns = (
            need_state(probe, need, deps)
            if not need.detect
            else NeedState(need, _missing(need.ids[0]))
        )
        assert not ns.satisfied
        sentence = need.explanation or reg.dependencies[ns.best.id].what_it_is
        assert sentence, f"{feature_id}: a need with nothing to say"
        article = need.help_article or reg.dependencies[ns.best.id].help_article
        if help_names:
            assert article in help_names, f"{feature_id}: help {article!r} is not an article"
        # A missing optional extra is not a shortfall: the house may not want it.
        assert feature_state([ns]) == ("unavailable" if need.required else "ready")


def test_every_status_board_key_names_a_registry_dependency() -> None:
    deps = registry.load().dependencies
    for board_key, dep_id in detect.BOARD_TO_DEPENDENCY.items():
        assert dep_id in deps, f"status board key {board_key!r} maps to unknown {dep_id!r}"
    assert len(set(detect.BOARD_TO_DEPENDENCY.values())) == len(detect.BOARD_TO_DEPENDENCY)


# --- Frigate face recognition --------------------------------------------------
#
# A house shaped like one that uses it: face recognition on in Frigate's
# config, two faces in the library (and Frigate's own "train" folder), and two
# person entities whose names are those faces. Made-up names.


def _faces_ctx(face_names: list[str] | None, people: list[Any] | None = None,
               persons: tuple[str, ...] = ("person.alex", "person.sam")) -> SimpleNamespace:
    return fake_ctx(
        [entity(p) for p in persons],
        frigate=SimpleNamespace(
            cached_cameras=lambda: [object()],
            config_raw={"face_recognition": {"enabled": True}},
            face_names=face_names,
        ),
        people=SimpleNamespace(list=lambda: list(people or [])),
    )


def test_faces_in_frigate_s_library_that_are_the_household_read_working() -> None:
    found = state(_faces_ctx(["Alex", "Sam"]), "frigate_face_recognition")
    assert (found.state, found.checked) == ("working", True)


def test_greeting_by_name_is_ready_for_that_house() -> None:
    reg = registry.load()
    ctx = _faces_ctx(["Alex", "Sam"])
    ctx.mqtt_config = SimpleNamespace(is_configured=True,
                                      get=lambda: SimpleNamespace(frigate_prefix="frigate"))
    ctx.mqtt = SimpleNamespace(connected=True, heard={"frigate": time.time()})
    ctx.frigate.config_raw["mqtt"] = {"enabled": True}
    probe = detect.Probe(ctx=ctx)
    deps = detect.dependency_states(probe, reg)
    needs = [need_state(probe, n, deps) for n in reg.features["greeting_by_name"].needs]
    assert feature_state(needs) == "ready"


def test_a_face_name_set_in_people_matches_a_library_name_of_another_spelling() -> None:
    record = SimpleNamespace(id="person_alex", entity_id="person.alex", frigate_face="Lex")
    found = state(_faces_ctx(["lex"], [record], persons=("person.alex",)),
                  "frigate_face_recognition")
    assert found.state == "working"


def test_an_empty_face_library_is_found_not_set_up() -> None:
    found = state(_faces_ctx([]), "frigate_face_recognition")
    assert (found.state, found.checked) == ("found", True)


def test_faces_nobody_in_the_household_is_read_not_working() -> None:
    found = state(_faces_ctx(["Visitor"]), "frigate_face_recognition")
    assert (found.state, found.checked) == ("not_working", True)


def test_a_face_library_not_read_yet_is_not_a_failure() -> None:
    found = state(_faces_ctx(None), "frigate_face_recognition")
    assert (found.state, found.checked) == ("found", False)


async def test_the_frigate_client_reads_the_face_library_without_the_training_folder() -> None:
    from homeframe.frigate.client import FrigateClient

    client = FrigateClient(SimpleNamespace())

    async def answer(method: str, path: str, **_: Any) -> Any:
        assert (method, path) == ("GET", "/api/faces")
        return SimpleNamespace(status_code=200, json=lambda: {
            "Alex": ["a.webp"], "Sam": ["b.webp"], "train": ["c.webp"], "Empty": []})

    client._request = answer  # type: ignore[method-assign]
    assert await client.refresh_faces() == ["Alex", "Sam"]


async def test_a_face_library_read_that_fails_keeps_the_last_one() -> None:
    from homeframe.frigate.client import FrigateClient, FrigateError

    client = FrigateClient(SimpleNamespace())
    client.face_names = ["Alex"]
    client._last_error = "the cameras' own error"
    asked: list[bool] = []

    async def fail(*_: Any, track_error: bool = True, **__: Any) -> Any:
        asked.append(track_error)
        raise FrigateError("down")

    client._request = fail  # type: ignore[method-assign]
    assert await client.refresh_faces() == ["Alex"]
    # A side read: the cameras' error is not the library's to set or clear.
    assert asked == [False]
    assert client.last_error == "the cameras' own error"


async def test_a_side_read_leaves_the_cameras_error_alone(monkeypatch) -> None:
    import httpx

    from homeframe.frigate.client import FrigateClient, FrigateError

    config = SimpleNamespace(get=lambda: SimpleNamespace(base_url="http://frigate.test"),
                             credentials=lambda: None)
    client = FrigateClient(config)
    client._last_error = "Frigate returned 502"

    def answer(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503 if request.url.path == "/api/faces" else 200, json={})

    real = httpx.AsyncClient
    monkeypatch.setattr("homeframe.frigate.client.httpx.AsyncClient",
                        lambda **kw: real(transport=httpx.MockTransport(answer), **kw))
    with pytest.raises(FrigateError):
        await client._request("GET", "/api/faces", track_error=False)
    assert client.last_error == "Frigate returned 502"
    await client._request("GET", "/api/config")
    assert client.last_error is None
