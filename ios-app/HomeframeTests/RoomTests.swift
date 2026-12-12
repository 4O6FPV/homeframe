import XCTest
@testable import Homeframe

@MainActor
final class RoomModelTests: XCTestCase {
    private let pairing = Pairing(serverURL: "http://192.0.2.10:8080", panelId: "den", token: "key-1",
                                  discoverySecret: "")

    private func room(_ server: FakeServer, _ glass: FakeGlass, token: String = "key-1") -> RoomModel {
        var pairing = pairing
        pairing.token = token
        return RoomModel(pairing: pairing, glass: glass, transport: server, appVersion: "0.1.0",
                         runsSocket: false)
    }

    func testItShowsThePanelPageWithItsKey() {
        let room = room(FakeServer(), FakeGlass())
        XCTAssertEqual(room.pageURL?.absoluteString, "http://192.0.2.10:8080/panel?token=key-1")
    }

    func testTheReportIsTheAgentsWithTheKeyInItsHeader() async throws {
        let server = FakeServer()
        let room = room(server, FakeGlass())
        await room.reportOnce()
        let report = try XCTUnwrap(server.calls(to: "/api/agent/report").first)
        XCTAssertEqual(report.method, "POST")
        XCTAssertEqual(report.token, "key-1")
        XCTAssertEqual(report.body["platform"] as? String, "ios")
        XCTAssertEqual(report.body["agent_version"] as? String, "0.1.0")
        XCTAssertEqual(report.body["screen_state"] as? String, "on")
        XCTAssertEqual(report.body["battery"] as? Int, 71)
        XCTAssertEqual(report.body["plugged"] as? Bool, true)
        XCTAssertEqual(report.body["touched"] as? Bool, false)
    }

    func testATouchIsToldOnceAndKeptWhenTheServerIsAway() async {
        let server = FakeServer()
        let room = room(server, FakeGlass())
        room.touch(x: 500, y: 400)
        server.down = ["/api/agent/report"]
        await room.reportOnce()
        server.down = []
        await room.reportOnce()
        await room.reportOnce()
        let told = server.calls(to: "/api/agent/report").map { $0.body["touched"] as? Bool }
        XCTAssertEqual(told, [true, true, false])
    }

    func testTheConfigBringsTheExitPinAndAMovedPage() async {
        let server = FakeServer()
        server.config = ["kiosk_path": "/panel", "heartbeat_seconds": 60, "exit_pin": "4821"]
        let room = room(server, FakeGlass())
        await room.refreshConfig()
        XCTAssertEqual(room.config.exitPin, "4821")
        XCTAssertEqual(room.config.heartbeatSeconds, 60)
        let before = room.reloads
        server.config = ["kiosk_path": "/panel2"]
        await room.refreshConfig()
        XCTAssertEqual(room.pageURL?.absoluteString, "http://192.0.2.10:8080/panel2?token=key-1")
        XCTAssertEqual(room.reloads, before + 1)
    }

    func testARefusedKeyIsSaidOnceToTheApp() async {
        let server = FakeServer()
        let room = room(server, FakeGlass(), token: "revoked")
        var rejected = 0
        room.onRejected = { rejected += 1 }
        await room.reportOnce()
        XCTAssertEqual(rejected, 1)
    }

    func testTheServersLevelsReachTheGlassAndOffIsBlack() {
        let glass = FakeGlass()
        let room = room(FakeServer(), glass)
        room.handle(.brightness(percent: 12, rampMs: 0))
        XCTAssertEqual(glass.levels, [12])
        room.handle(.screenPower(on: false))
        XCTAssertTrue(room.blackout)
        XCTAssertEqual(glass.levels.last, 0)
        // A level sent while off waits for the wake.
        room.handle(.brightness(percent: 40, rampMs: 0))
        XCTAssertEqual(glass.levels.last, 0)
        room.touch(x: 500, y: 400)
        XCTAssertFalse(room.blackout)
        XCTAssertEqual(glass.levels.last, 100)
    }

    func testARestingFaceKeepsTheGlassLitAtTheNightLevel() {
        let glass = FakeGlass()
        let room = room(FakeServer(), glass)
        room.handle(.screensaver(on: true, mode: "night"))
        room.handle(.brightness(percent: 7, rampMs: 0))
        XCTAssertFalse(room.blackout)
        XCTAssertEqual(glass.levels.last, 7)
    }

    func testOnlyTheServersOwnPagesAreNavigatedTo() {
        let room = room(FakeServer(), FakeGlass())
        room.handle(.navigate(url: "https://example.com/elsewhere"))
        XCTAssertEqual(room.pageURL?.host, "192.0.2.10")
        room.handle(.navigate(url: "/dashboards/den"))
        XCTAssertEqual(room.pageURL?.absoluteString, "http://192.0.2.10:8080/dashboards/den")
        let before = room.reloads
        room.handle(.reload)
        XCTAssertEqual(room.reloads, before + 1)
    }

    func testAPageThatWillNotLoadShowsTheWaitingFaceUntilItDoes() {
        let room = room(FakeServer(), FakeGlass())
        room.handle(.navigate(url: "/dashboards/den"))
        room.pageFailed()
        XCTAssertTrue(room.offline)
        let before = room.reloads
        room.retryNow()
        // Back to the panel page: the board it was on may be what is gone.
        XCTAssertEqual(room.pageURL?.path, "/panel")
        XCTAssertEqual(room.reloads, before + 1)
        XCTAssertTrue(room.offline)
        room.pageLoaded()
        XCTAssertFalse(room.offline)
    }

    func testFiveTapsInTheCornerAskForTheSettings() {
        let room = room(FakeServer(), FakeGlass())
        var asked = 0
        room.onSettingsAsked = { asked += 1 }
        for index in 0..<5 { room.touch(x: 20, y: 20, at: Double(index) * 0.2) }
        XCTAssertEqual(asked, 1)
        for index in 0..<5 { room.touch(x: 500, y: 20, at: 10 + Double(index) * 0.2) }
        XCTAssertEqual(asked, 1)
    }

    func testTheScreenStaysOnWhileItIsARoomsAndTheBrightnessIsGivenBack() async {
        let server = FakeServer()
        let glass = FakeGlass()
        let room = room(server, glass)
        room.start()
        XCTAssertEqual(glass.awake, true)
        await eventually("the first report") { !server.calls(to: "/api/agent/report").isEmpty }
        XCTAssertEqual(server.calls(to: "/api/agent/config").count, 1)
        room.stop()
        XCTAssertEqual(glass.awake, false)
        XCTAssertEqual(glass.restored, 1)
    }
}

@MainActor
final class AppModelTests: XCTestCase {
    private func app(_ server: FakeServer, store: PairingStore, glass: FakeGlass? = nil,
                     form: String = "tablet") -> AppModel {
        AppModel(store: store, glass: glass ?? FakeGlass(), transport: server, pairTransport: server,
                 device: DeviceIdentity(label: "iPad", form: form, appVersion: "0.1.0"),
                 options: DebugOptions(skipDiscovery: true), liveSockets: false)
    }

    private func paired(_ store: PairingStore, as use: Use? = nil) {
        store.save(Pairing(serverURL: "http://192.0.2.10:8080", panelId: "den", token: "key-1", discoverySecret: ""))
        store.use = use
    }

    private func store() -> PairingStore {
        PairingStore(defaults: scratchDefaults(), secrets: MemorySecrets())
    }

    private let handed = PairLogic.Paired(panelId: "den", token: "key-1", discoverySecret: "s", use: "room")

    func testTheFirstRunAsksWhatTheDeviceIsForAndOffersATabletARoom() {
        let store = store()
        let app = app(FakeServer(), store: store)
        guard case .chooseUse(let suggested) = app.phase else { return XCTFail("the first screen asks") }
        XCTAssertEqual(suggested, .room)
        app.choose(.room)
        guard case .setup(let model) = app.phase else { return XCTFail("then pairing") }
        XCTAssertEqual(model.use, .room)
        XCTAssertTrue(app.paired(base: "http://192.0.2.10:8080", handed))
        XCTAssertEqual(app.screen?.pairing.panelId, "den")
        XCTAssertEqual(app.screen?.use, .room)
        XCTAssertEqual(store.load()?.token, "key-1")
        XCTAssertEqual(store.use, .room)
        app.screen?.stop()
    }

    func testAPhoneIsOfferedThePersonalAppFirstAndTheChoiceCanBeTakenBack() {
        let app = app(FakeServer(), store: store(), form: "phone")
        guard case .chooseUse(let suggested) = app.phase else { return XCTFail("the first screen asks") }
        XCTAssertEqual(suggested, .personal)
        app.choose(.personal)
        guard case .setup(let model) = app.phase else { return XCTFail("then pairing") }
        XCTAssertEqual(model.use, .personal)
        app.chooseAgain()
        guard case .chooseUse = app.phase else { return XCTFail("back to the question") }
    }

    func testTheAdminsChoiceWinsOverTheDevices() {
        let store = store()
        let app = app(FakeServer(), store: store, form: "phone")
        app.choose(.room)
        let asPersonal = PairLogic.Paired(panelId: "sams", token: "key-1", discoverySecret: "s", use: "personal")
        XCTAssertTrue(app.paired(base: "http://192.0.2.10:8080", asPersonal))
        XCTAssertEqual(app.screen?.use, .personal)
        XCTAssertEqual(store.use, .personal)
    }

    func testAPersonalAppHoldsNothingOfAKiosk() async {
        let server = FakeServer()
        let store = store()
        paired(store, as: .personal)
        let glass = FakeGlass()
        let app = app(server, store: store, glass: glass, form: "phone")
        XCTAssertEqual(app.screen?.use, .personal)
        await eventually("it checks in") { !server.calls(to: "/api/agent/personal").isEmpty }
        await eventually("it learns whose it is") { app.screen?.person == "Sam" }
        // No keep-awake, no brightness, no reports, and no hidden corner.
        XCTAssertNil(glass.awake)
        XCTAssertTrue(glass.levels.isEmpty)
        XCTAssertTrue(server.calls(to: "/api/agent/report").isEmpty)
        app.screen?.handle(.brightness(percent: 5, rampMs: 0))
        app.screen?.handle(.screenPower(on: false))
        XCTAssertTrue(glass.levels.isEmpty)
        XCTAssertEqual(app.screen?.blackout, false)
        for tap in 0..<5 { app.screen?.touch(x: 10, y: 10, at: Double(tap) * 0.2) }
        XCTAssertFalse(app.settingsShown || app.pinAsked || app.exitDisabledShown)
        // Its settings open from its board's menu, with no PIN.
        app.askSettings()
        XCTAssertTrue(app.settingsShown)
        XCTAssertEqual(server.calls(to: "/api/agent/personal").first?.token, "key-1")
    }

    func testThePersonalAppSwitchesToARoomsScreenWithoutPairingAgain() async {
        let server = FakeServer()
        let store = store()
        paired(store, as: .personal)
        let glass = FakeGlass()
        let app = app(server, store: store, glass: glass, form: "phone")
        app.settingsShown = true
        await app.switchUse(to: .room)
        XCTAssertEqual(server.calls(to: "/api/agent/use").last?.body["use"] as? String, "room")
        XCTAssertEqual(app.screen?.use, .room)
        XCTAssertEqual(store.use, .room)
        XCTAssertEqual(store.load()?.token, "key-1")
        XCTAssertFalse(app.settingsShown)
        XCTAssertEqual(glass.awake, true)
        app.screen?.stop()
    }

    func testBecomingSomeonesOwnNeedsAnAccountChosenInTheAdmin() async {
        let server = FakeServer()
        server.useStatus = 409
        let store = store()
        paired(store, as: .room)
        let app = app(server, store: store)
        await app.switchUse(to: .personal)
        XCTAssertEqual(app.useProblem, .nobodyChosen)
        XCTAssertEqual(app.screen?.use, .room)
        XCTAssertEqual(store.use, .room)
        app.screen?.stop()
    }

    func testTheAdminSwitchingTheUseIsHeardAtOnce() async {
        let server = FakeServer()
        let store = store()
        paired(store, as: .room)
        let app = app(server, store: store)
        app.screen?.handle(.use(.personal))
        XCTAssertEqual(app.screen?.use, .personal)
        XCTAssertEqual(store.use, .personal)
        // And back, learned at the personal app's next check-in.
        server.personal["use"] = "room"
        await app.screen?.checkInOnce()
        XCTAssertEqual(app.screen?.use, .room)
        app.screen?.stop()
    }

    func testARoomsScreenLearnsItsUseFromItsConfig() async {
        let server = FakeServer()
        server.config = ["exit_pin": NSNull(), "use": "personal"]
        let store = store()
        paired(store)
        let app = app(server, store: store)
        await eventually("the config is read") { app.screen?.use == .personal }
        XCTAssertEqual(store.use, .personal)
    }

    func testAPersonalAppFollowsItsPersonOutOfTheHouse() async {
        let server = FakeServer()
        server.personal["public_url"] = "https://house.example"
        let store = store()
        paired(store, as: .personal)
        let app = app(server, store: store, form: "phone")
        await eventually("the public address is learned") { store.known.publicURL == "https://house.example" }
        XCTAssertEqual(app.screen?.pageURL?.host, "192.0.2.10")
        // Away: home does not answer, the house's public address does.
        server.deadHosts = ["192.0.2.10"]
        await app.screen?.checkInOnce()
        XCTAssertEqual(app.screen?.pageURL?.absoluteString, "https://house.example/panel?token=key-1")
        XCTAssertEqual(store.known.lastGood, "https://house.example")
        // Home again: the home address first.
        server.deadHosts = []
        await app.screen?.checkInOnce()
        XCTAssertEqual(app.screen?.pageURL?.host, "192.0.2.10")
    }

    func testAPairedIpadStartsOnItsBoard() {
        let store = store()
        store.save(Pairing(serverURL: "http://192.0.2.10:8080", panelId: "den", token: "key-1", discoverySecret: ""))
        let app = app(FakeServer(), store: store)
        XCTAssertEqual(app.screen?.pageURL?.absoluteString, "http://192.0.2.10:8080/panel?token=key-1")
        app.screen?.stop()
    }

    func testARoomsScreenWithNoExitPinHasNoWayInAndWithOneAsksForIt() async {
        let server = FakeServer()
        let store = store()
        paired(store)
        let app = app(server, store: store)
        // As on the Android app: no PIN set, nothing opens, and the screen says so.
        app.askSettings()
        XCTAssertTrue(app.exitDisabledShown)
        XCTAssertFalse(app.settingsShown)
        XCTAssertFalse(app.pinAsked)
        app.exitDisabledShown = false

        server.config = ["exit_pin": "4821"]
        await app.screen?.refreshConfig()
        app.askSettings()
        XCTAssertTrue(app.pinAsked)
        XCTAssertFalse(app.settingsShown)
        XCTAssertFalse(app.submit(pin: "0000"))
        XCTAssertFalse(app.settingsShown)
        XCTAssertTrue(app.submit(pin: "4821"))
        XCTAssertTrue(app.settingsShown)
        XCTAssertFalse(app.pinAsked)
        app.screen?.stop()
    }

    func testUnpairingForgetsTheKeyAndAsksForACodeAgain() {
        let store = store()
        store.save(Pairing(serverURL: "http://192.0.2.10:8080", panelId: "den", token: "key-1", discoverySecret: ""))
        let glass = FakeGlass()
        let app = app(FakeServer(), store: store, glass: glass)
        app.settingsShown = true
        app.unpair()
        guard case .chooseUse = app.phase else { return XCTFail("unpaired: the first screen again") }
        XCTAssertNil(store.use)
        XCTAssertNil(store.load())
        XCTAssertFalse(app.settingsShown)
        XCTAssertEqual(glass.awake, false)
    }

    func testARefusedKeySaysTheScreenWasRemovedAndForgetsNothingYet() async {
        let server = FakeServer()
        server.validToken = "another"
        let store = store()
        store.save(Pairing(serverURL: "http://192.0.2.10:8080", panelId: "den", token: "key-1", discoverySecret: ""))
        let app = app(server, store: store)
        await eventually("the refusal is heard") { if case .removed = app.phase { return true } else { return false } }
        XCTAssertNotNil(store.load())
        // The server takes the key again (a proxy was in the way): back to the board.
        server.validToken = "key-1"
        app.tryAgain()
        XCTAssertNotNil(app.screen)
        app.screen?.stop()
    }
}
