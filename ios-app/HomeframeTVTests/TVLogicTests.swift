import XCTest
@testable import HomeframeTV

final class TVBundleTests: XCTestCase {
    static let bundle = """
    {"type": "config", "hub_url": "http://192.0.2.7:8520/", "discovery_secret": "d1",
     "tv": {"id": "den-tv", "room": "den", "name": "Den TV"},
     "wallpapers": ["u/1", "u/2"],
     "notes": [{"text": "Bins out tonight"}, {"text": ""}],
     "trip": {"text": " Lisbon on Friday "},
     "access": {"music": "queue", "profile": "guest", "doors": "none", "blocked": ["switch.heater"]},
     "brief": {"person": {"name": "Alex Doe"}, "sleep": {"minutes": 440},
               "leave_by": [{"at_ms": 1000, "event": "Dentist", "minutes": 20}],
               "events": [{"title": "Dentist", "start_ms": 2000, "all_day": false, "calendar": "calendar.family"}]},
     "config": {"weather_entity": "weather.home", "calendars": ["calendar.family"],
                "calendar_hide": ["private"], "quick_controls": ["scene.movie", "switch.heater"],
                "quick_actions": [{"label": "Good night", "action": "good_night", "icon": "moon"},
                                  {"label": "", "action": "nothing"}],
                "info_panel": ["people", "doors"], "room_lights": ["light.den", "light.lamp"],
                "cameras": ["front_door"], "camera_names": {"front_door": "Front door"},
                "camera_snapshot_base": "/api/tv/frigate", "camera_message": "",
                "music_player": "media_player.den", "music_players": ["media_player.den"],
                "morning_notes": ["Feed {pets}"],
                "entities": {"people": ["person.alex"], "front_lock": "lock.front",
                             "garage_door": "cover.garage", "door_sensors": ["binary_sensor.back"],
                             "pet_names": "Milo", "names": {"person.alex": "Alex"}}}}
    """

    func testTheServersBundleIsRead() {
        let bundle = TVBundle(json(Self.bundle))
        XCTAssertEqual(bundle.tvId, "den-tv")
        XCTAssertEqual(bundle.room, "den")
        XCTAssertEqual(bundle.hubURL, "http://192.0.2.7:8520")
        XCTAssertEqual(bundle.wallpapers, ["u/1", "u/2"])
        XCTAssertEqual(bundle.notes, ["Bins out tonight"])
        XCTAssertEqual(bundle.trip, "Lisbon on Friday")
        XCTAssertEqual(bundle.config.quickActions.map(\.label), ["Good night"])
        XCTAssertEqual(bundle.config.cameraNames["front_door"], "Front door")
        XCTAssertEqual(bundle.config.cameraMessageKey, "")
        XCTAssertEqual(bundle.config.entities.frontLock, "lock.front")
        XCTAssertEqual(bundle.brief?.sleepMinutes, 440)
        XCTAssertEqual(bundle.brief?.leaveBy.first?.event, "Dentist")
        XCTAssertFalse(bundle.access.musicFull)
        XCTAssertTrue(bundle.access.musicVisible)
    }

    func testAnEmptyOrOddBundleIsEmptyNotACrash() {
        for text in ["{}", "[]", "nonsense", #"{"config": 7, "tv": "x", "notes": {"a": 1}}"#] {
            let bundle = TVBundle(json(text))
            XCTAssertEqual(bundle.tvId, "")
            XCTAssertTrue(bundle.config.cameras.isEmpty)
            XCTAssertTrue(bundle.access.musicFull, "no access block: everything, as before profiles")
        }
    }

    func testAGuestProfileKeepsDoorsAndBlockedThingsOffTheRemote() {
        let access = TVBundle(json(Self.bundle)).access
        XCTAssertFalse(access.maySwitch("switch.heater"))
        XCTAssertFalse(access.maySwitch("lock.front"))
        XCTAssertFalse(access.maySwitch("cover.garage_door"))
        XCTAssertTrue(access.maySwitch("light.den"))
        var ended = access
        ended.ended = true
        XCTAssertFalse(ended.maySwitch("light.den"))
        XCTAssertTrue(TVAccess().maySwitch("lock.front"), "no profile: the house's own TV")
    }
}

final class HAStatesTests: XCTestCase {
    func testStatesArriveInFullThenAsChanges() {
        var held = HAStates.apply(json("""
        {"a": {"light.den": {"s": "on", "a": {"brightness": 128, "friendly_name": "Den"}, "lc": 10},
               "lock.front": {"s": "locked", "a": {}}}}
        """), to: [:])
        XCTAssertEqual(held["light.den"]?.state, "on")
        XCTAssertEqual(held["light.den"]?.number("brightness"), 128)
        XCTAssertEqual(held["light.den"]?.name, "Den")
        held = HAStates.apply(json("""
        {"c": {"light.den": {"+": {"s": "off", "lc": 20}, "-": {"a": ["brightness"]}},
               "light.unknown": {"+": {"s": "on"}}},
         "r": ["lock.front"]}
        """), to: held)
        XCTAssertEqual(held["light.den"]?.state, "off")
        XCTAssertNil(held["light.den"]?.number("brightness"))
        XCTAssertEqual(held["light.den"]?.changed, 20)
        XCTAssertEqual(held["light.den"]?.name, "Den", "what did not change stays")
        XCTAssertNil(held["lock.front"])
        XCTAssertNil(held["light.unknown"], "a change to something never sent in full is dropped")
    }

    func testTheTVWatchesWhatItShowsAndNothingBlank() {
        let config = TVBundle(json(TVBundleTests.bundle)).config
        let watched = HAStates.subscribed(config, lights: ["light.den", "light.lamp"])
        for id in ["weather.home", "sun.sun", "scene.movie", "calendar.family", "person.alex", "lock.front",
                   "cover.garage", "binary_sensor.back", "media_player.den", "light.lamp"] {
            XCTAssertTrue(watched.contains(id), id)
        }
        XCTAssertFalse(watched.contains(""))
        XCTAssertEqual(watched, watched.sorted())
        XCTAssertEqual(Set(watched).count, watched.count)
    }

    func testRoomLightsAreTheTVsOwnElseTheHousesMap() {
        var config = TVConfig()
        config.roomLights = ["light.a", "light.b", "light.a"]
        XCTAssertEqual(HAStates.roomLights(config, room: "den", states: [:], access: TVAccess()),
                       ["light.a", "light.b"])
        config.roomLights = []
        config.entities.roomLightsMap = "sensor.room_lights"
        let map = entity("sensor.room_lights", "ok",
                         ["rooms": ["den": ["main": "light.main", "all": ["light.main", "light.lamp"]]]])
        XCTAssertEqual(HAStates.roomLights(config, room: "den", states: states(map), access: TVAccess()),
                       ["light.main", "light.lamp"])
        XCTAssertEqual(HAStates.roomLights(config, room: "attic", states: states(map), access: TVAccess()), [])
        var access = TVAccess()
        access.blocked = ["light.lamp"]
        XCTAssertEqual(HAStates.roomLights(config, room: "den", states: states(map), access: access),
                       ["light.main"])
    }

    func testAPressNeverUnlocksADoorOrOpensAGarage() {
        let all = TVAccess()
        XCTAssertEqual(ServiceCall.press("lock.front", state: "locked", access: all)?.service, "lock")
        XCTAssertEqual(ServiceCall.press("lock.front", state: "unlocked", access: all)?.service, "lock")
        XCTAssertNil(ServiceCall.press("cover.garage_door", state: "closed", access: all))
        XCTAssertEqual(ServiceCall.press("cover.garage_door", state: "open", access: all)?.service, "close_cover")
        XCTAssertEqual(ServiceCall.press("cover.blinds", state: "closed", access: all)?.service, "open_cover")
        XCTAssertEqual(ServiceCall.press("scene.movie", state: nil, access: all),
                       ServiceCall(domain: "scene", service: "turn_on", entityIds: ["scene.movie"]))
        XCTAssertEqual(ServiceCall.press("switch.fan", state: "on", access: all),
                       ServiceCall(domain: "homeassistant", service: "toggle", entityIds: ["switch.fan"]))
        var guest = TVAccess()
        guest.blocked = ["switch.fan"]
        XCTAssertNil(ServiceCall.press("switch.fan", state: "on", access: guest))
    }

    func testTheLightsButtonTurnsEverythingOffOrTheMainLightOn() {
        let lights = ["light.main", "light.lamp"]
        let off = ServiceCall.lightsToggle(lights, states: states(entity("light.lamp", "on")))
        XCTAssertEqual(off?.service, "turn_off")
        XCTAssertEqual(off?.entityIds, lights)
        let on = ServiceCall.lightsToggle(lights, states: states(entity("light.lamp", "off")))
        XCTAssertEqual(on?.service, "turn_on")
        XCTAssertEqual(on?.entityIds, ["light.main"])
        XCTAssertNil(ServiceCall.lightsToggle([], states: [:]))
        let message = J(off!.message(id: 7))
        XCTAssertEqual(message["type"].str, "ha_call")
        XCTAssertEqual(message["id"].int, 7)
        XCTAssertEqual(message["service_data"]["entity_id"].strings, lights)
        XCTAssertEqual(J(on!.message(id: 8))["service_data"]["entity_id"].str, "light.main")
    }
}

final class HomeLogicTests: XCTestCase {
    func testCalendarEventsAreReadSoonestFirst() {
        let events = HomeLogic.events(json("""
        {"events": [{"summary": "Dinner", "start": "2026-12-01T19:00:00-06:00", "entity_id": "calendar.family"},
                    {"summary": "RECYCLING", "start": "2026-12-01", "entity_id": "calendar.house"},
                    {"summary": "Broken", "start": "soon"}]}
        """), calendar: Fixed.calendar)
        XCTAssertEqual(events.map(\.title), ["RECYCLING", "Dinner"])
        XCTAssertTrue(events[0].allDay)
        XCTAssertEqual(events[0].start, Fixed.date(2026, 12, 1))
        XCTAssertEqual(events[1].start, Fixed.date(2026, 12, 1, 19))
        XCTAssertEqual(events[1].calendar, "family")
        XCTAssertEqual(HomeLogic.title(events[0]), "Recycling")
        XCTAssertEqual(HomeLogic.title(events[1]), "Dinner")
    }

    func testUpNextDropsWhatIsOverAndWhatTheHouseHides() {
        let now = Fixed.date(2026, 12, 1, 12)
        let events = [
            CalEvent(title: "Started long ago", start: Fixed.date(2026, 12, 1, 10), allDay: false, calendar: ""),
            CalEvent(title: "Just started", start: Fixed.date(2026, 12, 1, 11, 45), allDay: false, calendar: ""),
            CalEvent(title: "Private thing", start: Fixed.date(2026, 12, 1, 13), allDay: false, calendar: ""),
            CalEvent(title: "Dinner", start: Fixed.date(2026, 12, 1, 19), allDay: false, calendar: ""),
            CalEvent(title: "Later", start: Fixed.date(2026, 12, 2, 9), allDay: false, calendar: ""),
            CalEvent(title: "Much later", start: Fixed.date(2026, 12, 3, 9), allDay: false, calendar: ""),
        ]
        XCTAssertEqual(HomeLogic.upNext(events, hide: ["PRIVATE", " "], now: now).map(\.title),
                       ["Just started", "Dinner", "Later"])
        XCTAssertEqual(TVFormat.when(events[1], now: now, calendar: Fixed.calendar), "Now")
        XCTAssertTrue(TVFormat.when(events[4], now: now, calendar: Fixed.calendar).hasPrefix("Tomorrow · "))
    }

    func testTheForecastAndTheWeatherNow() {
        let daily = HomeLogic.forecast(json("""
        {"forecast": [{"condition": "rainy", "temperature": 61.4, "templow": 48, "precipitation_probability": 80,
                       "datetime": "2026-12-01T12:00:00+00:00"}]}
        """))
        XCTAssertEqual(daily.first?.high, 61.4)
        XCTAssertEqual(daily.first?.precip, 80)
        XCTAssertNotNil(daily.first?.time)
        let weather = HomeLogic.weather(entity: entity("weather.home", "cloudy", ["temperature": 58.6]),
                                        daily: daily, hourly: [])
        XCTAssertEqual(weather?.condition, "cloudy")
        XCTAssertEqual(HomeLogic.degrees(weather?.temp), "59°")
        XCTAssertEqual(HomeLogic.degrees(nil), "–")
        XCTAssertNil(HomeLogic.weather(entity: nil, daily: [], hourly: []))
        XCTAssertFalse(HomeLogic.conditionLabel("partlycloudy").isEmpty)
        XCTAssertFalse(HomeLogic.conditionSymbol("clear-night", night: true).isEmpty)
    }

    func testAtHomeSaysWhoIsHomeAndWhatIsOpen() {
        let config = TVBundle(json(TVBundleTests.bundle)).config
        let held = states(entity("person.alex", "home"), entity("lock.front", "unlocked"),
                          entity("cover.garage", "closed"),
                          entity("binary_sensor.back", "on", ["friendly_name": "Back door"]))
        let lines = HomeLogic.infoLines(config, states: held, hour: 14)
        XCTAssertEqual(lines.map(\.text), ["Alex · home", "Front door unlocked", "Back door open"])
        XCTAssertEqual(lines.map(\.alert), [false, true, true])
        XCTAssertEqual(HomeLogic.homeNames(config, states: held), ["Alex"])
        // Everything shut: said only in the evening.
        let shut = states(entity("person.alex", "not_home"), entity("lock.front", "locked"))
        XCTAssertEqual(HomeLogic.infoLines(config, states: shut, hour: 14).map(\.text), ["Alex · away"])
        XCTAssertEqual(HomeLogic.infoLines(config, states: shut, hour: 22).map(\.text),
                       ["Alex · away", "House locked up"])
    }

    func testLightsAndControlsSayTheirState() {
        let held = states(entity("light.a", "on", ["brightness": 128]), entity("light.b", "off"),
                          entity("lock.front", "locked"), entity("scene.movie", "2026-01-01"))
        XCTAssertEqual(HomeLogic.lightsSummary(["light.a", "light.b"], states: held), "1 on")
        XCTAssertEqual(HomeLogic.lightsSummary(["light.b"], states: held), "All off")
        XCTAssertEqual(HomeLogic.controlState(held["light.a"]), "50%")
        XCTAssertEqual(HomeLogic.controlState(held["light.b"]), "Off")
        XCTAssertEqual(HomeLogic.controlState(held["lock.front"]), "Locked")
        XCTAssertEqual(HomeLogic.controlState(held["scene.movie"]), "")
        XCTAssertEqual(HomeLogic.controlState(nil), "")
    }

    func testTheLightsTileStandsForTheLightsButton() {
        var config = TVConfig()
        config.quickActions = [QuickAction(label: "Lights", action: "lights_toggle", icon: "bulb"),
                               QuickAction(label: "TV off", action: "tv_off", icon: ""),
                               QuickAction(label: "Good night", action: "bedtime", icon: "")]
        XCTAssertEqual(HomeLogic.quickActions(config, lights: ["light.a"]).map(\.action), ["bedtime"])
        XCTAssertEqual(HomeLogic.quickActions(config, lights: []).map(\.action), ["lights_toggle", "bedtime"])
    }

    func testWallpaperAndImageAddresses() {
        XCTAssertNil(HomeLogic.wallpaper([], now: Date()))
        let first = HomeLogic.wallpaper(["a", "b"], now: Date(timeIntervalSince1970: 0))
        let second = HomeLogic.wallpaper(["a", "b"], now: Date(timeIntervalSince1970: 3600))
        XCTAssertEqual([first, second], ["a", "b"])
        XCTAssertEqual(HomeLogic.imageURL(hub: "http://192.0.2.7:8520", ref: "u/12")?.absoluteString,
                       "http://192.0.2.7:8520/img/u/12?size=hd")
        XCTAssertNil(HomeLogic.imageURL(hub: "", ref: "u/12"))
    }
}

final class CameraLogicTests: XCTestCase {
    func testTheServersReasonForNoCamerasIsWordedHereByItsKey() {
        let bundle = TVBundle(json("""
        {"type": "config", "config": {"camera_message": "Cameras need Frigate (server words)",
                                      "camera_message_key": "no_frigate"}}
        """))
        XCTAssertEqual(bundle.config.cameraMessageKey, "no_frigate")
        XCTAssertEqual(TVL10n.cameraReason(key: bundle.config.cameraMessageKey, message: bundle.config.cameraMessage),
                       TVL10n.camerasNeedFrigate)
        // An older server: its words; a key this app does not know: the words too; none: our own.
        XCTAssertEqual(TVL10n.cameraReason(key: "", message: "Old words"), "Old words")
        XCTAssertEqual(TVL10n.cameraReason(key: "later_reason", message: "New words"), "New words")
        XCTAssertEqual(TVL10n.cameraReason(key: "", message: ""), TVL10n.camerasNone)
    }

    func testAStillComesFromFrigateOrThroughTheServer() {
        XCTAssertEqual(
            CameraLogic.snapshot(base: "http://192.0.2.30:5000/api/", hub: "http://192.0.2.7:8520",
                                 camera: "front_door", height: 480)?.absoluteString,
            "http://192.0.2.30:5000/api/front_door/latest.webp?h=480")
        let proxied = CameraLogic.snapshot(base: "/api/tv/frigate", hub: "http://192.0.2.7:8520",
                                           camera: "back yard", height: 1080)
        XCTAssertEqual(proxied?.absoluteString, "http://192.0.2.7:8520/api/tv/frigate/back%20yard/latest.webp?h=1080")
        XCTAssertNil(CameraLogic.snapshot(base: "", hub: "http://192.0.2.7:8520", camera: "x", height: 1))
        XCTAssertNil(CameraLogic.snapshot(base: "/api/tv/frigate", hub: "", camera: "x", height: 1))
    }

    func testLiveVideoIsTheServersPlaylistWhenItOffersOne() {
        let hub = "http://192.0.2.7:8520"
        let url = CameraLogic.live(base: "/api/tv/frigate", hub: hub, camera: "back yard")
        XCTAssertEqual(url?.absoluteString, "http://192.0.2.7:8520/api/tv/frigate/back%20yard/live.m3u8")
        XCTAssertNil(CameraLogic.live(base: "", hub: hub, camera: "front_door"), "an older server: stills")
        XCTAssertNil(CameraLogic.live(base: "/api/tv/frigate", hub: "", camera: "front_door"))
        XCTAssertNil(CameraLogic.live(base: "rtsp://192.0.2.9:8554", hub: hub, camera: "front_door"),
                     "never the RTSP address the Android TV app plays")
        // The player sends the TV's key with the playlist and each segment, to the server only.
        XCTAssertEqual(CameraLogic.liveHeaders(url!, hub: hub, token: "k1"), ["x-device-token": "k1"])
        XCTAssertEqual(CameraLogic.liveHeaders(URL(string: "http://192.0.2.9:5000/x/live.m3u8")!, hub: hub, token: "k1"), [:])
        XCTAssertEqual(CameraLogic.liveHeaders(url!, hub: hub, token: ""), [:])
        var config = TVConfig(J(text: #"{"camera_live_base": "/api/tv/frigate"}"#))
        XCTAssertEqual(config.cameraLiveBase, "/api/tv/frigate")
        config = TVConfig(J(text: "{}"))
        XCTAssertEqual(config.cameraLiveBase, "")
    }

    func testStillsStayUpUntilLiveVideoShowsAndComeBackWhenItStops() {
        XCTAssertEqual(CameraLogic.phase(.starting, after: .waited(3)), .starting)
        XCTAssertEqual(CameraLogic.phase(.starting, after: .playing), .live)
        XCTAssertEqual(CameraLogic.phase(.starting, after: .waited(CameraLogic.liveStartSeconds)), .failed,
                       "it never started: say so and show stills")
        XCTAssertEqual(CameraLogic.phase(.starting, after: .failed), .failed)
        XCTAssertEqual(CameraLogic.phase(.live, after: .waited(2)), .live, "a short stall is ridden out")
        XCTAssertEqual(CameraLogic.phase(.live, after: .waited(CameraLogic.liveStallSeconds)), .failed)
        XCTAssertEqual(CameraLogic.phase(.live, after: .failed), .failed)
        XCTAssertEqual(CameraLogic.phase(.failed, after: .waited(99)), .failed)
        XCTAssertEqual(CameraLogic.phase(.failed, after: .playing), .live)
        // No live video on offer: nothing the player says changes that.
        for event in [LiveEvent.playing, .failed, .waited(99)] {
            XCTAssertEqual(CameraLogic.phase(.stills, after: event), .stills)
        }
        XCTAssertLessThan(CameraLogic.liveStallSeconds, CameraLogic.liveStartSeconds)
    }

    func testTheKeyGoesOnlyToTheServer() {
        let hub = "http://192.0.2.7:8520"
        XCTAssertTrue(CameraLogic.needsKey(URL(string: "http://192.0.2.7:8520/api/tv/frigate/a/latest.webp")!, hub: hub))
        XCTAssertFalse(CameraLogic.needsKey(URL(string: "http://192.0.2.30:5000/api/a/latest.webp")!, hub: hub))
        XCTAssertFalse(CameraLogic.needsKey(URL(string: "http://192.0.2.7:85201/x")!, hub: hub),
                       "another port that starts the same is another server")
        XCTAssertFalse(CameraLogic.needsKey(URL(string: "http://192.0.2.7:8520/x")!, hub: ""))
    }

    func testNamesAndTheGrid() {
        XCTAssertEqual(CameraLogic.name("front_door", names: ["front_door": "Porch"]), "Porch")
        XCTAssertEqual(CameraLogic.name("front_door", names: ["front_door": " "]), "Front door")
        XCTAssertEqual([0, 1, 2, 4, 5, 9, 10].map(CameraLogic.columns), [1, 1, 2, 2, 3, 3, 4])
    }
}
