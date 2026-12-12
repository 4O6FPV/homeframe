import XCTest
@testable import Homeframe

final class DirectiveTests: XCTestCase {
    func testTheDirectivesTheAppActsOn() {
        XCTAssertEqual(Directive.parse(#"{"type":"screen_power","on":true}"#), .screenPower(on: true))
        XCTAssertEqual(Directive.parse(#"{"type":"screen_power"}"#), .screenPower(on: false))
        XCTAssertEqual(Directive.parse(#"{"type":"screensaver","state":"on","mode":"night"}"#),
                       .screensaver(on: true, mode: "night"))
        XCTAssertEqual(Directive.parse(#"{"type":"screensaver","state":"off"}"#), .screensaver(on: false, mode: nil))
        XCTAssertEqual(Directive.parse(#"{"type":"brightness","percent":12}"#), .brightness(percent: 12, rampMs: 0))
        XCTAssertEqual(Directive.parse(#"{"type":"brightness","percent":140,"ramp_ms":99999}"#),
                       .brightness(percent: 100, rampMs: 30_000))
        XCTAssertEqual(Directive.parse(#"{"type":"navigate","url":"/panel"}"#), .navigate(url: "/panel"))
        XCTAssertEqual(Directive.parse(#"{"type":"reload"}"#), .reload)
        XCTAssertEqual(Directive.parse(#"{"type":"agent_config"}"#), .reconfigure)
        XCTAssertEqual(Directive.parse(#"{"type":"ping"}"#), .ping)
    }

    func testWhatItDoesNotKnowIsIgnoredNeverAnError() {
        XCTAssertEqual(Directive.parse(#"{"type":"volume","percent":40}"#), .ignored(type: "volume"))
        XCTAssertEqual(Directive.parse(#"{"type":"hello"}"#), .ignored(type: "hello"))
        XCTAssertEqual(Directive.parse(#"{"type":"brightness"}"#), .ignored(type: "brightness"))
        XCTAssertEqual(Directive.parse(#"{"type":"brightness","percent":true}"#), .ignored(type: "brightness"))
        XCTAssertEqual(Directive.parse(#"{"type":"navigate","url":""}"#), .ignored(type: "navigate"))
        XCTAssertEqual(Directive.parse(#"{}"#), .ignored(type: nil))
        XCTAssertNil(Directive.parse("[1,2]"))
        XCTAssertNil(Directive.parse("not json"))
    }
}

final class ScreenControllerTests: XCTestCase {
    private func controller() -> ScreenController {
        ScreenController(serverURL: { "http://h:8080" })
    }

    func testOffThenATouchWakesAtTheDayLevel() {
        let screen = controller()
        XCTAssertEqual(screen.handle(.screenPower(on: false)), [.powerOff])
        XCTAssertEqual(screen.reportedState, "off")
        XCTAssertEqual(screen.handle(.screenPower(on: false)), [])
        XCTAssertEqual(screen.onTouch(), [.powerOn, .setBrightness(percent: 100, rampMs: 0)])
        XCTAssertEqual(screen.reportedState, "on")
        XCTAssertEqual(screen.onTouch(), [])
    }

    func testARestingFaceIsThePagesAndThePowerOnBesideItIsNotAWake() {
        let screen = controller()
        XCTAssertEqual(screen.handle(.screensaver(on: true, mode: "night")), [])
        XCTAssertEqual(screen.reportedState, "screensaver")
        // The scheduler's power-on beside a resting face: still resting.
        XCTAssertEqual(screen.handle(.screenPower(on: true)), [])
        XCTAssertEqual(screen.reportedState, "screensaver")
        XCTAssertEqual(screen.handle(.screensaver(on: false, mode: nil)),
                       [.powerOn, .setBrightness(percent: 100, rampMs: 0)])
    }

    func testARestingFaceAfterOffLightsTheGlassAgain() {
        let screen = controller()
        _ = screen.handle(.screenPower(on: false))
        XCTAssertEqual(screen.handle(.screensaver(on: true, mode: "clock")), [.powerOn])
        XCTAssertEqual(screen.reportedState, "screensaver")
        // A face it does not know rests on black.
        XCTAssertEqual(screen.handle(.screensaver(on: true, mode: "lava")), [])
        XCTAssertEqual(screen.applied, "black")
    }

    func testTheNightLevelIsKeptForTheReport() {
        let screen = controller()
        XCTAssertEqual(screen.handle(.brightness(percent: 7, rampMs: 400)), [.setBrightness(percent: 7, rampMs: 400)])
        XCTAssertEqual(screen.brightness, 7)
    }

    func testNavigateReloadPingAndReconfigure() {
        let screen = controller()
        XCTAssertEqual(screen.handle(.navigate(url: "/dashboards/den")), [.navigate(url: "http://h:8080/dashboards/den")])
        XCTAssertEqual(screen.handle(.reload), [.reload])
        XCTAssertEqual(screen.handle(.ping), [.pong])
        XCTAssertEqual(screen.handle(.reconfigure), [.reconfigure])
        XCTAssertEqual(screen.handle(.ignored(type: "volume")), [])
    }
}

final class LogicTests: XCTestCase {
    func testFiveTapsInTheCornerWithinThreeSeconds() {
        var taps = ExitTapDetector()
        for index in 0..<4 { XCTAssertFalse(taps.onTap(x: 10, y: 10, at: Double(index) * 0.3)) }
        XCTAssertTrue(taps.onTap(x: 90, y: 90, at: 1.5))
        // It starts over after opening.
        XCTAssertFalse(taps.onTap(x: 10, y: 10, at: 1.6))
    }

    func testATapElsewhereOrTapsTooSlowStartOver() {
        var taps = ExitTapDetector()
        for index in 0..<4 { _ = taps.onTap(x: 10, y: 10, at: Double(index) * 0.1) }
        XCTAssertFalse(taps.onTap(x: 400, y: 300, at: 0.5))
        XCTAssertFalse(taps.onTap(x: 10, y: 10, at: 0.6))
        var slow = ExitTapDetector()
        for index in 0..<8 { XCTAssertFalse(slow.onTap(x: 10, y: 10, at: Double(index))) }
    }

    func testTheWaitDoublesToItsCapAndStartsOver() {
        var backoff = Backoff(initial: 2, cap: 10)
        backoff.random = { 0.5 }
        XCTAssertEqual([backoff.next(), backoff.next(), backoff.next(), backoff.next()], [2, 4, 8, 10])
        backoff.reset()
        XCTAssertEqual(backoff.next(), 2)
        backoff.random = { 0 }
        XCTAssertEqual(backoff.next(), 3)
    }

    func testAbsentKeysChangeNothingInTheConfig() {
        var config = AgentConfig().merged(["kiosk_path": "/panel", "heartbeat_seconds": 45, "exit_pin": "4821"])
        XCTAssertEqual(config, AgentConfig(kioskPath: "/panel", heartbeatSeconds: 45, exitPin: "4821"))
        // A report's reply says nothing of the PIN: it stays.
        config = config.merged(["ok": true, "kiosk_path": "/panel"])
        XCTAssertEqual(config.exitPin, "4821")
        XCTAssertEqual(config.heartbeatSeconds, 45)
        // The config's null takes it away; nonsense is not adopted.
        config = config.merged(["exit_pin": NSNull(), "kiosk_path": "panel", "heartbeat_seconds": 1])
        XCTAssertNil(config.exitPin)
        XCTAssertEqual(config.kioskPath, "/panel")
        XCTAssertEqual(config.heartbeatSeconds, 45)
    }

    func testTheReportIsAnIosTabletsAndSaysOnlyWhatItKnows() {
        let full = DeviceReport(
            screenState: "on", brightness: 140, appVersion: "0.1.0", touched: true, appForeground: true,
            battery: 71, plugged: true, charging: true, network: "wifi").json
        XCTAssertEqual(full["platform"] as? String, "ios")
        XCTAssertEqual(full["agent_version"] as? String, "0.1.0")
        XCTAssertEqual(full["brightness"] as? Int, 100)
        XCTAssertEqual(full["battery"] as? Int, 71)
        XCTAssertEqual(full["plugged"] as? Bool, true)
        XCTAssertEqual(full["network"] as? String, "wifi")
        XCTAssertEqual(full["touched"] as? Bool, true)

        let bare = DeviceReport(
            screenState: "off", brightness: 0, appVersion: "0.1.0", touched: false, appForeground: false,
            battery: nil, plugged: nil, charging: nil, network: "cellular").json
        XCTAssertEqual(Set(bare.keys), ["platform", "screen_state", "brightness", "agent_version",
                                        "touched", "app_foreground"])
        // Nothing the device cannot say truthfully.
        for key in ["power_ok", "lockdown", "disk_free_mb", "uptime_s"] { XCTAssertNil(full[key], key) }
    }

    func testGuidedAccessIsTheLockTheReportNames() {
        func report(_ guided: Bool?) -> [String: Any] {
            DeviceReport(screenState: "on", brightness: 100, appVersion: "0.2.0", touched: false,
                         appForeground: true, battery: nil, plugged: nil, charging: nil, network: nil,
                         guidedAccess: guided).json
        }
        XCTAssertEqual(report(true)["lockdown"] as? String, "guided_access")
        XCTAssertEqual(report(false)["lockdown"] as? String, "none")
        XCTAssertNil(report(nil)["lockdown"])
    }

    func testTheUseDirectiveAndTheConfigsUse() {
        XCTAssertEqual(Directive.parse(#"{"type":"use","use":"personal"}"#), .use(.personal))
        XCTAssertEqual(Directive.parse(#"{"type":"use","use":"room"}"#), .use(.room))
        XCTAssertEqual(Directive.parse(#"{"type":"use","use":"wall"}"#), .ignored(type: "use"))
        var config = AgentConfig().merged(["use": "personal", "public_url": "https://house.example"])
        XCTAssertEqual(config.use, .personal)
        XCTAssertEqual(config.publicURL, "https://house.example")
        // A report's reply says neither: nothing changes.
        config = config.merged(["ok": true])
        XCTAssertEqual(config.use, .personal)
        XCTAssertEqual(config.publicURL, "https://house.example")
        // Only https is an address to leave the house by.
        XCTAssertEqual(config.merged(["public_url": "http://house.example"]).publicURL, "")
    }

    func testTheBatterysLevelAsAPercent() {
        XCTAssertEqual(DeviceReport.percent(level: 0.71), 71)
        XCTAssertEqual(DeviceReport.percent(level: 1), 100)
        XCTAssertNil(DeviceReport.percent(level: -1))
    }
}
