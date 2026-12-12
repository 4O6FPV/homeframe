import XCTest
@testable import HomeframeTV

private let identity = TVIdentity(version: "0.1.0", bundleId: "app.homeframe.ios", model: "AppleTV14,1",
                                  system: "tvOS 26.2")
private let pairing = TVPairing(hubURL: "http://192.0.2.7:8520", pairServer: "http://192.0.2.7:8080",
                                tvId: "den-tv", room: "den", token: "k1", discoverySecret: "d1")

@MainActor
final class HubClientTests: XCTestCase {
    func testTheTVSaysHelloAsAnAppleTVOnceTheServerSpoke() async {
        let connector = FakeHubConnector()
        let hub = HubClient(connector: connector, heartbeatSeconds: 60, retrySeconds: [0.01])
        var configs = 0, ups: [Bool] = []
        hub.handlers.config = { _ in configs += 1 }
        hub.handlers.connected = { ups.append($0) }
        hub.handlers.report = { hello in
            identity.report(hello: hello, homeVisible: true, morning: false, haConnected: false)
        }
        hub.start(hub: "http://192.0.2.7:8520", token: "k1")
        await until("dialed") { connector.sockets.count == 1 }
        XCTAssertEqual(connector.dialed[0].url.absoluteString, "ws://192.0.2.7:8520/api/tv/ws")
        XCTAssertEqual(connector.dialed[0].token, "k1")
        let socket = connector.sockets[0]
        XCTAssertFalse(hub.send(["type": "get_config"]), "nothing is sent before the server's first word")
        socket.say(["type": "config", "tv": ["id": "den-tv"]])
        await until("hello") { !socket.sent(type: "hello").isEmpty }
        XCTAssertEqual(configs, 1)
        XCTAssertEqual(ups, [true])
        let hello = socket.sent(type: "hello")[0]
        XCTAssertEqual(hello["platform"].str, "tvos")
        XCTAssertEqual(hello["version"].str, "0.1.0")
        XCTAssertEqual(hello["os"].str, "tvOS 26.2")
        XCTAssertEqual(hello["distribution"].str, "appstore")
        XCTAssertEqual(hello["ha_via"].str, "proxy")
        XCTAssertEqual(hello["home_visible"].bool, true)
        // It never promises to confirm commands: the server would then wait for
        // an answer and fall back to ADB, which an Apple TV does not have.
        XCTAssertFalse(hello["acks"].exists)
        hub.stop()
        XCTAssertEqual(ups, [true, false])
        XCTAssertTrue(socket.closed)
    }

    func testAQuestionGetsItsOwnAnswer() async {
        let connector = FakeHubConnector()
        let hub = HubClient(connector: connector, heartbeatSeconds: 60, retrySeconds: [0.01])
        hub.start(hub: "http://192.0.2.7:8520", token: "k1")
        await until("dialed") { connector.sockets.count == 1 }
        let socket = connector.sockets[0]
        socket.say(["type": "config"])
        await until("up") { hub.isConnected }
        async let lights = hub.call(ServiceCall(domain: "light", service: "turn_off", entityIds: ["light.den"]))
        async let forecast = hub.forecast(entity: "weather.home", kind: "daily")
        await until("both asked") { socket.sent(type: "ha_call").count == 1 && socket.sent(type: "ha_forecast").count == 1 }
        let call = socket.sent(type: "ha_call")[0], asked = socket.sent(type: "ha_forecast")[0]
        XCTAssertEqual(call["service_data"]["entity_id"].str, "light.den")
        XCTAssertEqual(asked["entity_id"].str, "weather.home")
        XCTAssertNotEqual(call["id"].int, asked["id"].int)
        // Answered out of order.
        socket.say(["type": "ha_result", "id": asked["id"].int!, "ok": true,
                    "forecast": [["condition": "sunny", "temperature": 70]]])
        socket.say(["type": "ha_result", "id": call["id"].int!, "ok": false, "error": "Not allowed"])
        let (answer, points) = await (lights, forecast)
        XCTAssertEqual(answer?["error"].str, "Not allowed")
        XCTAssertEqual(points.first?.condition, "sunny")
        hub.stop()
    }

    func testAClosedSocketIsDialedAgainAndWaitingQuestionsEnd() async {
        let connector = FakeHubConnector()
        let hub = HubClient(connector: connector, heartbeatSeconds: 60, retrySeconds: [0.01])
        var ups: [Bool] = []
        hub.handlers.connected = { ups.append($0) }
        hub.start(hub: "http://192.0.2.7:8520", token: "k1")
        await until("dialed") { connector.sockets.count == 1 }
        connector.sockets[0].say(["type": "config"])
        await until("up") { hub.isConnected }
        async let lost = hub.request(["type": "ha_calendar"])
        await until("asked") { !connector.sockets[0].sent(type: "ha_calendar").isEmpty }
        connector.sockets[0].hangUp()
        let answer = await lost
        XCTAssertNil(answer)
        await until("dialed again") { connector.sockets.count >= 2 }
        XCTAssertEqual(ups, [true, false])
        hub.stop()
    }

    func testAHeartbeatFollowsTheHello() async {
        let connector = FakeHubConnector()
        let hub = HubClient(connector: connector, heartbeatSeconds: 0.05, retrySeconds: [0.01])
        hub.handlers.report = { ["type": $0 ? "hello" : "heartbeat"] }
        hub.start(hub: "http://192.0.2.7:8520", token: "k1")
        await until("dialed") { connector.sockets.count == 1 }
        connector.sockets[0].say(["type": "config"])
        await until("beat") { !connector.sockets[0].sent(type: "heartbeat").isEmpty }
        XCTAssertEqual(connector.sockets[0].sent.first?["type"].str, "hello")
        hub.stop()
    }
}

@MainActor
final class TVHouseTests: XCTestCase {
    private func house(_ server: FakeTVServer = FakeTVServer(), moved: @escaping (String) -> Void = { _ in })
        async -> (TVHouse, FakeHubSocket, FakeTVServer) {
        let connector = FakeHubConnector()
        let house = TVHouse(pairing: pairing, connector: connector, transport: server, identity: identity,
                            onMoved: moved)
        house.start()
        house.start()  // coming back to the front asks again: still one socket
        await until("dialed") { connector.sockets.count == 1 }
        let socket = connector.sockets[0]
        socket.say(J(text: TVBundleTests.bundle).raw as! [String: Any])
        await until("ready") { house.ready && house.hubConnected }
        XCTAssertEqual(connector.sockets.count, 1)
        addTeardownBlock { @MainActor in house.stop() }
        return (house, socket, server)
    }

    func testItWatchesItsEntitiesAndShowsWhatArrives() async {
        let (house, socket, _) = await house()
        await until("subscribed") { !socket.sent(type: "ha_subscribe").isEmpty }
        let watched = socket.sent(type: "ha_subscribe")[0]["entity_ids"].strings
        XCTAssertTrue(watched.contains("light.den") && watched.contains("person.alex"))
        XCTAssertFalse(house.haConnected)
        socket.say(["type": "ha_states", "a": ["light.den": ["s": "on", "a": ["brightness": 255]],
                                               "light.lamp": ["s": "off", "a": [:]]]])
        await until("states") { house.haConnected }
        XCTAssertEqual(house.lights, ["light.den", "light.lamp"])
        XCTAssertEqual(house.states["light.den"]?.state, "on")
        XCTAssertEqual(house.cameraName("front_door"), "Front door")
        XCTAssertEqual(house.snapshotURL("front_door", height: 480)?.absoluteString,
                       "http://192.0.2.7:8520/api/tv/frigate/front_door/latest.webp?h=480")
        // Its forecast and calendar are asked for once Home Assistant answered.
        await until("asked") { !socket.sent(type: "ha_calendar").isEmpty && !socket.sent(type: "ha_forecast").isEmpty }
        XCTAssertEqual(socket.sent(type: "ha_calendar").first?["entity_ids"].strings, ["calendar.family"])
    }

    func testLightsAndScenesGoThroughTheServer() async {
        let (house, socket, _) = await house()
        socket.say(["type": "ha_states", "a": ["light.den": ["s": "on", "a": ["brightness": 128]],
                                               "light.lamp": ["s": "off", "a": [:]]]])
        await until("states") { house.haConnected }
        house.toggleLights()
        house.press("scene.movie")
        house.setBrightness("light.den", percent: 130)
        await until("sent") { socket.sent(type: "ha_call").count == 3 }
        let calls = socket.sent(type: "ha_call")
        XCTAssertEqual(calls[0]["service"].str, "turn_off")
        XCTAssertEqual(calls[0]["service_data"]["entity_id"].strings, ["light.den", "light.lamp"])
        XCTAssertEqual([calls[1]["domain"].str, calls[1]["service"].str], ["scene", "turn_on"])
        XCTAssertEqual(calls[2]["service_data"]["brightness_pct"].int, 100, "never past full")
        // A guest's blocked switch is not sent at all.
        house.press("switch.heater")
        // The server's refusal is said on screen.
        socket.say(["type": "ha_result", "id": calls[1]["id"].int!, "ok": false, "error": "Not allowed"])
        await until("said") { house.banner?.message == "Not allowed" }
        XCTAssertEqual(socket.sent(type: "ha_call").count, 3)
        house.run(QuickAction(label: "Good night", action: "good_night", icon: ""))
        await until("action") { !socket.sent(type: "tv_action").isEmpty }
        XCTAssertEqual(socket.sent(type: "tv_action")[0]["data"]["action"].str, "good_night")
    }

    func testTheServersCommandsBringScreensUp() async {
        let (house, socket, _) = await house()
        socket.say(["type": "command", "id": "1", "action": "show_camera", "data": ["camera": "front_door"]])
        await until("camera") { house.path == [.camera("front_door")] }
        socket.say(["type": "command", "id": "2", "action": "show_morning", "data": [:]])
        await until("brief") { house.path.last == .brief }
        XCTAssertTrue(house.briefShowing)
        socket.say(["type": "command", "id": "3", "action": "show_alert",
                    "data": ["title": "Doorbell", "message": "Someone is at the front door", "camera": "front_door"]])
        await until("banner") { house.banner?.title == "Doorbell" }
        XCTAssertEqual(house.banner?.camera, "front_door")
        XCTAssertEqual(house.path.last, .brief, "a banner does not move the screen")
        socket.say(["type": "command", "id": "4", "action": "go_home", "data": [:]])
        await until("home") { house.path.isEmpty }
        socket.say(["type": "music_mode_open"])
        await until("music") { house.path == [.music] }
        socket.say(["type": "music_mode_close"])
        await until("closed") { house.path.isEmpty }
    }

    func testMusicModeIsViewOnlyForAGuestAndWorksForTheHouse() async {
        let server = FakeTVServer()
        server.answers["/api/music/mode"] = (200, J(text: MusicLogicTests.session).raw as! [String: Any])
        server.answers["/api/music/mode/transport"] = (200, J(text: MusicLogicTests.session).raw as! [String: Any])
        server.answers["/api/music/mode/volume"] = (409, ["detail": ["error": "No speakers", "code": "x"]])
        let (house, socket, _) = await house(server)
        await until("session") { house.session?.active == true }
        XCTAssertEqual(server.calls("/api/music/mode").first?.token, "k1")
        XCTAssertEqual(house.nowPlaying()?.title, "Blue in Green")
        // The bundle in these tests is a guest's (music: queue).
        house.playPause()
        await until("refused here") { house.banner != nil }
        XCTAssertTrue(server.calls("/api/music/mode/transport").isEmpty)
        // The house's own TV.
        var full = J(text: TVBundleTests.bundle).raw as! [String: Any]
        full["access"] = ["music": "full"]
        socket.say(full)
        await until("full") { house.bundle.access.musicFull }
        house.banner = nil
        house.playPause()
        await until("sent") { !server.calls("/api/music/mode/transport").isEmpty }
        XCTAssertEqual(server.calls("/api/music/mode/transport")[0].body["action"].str, "toggle")
        house.stepVolume(up: true)
        XCTAssertEqual(house.session?.volume, 33, "shown at once")
        await until("said") { house.banner?.message == "No speakers" }
        XCTAssertEqual(server.calls("/api/music/mode/volume")[0].body["level"].int, 33)
    }

    /// The bundle of these tests as the house's own TV, with Music Assistant and a speaker.
    private func fullBundle() -> [String: Any] {
        var bundle = J(text: TVBundleTests.bundle).raw as! [String: Any]
        bundle["access"] = ["music": "full"]
        var config = bundle["config"] as? [String: Any] ?? [:]
        config["ma_entry"] = "entry1"
        config["music_player"] = "media_player.den"
        bundle["config"] = config
        return bundle
    }

    func testTheLibraryIsSearchedAndAResultGoesIntoMusicModesQueue() async {
        let server = FakeTVServer()
        let playing = J(text: MusicLibraryTests.session).raw as! [String: Any]
        server.answers["/api/music/mode"] = (200, playing)
        server.answers["/api/music/mode/play"] = (200, playing)
        server.answers["/api/music/mode/queue"] = (200, playing)
        let (house, socket, _) = await house(server)
        socket.say(fullBundle())
        await until("full, with a library") { house.canSearchMusic && house.bundle.access.musicFull }
        await until("session") { house.session?.active == true }

        async let search = house.searchMusic("miles")
        await until("asked") { !socket.sent(type: "ha_call").isEmpty }
        let asked = socket.sent(type: "ha_call")[0]
        XCTAssertEqual(asked["service"].str, "search")
        XCTAssertEqual(asked["service_data"]["config_entry_id"].str, "entry1")
        XCTAssertEqual(asked["service_data"]["name"].str, "miles")
        var answer = J(text: MusicLibraryTests.found).raw as! [String: Any]
        answer["type"] = "ha_result"
        answer["id"] = asked["id"].int!
        socket.say(answer)
        let groups = await search
        XCTAssertEqual(groups?.map(\.id), ["playlists", "artists", "albums", "tracks"])

        // Music mode is on: a result goes into its queue.
        let song = groups![3].items[0]
        XCTAssertEqual(house.picks(song), [.session("play"), .session("next"), .session("add")])
        house.play(song, .session("next"))
        await until("sent") { !server.calls("/api/music/mode/play").isEmpty }
        let sent = server.calls("/api/music/mode/play")[0]
        XCTAssertEqual(sent.body["uri"].str, "library://track/1")
        XCTAssertEqual(sent.body["enqueue"].str, "next")
        XCTAssertEqual(sent.token, "k1")
        await until("said") { house.banner?.title == "So What" }

        // The queue's own commands.
        house.queue(.next, index: 5)
        await until("moved") { server.calls("/api/music/mode/queue").count == 1 }
        XCTAssertEqual(server.calls("/api/music/mode/queue")[0].body["action"].str, "move")
        XCTAssertEqual(server.calls("/api/music/mode/queue")[0].body["item_id"].str, "f")
        XCTAssertEqual(server.calls("/api/music/mode/queue")[0].body["to"].int, 3)
        house.queue(.play, index: 2 + 40)  // not in the queue: nothing is sent
        house.clearQueue()
        await until("cleared") { server.calls("/api/music/mode/queue").count == 2 }
        XCTAssertEqual(server.calls("/api/music/mode/queue")[1].body["action"].str, "clear")
    }

    func testWithMusicModeOffAResultPlaysOnTheRoomsSpeaker() async {
        let (house, socket, server) = await house()
        socket.say(fullBundle())
        await until("full, with a library") { house.canSearchMusic && house.bundle.access.musicFull }
        let album = MusicItem(type: "album", uri: "library://album/7", name: "Kind of Blue")
        XCTAssertEqual(house.picks(album).first, .speaker("media_player.den", enqueue: "replace"))
        house.play(album, .speaker("media_player.den", enqueue: "replace"))
        await until("asked") { socket.sent(type: "ha_call").contains { $0["service"].str == "play_media" } }
        let call = socket.sent(type: "ha_call").first { $0["service"].str == "play_media" }!
        XCTAssertEqual(call["service_data"]["entity_id"].str, "media_player.den")
        XCTAssertEqual(call["service_data"]["media_id"].str, "library://album/7")
        XCTAssertFalse(call["return_response"].exists)
        socket.say(["type": "ha_result", "id": call["id"].int!, "ok": false, "error": "not this TV's: media_player.den"])
        await until("the refusal is said") { house.banner?.message == "not this TV's: media_player.den" }
        XCTAssertTrue(server.calls("/api/music/mode/play").isEmpty)
        // A search that never gets an answer is a failed search, not an empty one.
        socket.hangUp()
        await until("down") { !house.hubConnected }
        let nothing = await house.searchMusic("miles")
        XCTAssertNil(nothing)
    }

    func testAGuestsTVAddsASongAndHearsItsPlaceInLine() async {
        let server = FakeTVServer()
        var playing = J(text: MusicLibraryTests.session).raw as! [String: Any]
        server.answers["/api/music/mode"] = (200, playing)
        playing["added"] = ["position": 3, "in_line": 2, "waiting": 1, "limit": 3]
        server.answers["/api/music/mode/play"] = (200, playing)
        let (house, socket, _) = await house(server)
        var bundle = fullBundle()
        bundle["access"] = ["music": "queue", "play_next": false]
        socket.say(bundle)
        await until("a guest's, with a library") { house.canSearchMusic && house.bundle.access.musicCanAdd }
        await until("session") { house.session?.active == true }
        let song = MusicItem(type: "track", uri: "library://track/1", name: "So What")
        XCTAssertEqual(house.picks(song), [.session("add")])
        house.play(song, .session("add"))
        await until("said") { house.banner?.title == "So What" }
        XCTAssertEqual(house.banner?.message, TVL10n.musicAddedPlace(3))
        XCTAssertEqual(server.calls("/api/music/mode/play")[0].body["enqueue"].str, "add")
        // The queue itself stays the hosts'.
        house.banner = nil
        house.clearQueue()
        await until("refused here") { house.banner != nil }
        XCTAssertTrue(server.calls("/api/music/mode/queue").isEmpty)
    }

    func testItFollowsAServerThatMoved() async {
        var moved: [String] = []
        let (house, socket, _) = await house(moved: { moved.append($0) })
        var bundle = J(text: TVBundleTests.bundle).raw as! [String: Any]
        bundle["hub_url"] = "http://192.0.2.8:8520"
        socket.say(bundle)
        await until("moved") { moved == ["http://192.0.2.8:8520"] }
        XCTAssertEqual(house.server.hub, "http://192.0.2.8:8520")
    }
}

@MainActor
final class TVPairingModelTests: XCTestCase {
    private func server() -> FakeTVServer {
        let server = FakeTVServer()
        server.answers["/api/pair/start"] = (200, ["pair_id": "p1", "secret": "s1", "code": "ABC-DEF", "expires_in": 600])
        server.answers["/api/pair/cancel"] = (200, ["ok": true])
        return server
    }

    private func model(_ server: FakeTVServer, typed: String,
                       onPaired: @escaping (String, TVPairLogic.Delivery) -> Bool) -> TVPairingModel {
        let model = TVPairingModel(finder: ServerFinder(transport: server), transport: server, lastServer: "",
                                   label: "Apple TV", skipDiscovery: true, typedAddress: typed, onPaired: onPaired)
        model.retrySeconds = 0.01
        return model
    }

    func testATypedServerGivesACodeThenTheKey() async {
        let server = server()
        server.waits = [["status": "waiting"], ["status": "waiting"],
                        ["status": "paired", "kind": "tv", "tv_id": "den-tv", "room": "den", "token": "k1",
                         "hub_url": "", "discovery_secret": "d1"]]
        var got: (String, TVPairLogic.Delivery)?
        var codes: [String] = []
        let model = model(server, typed: "192.0.2.7:8080") { base, delivery in got = (base, delivery); return true }
        let watching = model.$step.sink { if case .code(_, let code) = $0 { codes.append(code) } }
        model.connectTyped()
        await until("paired") { got != nil }
        watching.cancel()
        XCTAssertEqual(got?.0, "http://192.0.2.7:8080")
        XCTAssertEqual(got?.1.token, "k1")
        XCTAssertEqual(Set(codes), ["ABC-DEF"])
        let start = server.calls("/api/pair/start")[0].body
        XCTAssertEqual([start["kind"].str, start["platform"].str, start["label"].str], ["tv", "tvos", "Apple TV"])
        XCTAssertNil(model.problem)
    }

    func testProblemsAreSaid() async {
        let model = model(server(), typed: "not an address!") { _, _ in true }
        model.connectTyped()
        XCTAssertEqual(model.problem, .badAddress)

        let nobody = FakeTVServer()
        let away = self.model(nobody, typed: "192.0.2.9") { _, _ in true }
        away.connectTyped()
        await until("cannot reach") { away.problem != nil }
        guard case .cannotReach = away.problem else { return XCTFail("\(String(describing: away.problem))") }

        let refusing = FakeTVServer()
        refusing.answers["/api/pair/start"] = (403, ["detail": "home network only"])
        let refused = self.model(refusing, typed: "192.0.2.7") { _, _ in true }
        refused.connectTyped()
        await until("refused") { refused.problem != nil }
        guard case .refused = refused.problem else { return XCTFail("\(String(describing: refused.problem))") }
    }

    func testChoosingAnotherServerGivesTheCodeBack() async {
        let server = server()
        let model = model(server, typed: "192.0.2.7") { _, _ in true }
        model.connectTyped()
        await until("code") { if case .code = model.step { return true } else { return false } }
        model.useAnotherServer()
        await until("cancelled") { !server.calls("/api/pair/cancel").isEmpty }
        XCTAssertEqual(server.calls("/api/pair/cancel")[0].body["secret"].str, "s1")
    }
}
