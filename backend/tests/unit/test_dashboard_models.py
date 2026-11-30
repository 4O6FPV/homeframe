"""Dashboard/profile models — FR-B-2, FR-HA-6 entity extraction."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from homeframe.models.dashboard import (
    ActionConfig,
    Dashboard,
    Page,
    VisibilityCondition,
    WidgetActions,
    WidgetInstance,
    collect_entity_ids,
    control_scope,
)
from homeframe.models.profile import DeviceProfile, default_profiles


def widget(widget_id: str = "w1", **kwargs) -> WidgetInstance:
    return WidgetInstance(id=widget_id, type="light", x=0, y=0, w=4, h=2, **kwargs)


def dashboard(*widgets: WidgetInstance, **kwargs) -> Dashboard:
    return Dashboard(
        id="kitchen",
        name="Kitchen",
        profile_id="pi-15in-1080p",
        pages=[Page(id="home", name="Home", widgets=list(widgets))],
        **kwargs,
    )


# --- device profiles (FR-B-2) ---------------------------------------------


def test_default_presets_cover_the_required_devices() -> None:
    ids = {p.id for p in default_profiles()}
    assert ids == {"pi-15in-1080p", "small-5in", "tv-35in-4k", "iphone", "ipad"}


def test_preset_dimensions_are_exact() -> None:
    """FR-B-2: selecting a profile resizes the canvas to exact pixels."""
    by_id = {p.id: p for p in default_profiles()}
    assert (by_id["pi-15in-1080p"].width, by_id["pi-15in-1080p"].height) == (1920, 1080)
    assert (by_id["small-5in"].width, by_id["small-5in"].height) == (800, 480)
    assert (by_id["tv-35in-4k"].width, by_id["tv-35in-4k"].height) == (3840, 2160)


def test_orientation_is_derived_not_trusted() -> None:
    """A profile must not claim portrait while being 1920x1080."""
    profile = DeviceProfile(id="p", name="P", width=1920, height=1080, orientation="portrait")
    assert profile.orientation == "landscape"

    portrait = DeviceProfile(id="q", name="Q", width=1080, height=1920, orientation="landscape")
    assert portrait.orientation == "portrait"


def test_phone_presets_carry_safe_area() -> None:
    iphone = next(p for p in default_profiles() if p.id == "iphone")
    assert iphone.safe_area.top > 0
    assert iphone.safe_area.bottom > 0


@pytest.mark.adversarial
@pytest.mark.parametrize(
    "kwargs",
    [
        {"width": 0},
        {"width": 99999},
        {"height": -1},
        {"scale": 0.0},
        {"scale": 100.0},
        {"id": "../evil"},
        {"id": ""},
        {"name": ""},
    ],
)
def test_invalid_profiles_rejected(kwargs: dict) -> None:
    base = {"id": "p", "name": "P", "width": 800, "height": 480}
    with pytest.raises(ValidationError):
        DeviceProfile(**{**base, **kwargs})


# --- widget / dashboard validation ----------------------------------------


def test_dashboard_roundtrips_through_its_record() -> None:
    original = dashboard(widget(config={"entity_id": "light.kitchen_main"}))
    restored = Dashboard.model_validate(original.to_record())
    assert restored == original


def test_widget_count_spans_pages() -> None:
    board = Dashboard(
        id="d",
        name="D",
        profile_id="p",
        pages=[
            Page(id="a", name="A", widgets=[widget("w1"), widget("w2")]),
            Page(id="b", name="B", widgets=[widget("w3")]),
        ],
    )
    assert board.widget_count == 3


@pytest.mark.adversarial
def test_duplicate_widget_ids_rejected() -> None:
    """Duplicates would make the entity→widget registry ambiguous."""
    with pytest.raises(ValidationError, match="Duplicate widget id"):
        Page(id="p", name="P", widgets=[widget("same"), widget("same")])


@pytest.mark.adversarial
def test_duplicate_page_ids_rejected() -> None:
    with pytest.raises(ValidationError, match="Duplicate page id"):
        Dashboard(
            id="d",
            name="D",
            profile_id="p",
            pages=[Page(id="same", name="A"), Page(id="same", name="B")],
        )


@pytest.mark.adversarial
@pytest.mark.parametrize(
    "entity_id",
    ["not-an-entity", "UPPER.case", "light.", ".kitchen", "light..x", "light kitchen", ""],
)
def test_malformed_entity_ids_rejected(entity_id: str) -> None:
    with pytest.raises(ValidationError):
        VisibilityCondition(entity_id=entity_id)


@pytest.mark.adversarial
def test_widget_geometry_bounds_enforced() -> None:
    """Huge values must not reach a render pass."""
    for bad in ({"w": 0}, {"h": 0}, {"x": -1}, {"w": 100000}, {"y": 999999}):
        with pytest.raises(ValidationError):
            WidgetInstance(id="w", type="light", **{"x": 0, "y": 0, "w": 4, "h": 2, **bad})


@pytest.mark.adversarial
def test_page_widget_limit_enforced() -> None:
    too_many = [widget(f"w{i}") for i in range(501)]
    with pytest.raises(ValidationError):
        Page(id="p", name="P", widgets=too_many)


# --- entity extraction (FR-HA-6) ------------------------------------------


def test_collects_entities_from_widget_config() -> None:
    board = dashboard(
        widget("w1", config={"entity_id": "light.kitchen_main"}),
        widget("w2", config={"entity": "switch.kettle"}),
        widget("w3", config={"entities": ["sensor.a", "sensor.b"]}),
    )
    assert collect_entity_ids(board) == {
        "light.kitchen_main",
        "switch.kettle",
        "sensor.a",
        "sensor.b",
    }


def test_collects_camera_activity_companions() -> None:
    """#112: the tile glows on these, so they must be in the subscription
    scope like any entity the widget displays."""
    board = dashboard(
        widget(
            "w1",
            config={
                "camera": "frontdoor",
                "motion_entity": "binary_sensor.frontdoor_motion",
                "person_entity": "binary_sensor.frontdoor_person_occupancy",
                "sound_entities": [
                    "binary_sensor.frontdoor_bark_sound",
                    "binary_sensor.frontdoor_speech_sound",
                ],
            },
        )
    )
    assert collect_entity_ids(board) == {
        "binary_sensor.frontdoor_motion",
        "binary_sensor.frontdoor_person_occupancy",
        "binary_sensor.frontdoor_bark_sound",
        "binary_sensor.frontdoor_speech_sound",
    }


def test_collects_the_media_centers_cast_targets() -> None:
    """#111: the "play on…" picker shows each TV's live state, so the targets
    must stream to the panel like anything else the widget displays."""
    board = dashboard(
        widget(
            "w1",
            config={
                "entity_id": "media_player.plex_office_tv",
                "cast_targets": [
                    "media_player.office_tv",
                    "media_player.living_room_tv",
                ],
            },
        )
    )
    assert collect_entity_ids(board) == {
        "media_player.plex_office_tv",
        "media_player.office_tv",
        "media_player.living_room_tv",
    }


def test_collects_entities_from_actions() -> None:
    """An entity reachable only via a tap action still needs live state."""
    board = dashboard(
        widget(
            "w1",
            config={"entity_id": "light.a"},
            actions=WidgetActions(
                tap=ActionConfig(action="call-service", entity_id="script.b"),
                hold=ActionConfig(
                    action="call-service",
                    service="light.turn_on",
                    target={"entity_id": ["light.c", "light.d"]},
                ),
            ),
        )
    )
    assert collect_entity_ids(board) == {"light.a", "script.b", "light.c", "light.d"}


def test_collects_entities_from_visibility_conditions() -> None:
    board = dashboard(
        widget(
            "w1",
            config={"entity_id": "light.a"},
            visibility=[VisibilityCondition(entity_id="input_boolean.kids_asleep", state="off")],
        )
    )
    assert collect_entity_ids(board) == {"light.a", "input_boolean.kids_asleep"}


def test_collects_camera_background_entity() -> None:
    board = dashboard(
        widget("w1", config={"entity_id": "light.a"}),
        background={"kind": "camera", "value": "camera.front_door"},
    )
    assert "camera.front_door" in collect_entity_ids(board)


def test_collects_nested_config_entities() -> None:
    board = dashboard(
        widget("w1", config={"rows": [{"columns": [{"entity_id": "sensor.deep"}]}]})
    )
    assert collect_entity_ids(board) == {"sensor.deep"}


def test_collects_the_windows_car() -> None:
    """The People sheet's car rows read "—" on every wall: its keys were never walked."""
    board = dashboard(widget("w1", config={"car": {
        "name": "Car", "battery": "sensor.car_battery_level", "lock": "lock.car_lock",
        "location": "device_tracker.car_location",
    }}))
    assert collect_entity_ids(board) == {
        "sensor.car_battery_level", "lock.car_lock", "device_tracker.car_location",
    }


def test_collects_the_windows_rooms_and_the_doors_lockout() -> None:
    """A house-menu room's lights, blinds, fan, readings, scenes and TV, and the
    garage remotes' lockout: each a control the panel may use, so in its scope."""
    board = dashboard(
        widget(
            "w1",
            config={
                "rooms": [
                    {
                        "label": "Office",
                        "lights": ["light.office_lights", "light.office_office_wall_lights"],
                        "covers": ["cover.office_blind"],
                        "fans": ["fan.office"],
                        "sensors": ["sensor.office_temperature"],
                        "scenes": [{"entity": "scene.office_off", "label": "Off"}],
                        "media": [{"entity": "media_player.office_tv_2", "tv_room": "office"}],
                    }
                ],
                "locks": {
                    "entities": ["lock.front"],
                    "lockouts": {"entities": ["lock.garage_door_lock"]},
                },
                "people": {
                    "entities": ["person.g"],
                    "phones": [{"person": "person.g", "entity": "sensor.g_battery_level"}],
                },
            },
        )
    )
    assert collect_entity_ids(board) == {
        "light.office_lights", "light.office_office_wall_lights", "cover.office_blind",
        "fan.office", "sensor.office_temperature", "scene.office_off",
        "media_player.office_tv_2", "lock.front", "lock.garage_door_lock",
        "person.g", "sensor.g_battery_level",
    }


def test_scopes_to_a_single_page() -> None:
    """FR-HA-6 subscribes per loaded page, not the whole dashboard."""
    board = Dashboard(
        id="d",
        name="D",
        profile_id="p",
        pages=[
            Page(id="home", name="Home", widgets=[widget("w1", config={"entity_id": "light.a"})]),
            Page(id="cams", name="Cams", widgets=[widget("w2", config={"entity_id": "camera.b"})]),
        ],
    )
    assert collect_entity_ids(board, page_id="home") == {"light.a"}
    assert collect_entity_ids(board, page_id="cams") == {"camera.b"}
    assert collect_entity_ids(board) == {"light.a", "camera.b"}


def test_exact_subscription_scope_for_twelve_entities() -> None:
    """The FR-HA-6 acceptance criterion, stated literally."""
    widgets = [
        widget(f"w{i}", config={"entity_id": f"light.fixture_{i}"}) for i in range(12)
    ]
    assert len(collect_entity_ids(dashboard(*widgets))) == 12


def test_non_entity_strings_are_not_collected() -> None:
    """A free-text label containing a dot must not become a subscription."""
    board = dashboard(
        widget("w1", config={"title": "Kitchen. Lights.", "entity_id": "light.a"})
    )
    assert collect_entity_ids(board) == {"light.a"}


@pytest.mark.adversarial
def test_deeply_nested_config_is_bounded() -> None:
    """Pathological nesting must terminate, not recurse forever."""
    nested: dict = {"entity_id": "light.buried"}
    for _ in range(200):
        nested = {"child": nested}
    board = dashboard(widget("w1", config=nested))
    assert collect_entity_ids(board) == set()  # beyond the depth bound, safely ignored


def test_empty_dashboard_has_no_entities() -> None:
    assert collect_entity_ids(dashboard()) == set()


# --- performance tiers (NFR-1) ---------------------------------------------


def test_auto_resolves_the_tier_from_the_device_class() -> None:
    """A dashboard should render richly on hardware that can afford it and
    plainly on hardware that cannot, without the author choosing."""
    from homeframe.models.profile import DeviceProfile

    def profile(device_class: str) -> DeviceProfile:
        return DeviceProfile(id="p", name="p", width=800, height=480,
                             device_class=device_class)

    assert profile("tv").resolved_tier == "high"
    assert profile("pi-hdmi").resolved_tier == "high"
    assert profile("tablet").resolved_tier == "standard"
    assert profile("phone").resolved_tier == "standard"


def test_an_unrecognised_device_class_gets_the_conservative_tier() -> None:
    """An over-rich panel that stutters is a worse first impression than a
    plain one that does not."""
    from homeframe.models.profile import _TIER_BY_CLASS

    assert _TIER_BY_CLASS.get("other") == "standard"


def test_an_explicit_tier_wins_over_the_device_class() -> None:
    from homeframe.models.profile import DeviceProfile

    pinned = DeviceProfile(id="p", name="p", width=800, height=480,
                           device_class="pi-hdmi", performance_tier="low")
    assert pinned.resolved_tier == "low"


def test_the_small_panel_preset_is_pinned_low() -> None:
    """That profile exists for the small screens driven by a Pi Zero, where
    `pi-hdmi` would resolve to `high` on the strength of the display alone —
    but the display is not the thing rendering."""
    from homeframe.models.profile import default_profiles

    small = next(p for p in default_profiles() if p.id == "small-5in")
    assert small.resolved_tier == "low"


def test_the_large_presets_are_high() -> None:
    from homeframe.models.profile import default_profiles

    for profile_id in ("pi-15in-1080p", "tv-35in-4k"):
        profile = next(p for p in default_profiles() if p.id == profile_id)
        assert profile.resolved_tier == "high", profile_id


class TestAmbientEntitiesAreSubscribed:
    """The resting screen's entities reach the subscription.

    They never did: `collect_entity_ids` walked widgets and the background, so
    ambient lived off whatever the board's widgets happened to subscribe. A
    dashboard with no weather *widget* had a resting screen whose weather never
    updated — same shape as every "works by coincidence" bug this project has
    shipped, and the calendars would have joined it.
    """

    def _board(self, **ambient):
        from homeframe.models.dashboard import Ambient, Dashboard

        return Dashboard(
            id="x", name="X", profile_id="p",
            pages=[{"id": "home", "name": "Home", "widgets": []}],
            ambient=Ambient(**ambient),
        )

    def test_collects_weather_people_and_calendars(self):
        from homeframe.models.dashboard import collect_entity_ids

        board = self._board(
            weather="weather.forecast_home",
            people=["person.alex", "person.sam"],
            calendars=["calendar.family", "calendar.alex_example_com"],
        )
        ids = collect_entity_ids(board)
        assert "weather.forecast_home" in ids
        assert "person.alex" in ids
        assert "calendar.family" in ids
        assert "calendar.alex_example_com" in ids

    def test_collects_the_inside_thermometer_too(self):
        # The artifact's resting face reads outside and inside side by side.
        # A reading that is never subscribed is a number frozen at whatever it
        # was when the panel booted — which looks exactly like a working one.
        from homeframe.models.dashboard import collect_entity_ids

        board = self._board(inside="sensor.kitchen_window_air_conditioner_temperature")
        assert "sensor.kitchen_window_air_conditioner_temperature" in collect_entity_ids(board)

    def test_rejects_a_non_entity_string_rather_than_subscribing_garbage(self):
        from homeframe.models.dashboard import collect_entity_ids

        board = self._board(weather="not an entity", inside="nor this",
                            calendars=["also nonsense"])
        ids = collect_entity_ids(board)
        assert "not an entity" not in ids
        assert "nor this" not in ids
        assert "also nonsense" not in ids

    def test_an_unconfigured_ambient_adds_nothing(self):
        from homeframe.models.dashboard import collect_entity_ids

        assert collect_entity_ids(self._board()) == set()


class TestAmbientLightSensorIsSubscribed:
    """The phase's light sensor joins the board's own subscription.

    Same lesson as the resting screen: an entity the board depends on must be
    collected by `collect_entity_ids`, not borrowed from whichever widget
    happens to also reference it.
    """

    def _board(self, sensor):
        from homeframe.models.dashboard import Dashboard

        return Dashboard(
            id="x", name="X", profile_id="p",
            pages=[{"id": "home", "name": "Home", "widgets": []}],
            ambient_light_entity=sensor,
        )

    def test_the_sensor_is_collected(self):
        from homeframe.models.dashboard import collect_entity_ids

        ids = collect_entity_ids(self._board("sensor.kitchen_illuminance"))
        assert "sensor.kitchen_illuminance" in ids

    def test_no_sensor_collects_nothing_extra(self):
        from homeframe.models.dashboard import collect_entity_ids

        assert collect_entity_ids(self._board(None)) == set()

    def test_garbage_is_not_subscribed(self):
        from homeframe.models.dashboard import collect_entity_ids

        assert collect_entity_ids(self._board("not an entity")) == set()


class TestTheNightTierIsAuthorable:
    """The whole tier was schema-complete and unreachable.

    `phases` defaulted to [day, evening] and nothing wrote it, so `resolvePhase`
    could never return `night` on any board in the house — which made the
    `data-night` board treatment, the `.hd-night` face and every one of the
    validated `night_buttons` dead code. These pin the record end of it: the
    fields exist, they survive a round trip, and the constraints that keep the
    2am screen small are enforced at the boundary rather than in the runtime.
    """

    def _board(self, **kwargs):
        from homeframe.models.dashboard import Dashboard

        return Dashboard(
            id="bedroom", name="Bedroom", profile_id="p",
            pages=[{"id": "home", "name": "Home", "widgets": []}],
            **kwargs,
        )

    def test_a_board_can_enable_all_three_phases(self):
        board = self._board(phases=["day", "evening", "night"])
        assert board.phases == ["day", "evening", "night"]

    def test_phases_come_back_in_the_order_a_day_runs(self):
        # A board that lists them backwards still behaves, and the admin renders
        # them sensibly rather than in whatever order somebody ticked.
        assert self._board(phases=["night", "day"]).phases == ["day", "night"]

    def test_a_board_with_no_phases_is_refused_at_the_boundary(self):
        # Silently defaulting would hide the mistake; refusing says which field
        # is wrong while somebody is still looking at it.
        with pytest.raises(ValidationError):
            self._board(phases=[])

    def test_the_night_face_survives_a_round_trip(self):
        from homeframe.models.dashboard import Dashboard

        board = self._board(
            phases=["day", "evening", "night"],
            ambient={
                "night_buttons": [
                    {"label": "Lamp", "entity_id": "light.bedside", "action": {}},
                    {"label": "Front door", "entity_id": "lock.front", "action": {}},
                ]
            },
        )
        restored = Dashboard.model_validate(board.to_record())
        assert [b.label for b in restored.ambient.night_buttons] == ["Lamp", "Front door"]
        assert restored.phases == ["day", "evening", "night"]

    def test_a_fifth_night_button_is_refused(self):
        # Pressed in the dark by somebody half awake; a fifth is one nobody finds.
        with pytest.raises(ValidationError):
            self._board(ambient={
                "night_buttons": [
                    {"label": f"B{index}", "entity_id": "light.x", "action": {}}
                    for index in range(5)
                ]
            })

    def test_a_night_buttons_entity_reaches_the_subscription(self):
        from homeframe.models.dashboard import collect_entity_ids

        # A night button whose entity nobody subscribed would be a control that
        # renders and never updates — and the night face is the one surface
        # where the board has no other widget to borrow the entity from.
        board = self._board(
            phases=["day", "evening", "night"],
            ambient={"night_buttons": [
                {"label": "Lamp", "entity_id": "light.bedside", "action": {}},
            ]},
        )
        assert "light.bedside" in collect_entity_ids(board)


class TestTheChromeBandIsARecord:
    """Chrome stopped being a widget somebody remembered to place.

    The band is supplied by the layout resolver to every page of every board;
    what lives here is the configuration for it. The scenes in particular used
    to be a full-width five-row card competing with the room's real controls.
    """

    def _board(self, **chrome):
        from homeframe.models.dashboard import Dashboard

        return Dashboard(
            id="kitchen", name="Kitchen", profile_id="p",
            pages=[{"id": "home", "name": "Home", "widgets": []}],
            chrome=chrome,
        )

    def test_every_board_has_one_without_asking(self):
        board = self._board()
        assert board.chrome.enabled is True
        assert board.chrome.scenes == []

    def test_a_board_may_decline_it(self):
        # A floorplan or a photo wall is one composed image, and a strip across
        # the top of it is vandalism.
        assert self._board(enabled=False).chrome.enabled is False

    def test_scene_chips_reach_the_subscription(self):
        from homeframe.models.dashboard import collect_entity_ids

        board = self._board(scenes=["scene.cooking", "scene.goodnight"])
        assert {"scene.cooking", "scene.goodnight"} <= collect_entity_ids(board)

    def test_the_band_is_a_chip_row_and_not_a_menu(self):
        with pytest.raises(ValidationError):
            self._board(scenes=[f"scene.s{index}" for index in range(9)])
class TestTheBoardsOwnPlayers:
    """Which speakers a board is about — one field, because it is one question.

    The now-playing dock asked it first and got `dock_players`; the music face
    asks exactly the same thing. Two fields would be two lists to keep in step
    and one to forget, so there is one field with two accepted names — and the
    old name has to keep working, because every board on disk is written in it.
    """

    def test_a_board_declares_its_players(self) -> None:
        board = dashboard(media_players=["media_player.kitchen", "media_player.living_room"])
        assert board.media_players == ["media_player.kitchen", "media_player.living_room"]

    def test_the_order_is_kept_because_the_first_is_the_room(self) -> None:
        # The first entry is the room the panel hangs in: the first chip on the
        # music face and the room a play tap targets by default. Sorting it
        # would quietly move somebody's music into another room.
        board = dashboard(media_players=["media_player.living_room", "media_player.kitchen"])
        assert board.media_players[0] == "media_player.living_room"

    def test_the_old_name_still_means_the_same_thing(self) -> None:
        board = Dashboard.model_validate({
            "id": "desk", "name": "Desk", "profile_id": "p",
            "pages": [], "dock_players": ["media_player.office_sonos"],
        })
        assert board.media_players == ["media_player.office_sonos"]

    def test_the_new_name_wins_when_a_board_carries_both(self) -> None:
        board = Dashboard.model_validate({
            "id": "desk", "name": "Desk", "profile_id": "p", "pages": [],
            "media_players": ["media_player.office_sonos"],
            "dock_players": ["media_player.office_tv_2"],
        })
        assert board.media_players == ["media_player.office_sonos"]

    def test_the_old_name_does_not_survive_a_round_trip(self) -> None:
        # The migration completes on the next write rather than leaving two
        # keys on disk for somebody to edit the wrong one of.
        board = Dashboard.model_validate({
            "id": "desk", "name": "Desk", "profile_id": "p",
            "pages": [], "dock_players": ["media_player.office_sonos"],
        })
        record = board.to_record()
        assert record["media_players"] == ["media_player.office_sonos"]
        assert "dock_players" not in record

    def test_saying_nothing_means_the_whole_house(self) -> None:
        # The unconfigured default, and what every board did before the field
        # existed: no scope is not an empty scope.
        assert dashboard().media_players == []

    def test_a_house_cannot_be_declared_one_speaker_at_a_time_forever(self) -> None:
        with pytest.raises(ValidationError):
            dashboard(media_players=[f"media_player.s{n}" for n in range(17)])

    def test_the_players_are_already_subscribed_as_chrome(self) -> None:
        """Not collected here, and that is deliberate.

        `collect_entity_ids` answers "what does this dashboard reference",
        which FR-HA-6 pins exactly. Every `media_player` in the house is
        already in a panel's subscription as chrome (see `CHROME_DOMAINS`),
        because the dock and the music face are furniture rather than cards —
        so a scoped speaker is live without the board naming it twice.
        """
        board = dashboard(media_players=["media_player.kitchen"])
        assert collect_entity_ids(board) == set()


# --- scenes ride the walk (security-1's precondition) ----------------------


def test_collects_the_scene_lists_a_group_card_carries() -> None:
    """The entity-group and status widgets store scenes as a plain list under
    `scenes`. Never collected, the chips had no state subscription — and once
    a panel's calls are scoped to its board they would be refused outright."""
    w = widget(config={"entities": ["light.a"], "scenes": ["scene.relax", "scene.read"]})
    assert collect_entity_ids(dashboard(w)) == {"light.a", "scene.relax", "scene.read"}


# --- control_scope: what a panel may command, and what needs a PIN --------


def test_control_scope_allows_every_page_of_the_board() -> None:
    board = Dashboard(
        id="k", name="K", profile_id="pi-15in-1080p",
        pages=[
            Page(id="home", name="Home", widgets=[widget("a", config={"entity_id": "light.a"})]),
            Page(id="two", name="Two", widgets=[widget("b", config={"entity_id": "switch.b"})]),
        ],
    )
    allowed, pin = control_scope(board)
    assert allowed == {"light.a", "switch.b"}
    assert pin == set()


def test_control_scope_keys_the_pin_on_the_widgets_entity_for_a_toggle() -> None:
    """The commonest guarded control: a lock tile whose tap is `toggle`. The
    runtime resolves lock/unlock from state at tap time, so the dashboard
    carries no service — the entity is the only key there is."""
    w = widget(
        config={"entity_id": "lock.front_door"},
        actions=WidgetActions(tap=ActionConfig(action="toggle", require_pin=True)),
    )
    allowed, pin = control_scope(dashboard(w))
    assert pin == {"lock.front_door"}
    assert allowed == {"lock.front_door"}


def test_control_scope_prefers_the_actions_own_entity_and_reads_its_target() -> None:
    w = widget(
        config={"entity_id": "light.a"},
        actions=WidgetActions(
            hold=ActionConfig(
                action="call-service", service="cover.open_cover",
                entity_id="cover.garage", target={"entity_id": ["cover.side", "cover.back"]},
                require_pin=True,
            )
        ),
    )
    _allowed, pin = control_scope(dashboard(w))
    assert pin == {"cover.garage", "cover.side", "cover.back"}


def test_control_scope_reads_the_config_entity_alias_too() -> None:
    w = widget(
        config={"entity": "alarm_control_panel.house"},
        actions=WidgetActions(double_tap=ActionConfig(action="toggle", require_pin=True)),
    )
    assert control_scope(dashboard(w))[1] == {"alarm_control_panel.house"}


def test_control_scope_ignores_actions_that_do_not_ask_for_a_pin() -> None:
    w = widget(
        config={"entity_id": "lock.front_door"},
        actions=WidgetActions(tap=ActionConfig(action="toggle", confirm=True)),
    )
    assert control_scope(dashboard(w))[1] == set()


def test_control_scope_walks_the_night_buttons() -> None:
    """The night face's buttons carry a raw action dict, and a lock there is
    the one control on the screen a half-asleep person presses."""
    board = dashboard(
        widget(config={"entity_id": "light.a"}),
        ambient={
            "night_buttons": [
                {"label": "Door", "entity_id": "lock.front_door",
                 "action": {"action": "toggle", "require_pin": True}},
                {"label": "Garage", "entity_id": "cover.garage",
                 "action": {"action": "call-service", "service": "cover.open_cover",
                            "target": {"entity_id": "cover.garage"}, "require_pin": True}},
                {"label": "Lamp", "entity_id": "light.a",
                 "action": {"action": "toggle"}},
            ]
        },
    )
    allowed, pin = control_scope(board)
    assert pin == {"lock.front_door", "cover.garage"}
    assert {"lock.front_door", "cover.garage", "light.a"} <= allowed


def test_tier_transports_are_the_players_own_names() -> None:
    """A transport the player does not know is never attempted: "hls" sat in
    the ladder where "mse" belongs, so MSE never ran on any panel."""
    from homeframe.models.tiers import TIERS

    for tier in TIERS.values():
        assert set(tier.stream_transports) <= {"webrtc", "mse", "mjpeg"}, tier.tier
