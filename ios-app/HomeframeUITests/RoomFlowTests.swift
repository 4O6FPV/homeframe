import XCTest

/// A room's screen driven in a simulator against a real (demo) server: the
/// taps `simctl` cannot make. Not part of the `Homeframe` scheme's tests;
/// run one step at a time with the `HomeframeUITests` scheme (ios-app/README.md,
/// "The end-to-end run"). Every step expects the app to be paired already as
/// a room's screen.
///
/// The simulator has no camera: the app is launched with
/// `-hf.debug.fakeCamera YES` (debug builds only), which sends a drawn test
/// picture where the front camera's would be. `-hf.debug.silent YES` keeps
/// the Mac's speakers quiet.
///
/// `TEST_RUNNER_HF_SHOTS=/some/folder` keeps a screenshot of each step there.
final class RoomFlowTests: XCTestCase {
    private let app = XCUIApplication()

    override func setUp() {
        continueAfterFailure = true
        app.launchArguments = ["-hf.debug.fakeCamera", "YES", "-hf.debug.silent", "YES",
                               "-hf.debug.quietPermissions", "YES"]
    }

    private func shot(_ name: String) {
        let image = XCUIScreen.main.screenshot()
        let attachment = XCTAttachment(screenshot: image)
        attachment.name = name
        attachment.lifetime = .keepAlways
        add(attachment)
        guard let folder = ProcessInfo.processInfo.environment["HF_SHOTS"] else { return }
        try? image.pngRepresentation.write(to: URL(fileURLWithPath: folder).appendingPathComponent(name + ".png"))
    }

    /// Place a call to this screen from another end, by hand (a call that
    /// answers itself never shows the camera), with the household's camera in
    /// calls on for this screen. The board shows the call; Answer is tapped
    /// here, and the board then says the camera is on, with the app's picture.
    func testAnsweredCallShowsTheCamera() {
        app.launch()
        let web = app.webViews.firstMatch
        XCTAssertTrue(web.waitForExistence(timeout: 30), "the board is up")
        let answer = web.buttons["Answer"]
        XCTAssertTrue(answer.waitForExistence(timeout: 120), "a call rings on the board")
        shot("camera-1-rings")
        answer.tap()
        // A screen at rest takes the first touch to wake.
        sleep(2)
        if answer.exists { answer.tap() }
        let on = web.staticTexts["Your camera is on"]
        XCTAssertTrue(on.waitForExistence(timeout: 30), "the board says the camera is on")
        sleep(3)
        shot("camera-2-live")
        // The person here stops the camera: the board says so, the app follows the call's view.
        let stop = web.buttons["Stop camera"]
        if stop.waitForExistence(timeout: 5) {
            stop.tap()
            sleep(3)
            shot("camera-3-stopped")
            let start = web.buttons["Start camera"]
            if start.waitForExistence(timeout: 5) {
                start.tap()
                XCTAssertTrue(on.waitForExistence(timeout: 30), "back on")
                sleep(2)
                shot("camera-4-back-on")
            }
        }
        // `TEST_RUNNER_HF_HOLD=<seconds>`: the call stays up that long, for the other end to count pictures.
        if let hold = ProcessInfo.processInfo.environment["HF_HOLD"].flatMap(UInt32.init) {
            sleep(hold)
        }
    }
}
