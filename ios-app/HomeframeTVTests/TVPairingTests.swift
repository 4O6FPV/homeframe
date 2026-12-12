import XCTest
@testable import HomeframeTV

final class TVPairingTests: XCTestCase {
    func testStartBodyAsksAsAnAppleTV() {
        let body = TVPairLogic.startBody(label: "Apple TV")
        XCTAssertEqual(body["kind"] as? String, "tv")
        XCTAssertEqual(body["platform"] as? String, "tvos")
        XCTAssertEqual(body["label"] as? String, "Apple TV")
    }

    private func wait(_ text: String) throws -> PairWait<TVPairLogic.Delivery> {
        try TVPairLogic.parseWait(Data(text.utf8))
    }

    func testWaitingAndExpired() throws {
        guard case .waiting = try wait(#"{"status": "waiting"}"#) else { return XCTFail("waiting") }
        guard case .expired = try wait(#"{"status": "expired"}"#) else { return XCTFail("expired") }
        // A word a newer server might say: keep waiting.
        guard case .waiting = try wait(#"{"status": "soon"}"#) else { return XCTFail("unknown") }
    }

    func testPairedCarriesTheKeyAndTheRoom() throws {
        let answer = try wait("""
        {"status": "paired", "kind": "tv", "tv_id": "den-tv", "room": "den", "token": "k1",
         "hub_url": "http://192.0.2.7:8520", "ha_url": "", "ha_token": "", "discovery_secret": "d1"}
        """)
        guard case .paired(let delivery) = answer else { return XCTFail("paired") }
        XCTAssertEqual(delivery.tvId, "den-tv")
        XCTAssertEqual(delivery.room, "den")
        XCTAssertEqual(delivery.token, "k1")
        XCTAssertEqual(delivery.hubURL, "http://192.0.2.7:8520")
        XCTAssertEqual(delivery.discoverySecret, "d1")
    }

    func testAnAnswerThatIsNotOneIsAnError() {
        XCTAssertThrowsError(try wait("<html>"))
        XCTAssertThrowsError(try wait("[]"))
        XCTAssertThrowsError(try wait(#"{"status": "paired", "room": "den"}"#), "no key")
        XCTAssertThrowsError(try wait(#"{"status": "paired", "token": "k"}"#), "no room")
    }

    func testTheTVListenerIsTheServersAnswerOrTheTVPortOfThePairingHost() {
        XCTAssertEqual(TVPairLogic.hubURL(given: "http://192.0.2.7:8520/", base: "http://192.0.2.9:8080"),
                       "http://192.0.2.7:8520")
        XCTAssertEqual(TVPairLogic.hubURL(given: "", base: "http://192.0.2.9:8080"), "http://192.0.2.9:8520")
        XCTAssertEqual(TVPairLogic.hubURL(given: "", base: "https://home.example/"), "https://home.example:8520")
        XCTAssertEqual(TVPairLogic.hubURL(given: "", base: "http://[fd00::7]:8080"), "http://[fd00::7]:8520")
        XCTAssertEqual(TVPairLogic.hubURL(given: "", base: "http://192.0.2.9:8080", tvPort: 9000),
                       "http://192.0.2.9:9000")
    }

    func testTheSocketAddressNeverCarriesTheKey() {
        XCTAssertEqual(TVPairLogic.socketURL(hub: "http://192.0.2.7:8520/")?.absoluteString,
                       "ws://192.0.2.7:8520/api/tv/ws")
        XCTAssertEqual(TVPairLogic.socketURL(hub: "https://home.example")?.absoluteString,
                       "wss://home.example/api/tv/ws")
        XCTAssertNil(TVPairLogic.socketURL(hub: "ftp://nope"))
        XCTAssertNil(TVPairLogic.socketURL(hub: ""))
    }

    // MARK: the store

    private func store() -> (TVStore, UserDefaults) {
        let name = "tv-tests-\(UUID().uuidString)"
        let defaults = UserDefaults(suiteName: name)!
        addTeardownBlock { defaults.removePersistentDomain(forName: name) }
        return (TVStore(defaults: defaults, secrets: MemorySecrets()), defaults)
    }

    func testThePairingIsKeptAndForgotten() {
        let (store, defaults) = store()
        XCTAssertNil(store.load())
        let pairing = TVPairing(hubURL: "http://192.0.2.7:8520", pairServer: "http://192.0.2.7:8080",
                                tvId: "den-tv", room: "den", token: "k1", discoverySecret: "d1")
        XCTAssertTrue(store.save(pairing))
        XCTAssertEqual(store.load(), pairing)
        // The key is a secret: never in the plain settings.
        XCTAssertFalse(defaults.dictionaryRepresentation().values.contains { ($0 as? String) == "k1" })
        store.move(hub: "http://192.0.2.8:8520")
        XCTAssertEqual(store.load()?.hubURL, "http://192.0.2.8:8520")
        store.clear()
        XCTAssertNil(store.load())
    }
}
