import XCTest
@testable import Homeframe

final class UseTests: XCTestCase {
    func testAPhoneIsSomebodysOwnAndATabletARooms() {
        XCTAssertEqual(Use.suggested(isPhone: true), .personal)
        XCTAssertEqual(Use.suggested(isPhone: false), .room)
        XCTAssertEqual(Use.parse("room"), .room)
        XCTAssertEqual(Use.parse("personal"), .personal)
        XCTAssertNil(Use.parse("kiosk"))
        XCTAssertNil(Use.parse(nil))
    }

    func testADevicePairedBeforeTheChoiceStaysARoomsScreen() {
        XCTAssertEqual(Use.current(stored: nil, paired: true), .room)
        XCTAssertEqual(Use.current(stored: "personal", paired: true), .personal)
        XCTAssertNil(Use.current(stored: nil, paired: false))
        XCTAssertNil(Use.current(stored: "", paired: false))
    }

    func testWhatTheServerSaysAboutThePersonalApp() {
        let state = PersonalState.from([
            "use": "personal", "person": ["name": "Sam", "user_id": "sam"],
            "public_url": "https://house.example", "messages": [],
        ])
        XCTAssertEqual(state, PersonalState(use: .personal, person: "Sam", publicURL: "https://house.example"))
        let bare = PersonalState.from(["use": "room", "person": NSNull(), "public_url": NSNull()])
        XCTAssertEqual(bare, PersonalState(use: .room, person: nil, publicURL: ""))
        // An address that is not https is never one to send the key to from outside.
        XCTAssertEqual(PersonalState.from(["public_url": "http://house.example"]).publicURL, "")
    }

    func testWhichAddressIsTriedFirst() {
        let lan = "http://192.0.2.10:8080", out = "https://house.example"
        XCTAssertEqual(ServerChoice.order(lan: lan, publicURL: out, lastGood: out, recheckLan: true), [lan, out])
        XCTAssertEqual(ServerChoice.order(lan: lan, publicURL: out, lastGood: out, recheckLan: false), [out, lan])
        XCTAssertEqual(ServerChoice.order(lan: lan + "/", publicURL: "", lastGood: "", recheckLan: false), [lan])
        XCTAssertEqual(ServerChoice.order(lan: lan, publicURL: out, lastGood: "https://old.example", recheckLan: false), [lan, out])
        XCTAssertEqual(ServerChoice.current(lan: lan, publicURL: out, lastGood: out), out)
        XCTAssertEqual(ServerChoice.current(lan: lan, publicURL: out, lastGood: ""), lan)
        XCTAssertEqual(ServerChoice.current(lan: lan, publicURL: "", lastGood: out), lan)
    }

    func testTheServersOwnPagesStayAndATappedLinkElsewhereLeaves() {
        let servers = ["http://192.0.2.10:8080", "https://house.example"]
        XCTAssertTrue(LinkPolicy.staysInApp(url: "http://192.0.2.10:8080/w/home", servers: servers, tapped: true))
        XCTAssertTrue(LinkPolicy.staysInApp(url: "https://house.example:443/panel", servers: servers, tapped: true))
        XCTAssertFalse(LinkPolicy.staysInApp(url: "https://example.org/recipe", servers: servers, tapped: true))
        XCTAssertFalse(LinkPolicy.staysInApp(url: "http://192.0.2.10:80801/x", servers: servers, tapped: true))
        XCTAssertFalse(LinkPolicy.staysInApp(url: "tel:5550100", servers: servers, tapped: true))
        // A redirect (a proxy's sign-in, and back) is not a tap: it stays.
        XCTAssertTrue(LinkPolicy.staysInApp(url: "https://auth.example/login", servers: servers, tapped: false))
        XCTAssertEqual(LinkPolicy.origin("HTTPS://House.Example/x"), "https://house.example:443")
        XCTAssertEqual(LinkPolicy.origin("http://192.0.2.10/x"), "http://192.0.2.10:80")
        XCTAssertNil(LinkPolicy.origin("about:blank"))
    }

    func testOnlyThePersonalAppsOwnBoardMayOpenItsSettings() {
        let servers = ["http://192.0.2.10:8080"]
        XCTAssertTrue(AppBridge.maySettings(use: .personal, page: "http://192.0.2.10:8080/w/home", servers: servers))
        XCTAssertFalse(AppBridge.maySettings(use: .room, page: "http://192.0.2.10:8080/w/home", servers: servers))
        XCTAssertFalse(AppBridge.maySettings(use: .personal, page: "https://auth.example/login", servers: servers))
        XCTAssertFalse(AppBridge.maySettings(use: .personal, page: nil, servers: servers))
        XCTAssertTrue(AppBridge.script.contains("window.HomeframeApp"))
        XCTAssertTrue(AppBridge.script.contains("openSettings"))
    }

    func testTheAdminsQrCode() {
        XCTAssertEqual(Scanned.parse("http://192.0.2.10:8080/pair?invite=abcdefghijklmnop1234"),
                       Scanned(base: "http://192.0.2.10:8080", invite: "abcdefghijklmnop1234"))
        XCTAssertEqual(Scanned.parse("  https://house.example/pair/?x=1&invite=ABCD_efgh-ijkl1234#top "),
                       Scanned(base: "https://house.example", invite: "ABCD_efgh-ijkl1234"))
        // The address alone still pairs, by the code.
        XCTAssertEqual(Scanned.parse("http://192.0.2.10:8080"), Scanned(base: "http://192.0.2.10:8080", invite: nil))
        XCTAssertEqual(Scanned.parse("http://192.0.2.10:8080/pair?invite=short"),
                       Scanned(base: "http://192.0.2.10:8080", invite: nil))
        XCTAssertEqual(Scanned.parse("http://192.0.2.10:8080/pair?invite=has%20spaces%20in%20it%20x"),
                       Scanned(base: "http://192.0.2.10:8080", invite: nil))
        // Not ours: another page, another scheme, not an address at all.
        XCTAssertNil(Scanned.parse("http://192.0.2.10:8080/admin"))
        XCTAssertNil(Scanned.parse("homeframe://pair?invite=abcdefghijklmnop1234"))
        XCTAssertNil(Scanned.parse("WIFI:S:home;T:WPA;P:secret;;"))
        XCTAssertNil(Scanned.parse(""))
    }
}
