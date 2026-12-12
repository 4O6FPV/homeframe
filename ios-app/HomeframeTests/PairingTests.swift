import XCTest
@testable import Homeframe

/// Pairing against the fake of the server's pairing endpoints (Doubles.swift).
@MainActor
final class PairFlowTests: XCTestCase {
    private let paired: [String: Any] = [
        "status": "paired", "kind": "tablet", "panel_id": "den", "token": "key-1",
        "discovery_secret": "found-it", "use": "room",
    ]

    private func flow(_ server: FakeServer) -> PairFlow {
        var flow = PairFlow(client: PairClient(base: "http://192.0.2.10:8080", transport: server),
                            label: "iPad (iPad16,3)", form: "tablet")
        flow.retrySeconds = 0
        return flow
    }

    func testItAsksAsAnIosTabletShowsTheCodeAndTakesTheKey() async throws {
        let server = FakeServer()
        server.waits = [["status": "waiting"], ["status": "waiting"], paired]
        var events: [PairFlow.Event] = []
        let result = try await flow(server).run { events.append($0) }

        XCTAssertEqual(result, .init(panelId: "den", token: "key-1", discoverySecret: "found-it", use: "room"))
        XCTAssertEqual(events, [.code("101-201")])
        let start = try XCTUnwrap(server.calls(to: "/api/pair/start").first)
        XCTAssertEqual(start.method, "POST")
        XCTAssertEqual(start.body["kind"] as? String, "tablet")
        XCTAssertEqual(start.body["platform"] as? String, "ios")
        XCTAssertEqual(start.body["use"] as? String, "room")
        XCTAssertEqual(start.body["form"] as? String, "tablet")
        XCTAssertEqual(start.body["label"] as? String, "iPad (iPad16,3)")
        let waits = server.calls(to: "/api/pair/wait")
        XCTAssertEqual(waits.count, 3)
        // The start's own id and secret, in the body, never in the address.
        XCTAssertEqual(waits[0].body["pair_id"] as? String, "pair-1")
        XCTAssertEqual(waits[0].body["secret"] as? String, "secret-1")
        XCTAssertTrue(server.calls(to: "/api/pair/cancel").isEmpty)
    }

    func testACodeThatRanOutIsReplacedByANewOne() async throws {
        let server = FakeServer()
        server.waits = [["status": "expired"], ["status": "waiting"], paired]
        var events: [PairFlow.Event] = []
        _ = try await flow(server).run { events.append($0) }
        XCTAssertEqual(events, [.code("101-201"), .code("102-202")])
        XCTAssertEqual(server.calls(to: "/api/pair/wait").last?.body["pair_id"] as? String, "pair-2")
    }

    func testARefusedStartSaysWhy() async {
        for (status, refusal) in [(403, PairLogic.Refusal.notOnHomeNetwork), (429, .tooMany), (404, .serverTooOld)] {
            let server = FakeServer()
            server.startStatus = status
            do {
                _ = try await flow(server).run { _ in }
                XCTFail("a refused start must throw")
            } catch let refused as PairRefused {
                XCTAssertEqual(refused.refusal, refusal)
            } catch {
                XCTFail("\(error)")
            }
        }
    }

    func testAServerThatIsNotThereFailsTheFirstCode() async {
        let server = FakeServer()
        server.down = ["/api/pair/start"]
        do {
            _ = try await flow(server).run { _ in }
            XCTFail("no server, no code")
        } catch {
            XCTAssertTrue(error is URLError)
        }
    }

    func testALostServerMeansANewCodeOnceItIsBack() async throws {
        let server = FakeServer()
        server.down = ["/api/pair/wait"]
        server.waits = [paired]
        var events: [PairFlow.Event] = []
        let running = Task { try await self.flow(server).run { events.append($0) } }
        await eventually("the server is called lost") { events.contains(.lostServer) }
        server.down = []
        let result = try await running.value
        XCTAssertEqual(result.panelId, "den")
        XCTAssertEqual(Array(events.prefix(3)), [.code("101-201"), .lostServer, .code("102-202")])
    }

    func testGivingUpGivesTheCodeBack() async {
        let server = FakeServer()
        var events: [PairFlow.Event] = []
        let running = Task { try await self.flow(server).run { events.append($0) } }
        await eventually("the code is shown") { !events.isEmpty }
        running.cancel()
        _ = await running.result
        await eventually("the server is told") { !server.calls(to: "/api/pair/cancel").isEmpty }
        XCTAssertEqual(server.calls(to: "/api/pair/cancel").first?.body["pair_id"] as? String, "pair-1")
    }
}

@MainActor
final class PairingModelTests: XCTestCase {
    private func model(_ server: FakeServer, typed: String = "",
                       onPaired: @escaping (String, PairLogic.Paired) -> Bool = { _, _ in true }) -> PairingModel {
        PairingModel(finder: ServerFinder(transport: server), transport: server, lastServer: "",
                     label: "iPad", form: "tablet", skipDiscovery: true, typedAddress: typed,
                     onPaired: onPaired)
    }

    func testATypedAddressLeadsToTheCodeAndThenTheKey() async {
        let server = FakeServer()
        var handed: (String, PairLogic.Paired)?
        let model = model(server, typed: "192.0.2.10") { base, paired in
            handed = (base, paired)
            return true
        }
        XCTAssertEqual(model.step, .choose(found: []))
        model.connectTyped()
        await eventually("the code is on show") { model.step == .code(server: "http://192.0.2.10:8080", code: "101-201", invited: false) }
        XCTAssertNil(handed)
        server.waits = [["status": "paired", "panel_id": "den", "token": "key-1", "discovery_secret": "s"]]
        await eventually("the key is handed over") { handed != nil }
        XCTAssertEqual(handed?.0, "http://192.0.2.10:8080")
        XCTAssertEqual(handed?.1.token, "key-1")
        model.stop()
    }

    func testTheAdminsQrCodeStartsPairingWithItsInviteOnce() async {
        let server = FakeServer()
        let model = PairingModel(
            finder: ServerFinder(transport: server), transport: server, lastServer: "",
            label: "iPhone", form: "phone", use: .personal, skipDiscovery: true,
            onPaired: { _, _ in true })
        model.scanning = true
        model.scanned("http://192.0.2.10:8080/pair?invite=abcdefghijklmnop1234")
        XCTAssertFalse(model.scanning)
        await eventually("the code is on show") {
            model.step == .code(server: "http://192.0.2.10:8080", code: "101-201", invited: true)
        }
        let start = server.calls(to: "/api/pair/start")[0]
        XCTAssertEqual(start.body["invite"] as? String, "abcdefghijklmnop1234")
        XCTAssertEqual(start.body["use"] as? String, "personal")
        XCTAssertEqual(start.body["form"] as? String, "phone")
        XCTAssertEqual(start.body["platform"] as? String, "ios")
        model.stop()
    }

    func testACodeThatIsNotTheAdminsChangesNothing() {
        let server = FakeServer()
        let model = model(server)
        model.scanned("WIFI:S:home;T:WPA;P:secret;;")
        XCTAssertEqual(model.problem, .notOurCode)
        XCTAssertEqual(model.step, .choose(found: []))
        XCTAssertTrue(server.calls.isEmpty)
        model.scanUnavailable()
        XCTAssertEqual(model.problem, .noCamera)
    }

    func testWhatIsNotAnAddressAsksNothingOfTheNetwork() {
        let server = FakeServer()
        let model = model(server, typed: "not an address")
        model.connectTyped()
        XCTAssertEqual(model.problem, .badAddress)
        XCTAssertEqual(model.step, .choose(found: []))
        XCTAssertTrue(server.calls.isEmpty)
    }

    func testAServerThatRefusesOrIsNotThereIsSaidInWords() async {
        let server = FakeServer()
        server.startStatus = 403
        let model = model(server, typed: "192.0.2.10")
        model.connectTyped()
        await eventually("the refusal") { model.problem == .refused(.notOnHomeNetwork) }
        XCTAssertEqual(model.step, .choose(found: []))

        server.down = ["/api/pair/start"]
        model.connectTyped()
        await eventually("no answer") { model.problem == .cannotReach("http://192.0.2.10:8080") }
    }

    func testUsingAnotherServerGivesTheCodeBack() async {
        let server = FakeServer()
        let model = model(server, typed: "192.0.2.10")
        model.connectTyped()
        await eventually("the code is on show") { if case .code = model.step { return true } else { return false } }
        model.useAnotherServer()
        XCTAssertEqual(model.step, .choose(found: []))
        await eventually("the server is told") { !server.calls(to: "/api/pair/cancel").isEmpty }
    }
}

final class ServerFinderTests: XCTestCase {
    func testOnlyAServerThatAnswersAsHomeframeIsOne() async {
        let server = FakeServer()
        let finder = ServerFinder(transport: server)
        let yes = await finder.isHomeframe("http://192.0.2.10:8080")
        XCTAssertTrue(yes)
        server.healthz = ["status": "ok"]
        let other = await finder.isHomeframe("http://192.0.2.10:8080")
        XCTAssertFalse(other)
        server.down = ["/healthz"]
        let none = await finder.isHomeframe("http://192.0.2.10:8080")
        XCTAssertFalse(none)
    }

    func testTheFallbackTriesTheLastServerFirst() async {
        let server = FakeServer()
        let found = await ServerFinder(transport: server).fallback(last: "http://192.0.2.10:8080")
        XCTAssertEqual(found, FoundServer(name: "192.0.2.10:8080", base: "http://192.0.2.10:8080"))
        server.down = ["/healthz"]
        let none = await ServerFinder(transport: server).fallback(last: "")
        XCTAssertNil(none)
    }
}

final class PairingStoreTests: XCTestCase {
    func testThePairingIsKeptAndTheKeyIsInTheSecretStoreOnly() {
        let defaults = scratchDefaults()
        let secrets = MemorySecrets()
        let store = PairingStore(defaults: defaults, secrets: secrets)
        XCTAssertNil(store.load())
        let pairing = Pairing(serverURL: "http://192.0.2.10:8080", panelId: "den", token: "key-1",
                              discoverySecret: "found-it")
        XCTAssertTrue(store.save(pairing))
        XCTAssertEqual(PairingStore(defaults: defaults, secrets: secrets).load(), pairing)
        let plain = defaults.dictionaryRepresentation().values.compactMap { $0 as? String }
        XCTAssertFalse(plain.contains("key-1"))
        XCTAssertFalse(plain.contains("found-it"))
    }

    func testForgettingKeepsOnlyTheLastServersAddress() {
        let store = PairingStore(defaults: scratchDefaults(), secrets: MemorySecrets())
        store.save(Pairing(serverURL: "http://192.0.2.10:8080", panelId: "den", token: "key-1", discoverySecret: ""))
        store.clear()
        XCTAssertNil(store.load())
        XCTAssertEqual(store.lastServer, "http://192.0.2.10:8080")
    }

    func testAKeyThatCannotBeKeptIsNotAPairing() {
        final class Refusing: SecretStore {
            func get(_ key: String) -> String? { nil }
            func set(_ key: String, _ value: String) -> Bool { false }
            func delete(_ key: String) {}
        }
        let store = PairingStore(defaults: scratchDefaults(), secrets: Refusing())
        XCTAssertFalse(store.save(Pairing(serverURL: "http://192.0.2.10:8080", panelId: "den", token: "k", discoverySecret: "")))
        XCTAssertNil(store.load())
    }
}
