import XCTest
@testable import Homeframe

final class PairLogicTests: XCTestCase {
    func testATypedAddressBecomesTheServersBase() {
        XCTAssertEqual(PairLogic.normalize("192.0.2.5"), "http://192.0.2.5:8080")
        XCTAssertEqual(PairLogic.normalize("  192.0.2.5:9000/ "), "http://192.0.2.5:9000")
        XCTAssertEqual(PairLogic.normalize("homeframe.local"), "http://homeframe.local:8080")
        XCTAssertEqual(PairLogic.normalize("HTTP://homeframe.local:8080/admin"), "http://homeframe.local:8080")
        // https keeps its own port: a proxy's address is as it was typed.
        XCTAssertEqual(PairLogic.normalize("https://home.example.com"), "https://home.example.com")
        XCTAssertEqual(PairLogic.normalize("https://home.example.com:8443/"), "https://home.example.com:8443")
    }

    func testWhatIsNotAnAddressIsRefused() {
        for typed in ["", "   ", "two words", "ftp://192.0.2.5", ":8080", "192.0.2.5:0",
                      "192.0.2.5:70000", "ho$t", "http://"] {
            XCTAssertNil(PairLogic.normalize(typed), typed)
        }
    }

    func testCandidatesStartWithTheLastServerEachOnce() {
        XCTAssertEqual(PairLogic.candidates(last: "http://192.0.2.5:8080"), [
            "http://192.0.2.5:8080", "http://homeframe.local:8080", "http://homeframe:8080",
        ])
        XCTAssertEqual(PairLogic.candidates(last: ""), [
            "http://homeframe.local:8080", "http://homeframe:8080",
        ])
        XCTAssertEqual(PairLogic.candidates(last: "homeframe.local").count, 2)
    }

    func testOnlyAHomeframeHealthAnswerCounts() {
        func body(_ text: String) -> Data { Data(text.utf8) }
        XCTAssertTrue(PairLogic.isHomeframe(body(#"{"status":"ok","setup_complete":true,"version":"1.2.3"}"#)))
        XCTAssertTrue(PairLogic.isHomeframe(body(#"{"status":"ok","setup_complete":false,"version":"1"}"#)))
        XCTAssertFalse(PairLogic.isHomeframe(body(#"{"status":"ok"}"#)))
        XCTAssertFalse(PairLogic.isHomeframe(body(#"{"status":"starting","setup_complete":true,"version":"1"}"#)))
        XCTAssertFalse(PairLogic.isHomeframe(body("<html>It works!</html>")))
    }

    func testTheWaitsAnswers() throws {
        func wait(_ text: String) throws -> PairLogic.Wait { try PairLogic.parseWait(Data(text.utf8)) }
        XCTAssertEqual(try wait(#"{"status":"waiting"}"#), .waiting)
        XCTAssertEqual(try wait(#"{"status":"something new"}"#), .waiting)
        XCTAssertEqual(try wait(#"{"status":"expired"}"#), .expired)
        XCTAssertEqual(
            try wait(#"{"status":"paired","kind":"tablet","panel_id":"den","token":"k","discovery_secret":"d","use":"room"}"#),
            .paired(.init(panelId: "den", token: "k", discoverySecret: "d", use: "room")))
        // A server from before the use: nothing said.
        XCTAssertEqual(
            try wait(#"{"status":"paired","panel_id":"den","token":"k"}"#),
            .paired(.init(panelId: "den", token: "k", discoverySecret: "", use: nil)))
        XCTAssertThrowsError(try wait(#"{"status":"paired","panel_id":"den"}"#))
        XCTAssertThrowsError(try wait("not json"))
    }

    func testTheCodeAsShownAndAsSpoken() {
        XCTAssertEqual(PairLogic.shown("123-456"), "123-456")
        XCTAssertEqual(PairLogic.shown("123456"), "123 456")
        XCTAssertEqual(PairLogic.shown("123 456"), "123 456")
        XCTAssertEqual(PairLogic.spoken("123-456"), "1 2 3 4 5 6")
    }

    func testRefusalsByStatus() {
        XCTAssertEqual(PairLogic.Refusal(status: 403), .notOnHomeNetwork)
        XCTAssertEqual(PairLogic.Refusal(status: 429), .tooMany)
        XCTAssertEqual(PairLogic.Refusal(status: 404), .serverTooOld)
        XCTAssertEqual(PairLogic.Refusal(status: 500), .other(500))
    }

    func testTheFormTheAdminNamesItBy() {
        XCTAssertEqual(PairLogic.form(isPhone: false), "tablet")
        XCTAssertEqual(PairLogic.form(isPhone: true), "phone")
    }
}

final class UrlsTests: XCTestCase {
    func testTheBoardIsThePanelPageWithTheKey() {
        XCTAssertEqual(Urls.kiosk(server: "http://192.0.2.5:8080/", path: "/panel", token: "a b+c/="),
                       "http://192.0.2.5:8080/panel?token=a%20b%2Bc%2F%3D")
        XCTAssertEqual(Urls.kiosk(server: "http://192.0.2.5:8080", path: "/panel?x=1", token: "k"),
                       "http://192.0.2.5:8080/panel?x=1&token=k")
    }

    func testANavigateTargetIsMadeAbsolute() {
        XCTAssertEqual(Urls.absolute(server: "http://h:8080/", url: "/dashboards/den"), "http://h:8080/dashboards/den")
        XCTAssertEqual(Urls.absolute(server: "http://h:8080", url: "https://example.com/x"), "https://example.com/x")
    }

    func testTheDirectiveSocketsAddress() {
        XCTAssertEqual(Urls.websocket(server: "http://h:8080/"), "ws://h:8080/api/agent/ws")
        XCTAssertEqual(Urls.websocket(server: "https://home.example.com"), "wss://home.example.com/api/agent/ws")
    }

    func testTheKeyNeverReachesALog() {
        XCTAssertEqual(Urls.bare("http://h:8080/panel?token=secret"), "http://h:8080/panel")
    }

    func testOnlyTheServersOwnPagesAreHome() {
        XCTAssertTrue(Urls.onServer(server: "http://h:8080", url: "http://h:8080/panel?token=k"))
        XCTAssertTrue(Urls.onServer(server: "http://h:8080/", url: "http://h:8080"))
        XCTAssertFalse(Urls.onServer(server: "http://h:8080", url: "http://h:80801/panel"))
        XCTAssertFalse(Urls.onServer(server: "http://h:8080", url: "https://example.com/"))
        XCTAssertFalse(Urls.onServer(server: "http://h:8080", url: nil))
    }
}
