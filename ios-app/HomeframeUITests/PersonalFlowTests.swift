import XCTest

/// The personal app driven in a simulator, for an end-to-end run against a
/// real (demo) server: the taps `simctl` cannot make. Not part of the
/// `Homeframe` scheme's tests, which touch no network; run one step at a time
/// with the `HomeframeUITests` scheme (ios-app/README.md, "The end-to-end
/// run"). Every step expects the app to be paired already as someone's own.
///
/// `TEST_RUNNER_HF_SHOTS=/some/folder` keeps a screenshot of each step there.
final class PersonalFlowTests: XCTestCase {
    private let app = XCUIApplication()
    private let springboard = XCUIApplication(bundleIdentifier: "com.apple.springboard")

    override func setUp() {
        continueAfterFailure = true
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

    private var said: String { ProcessInfo.processInfo.environment["HF_TEXT"] ?? "Dinner is ready" }

    /// The app's own question, then iOS's: both answered yes.
    func testAllowNotifications() {
        app.launch()
        let allow = app.buttons["Allow notifications"]
        XCTAssertTrue(allow.waitForExistence(timeout: 20), "the app asks after pairing")
        shot("notify-1-ask")
        allow.tap()
        let system = springboard.alerts.buttons["Allow"]
        XCTAssertTrue(system.waitForExistence(timeout: 10), "iOS asks")
        shot("notify-2-system")
        system.tap()
        sleep(2)
        shot("notify-3-board")
    }

    /// A message sent to this person shows as a banner over the open app, and
    /// a tap on it marks it seen. Send the message (`HF_TEXT`) before this runs.
    func testMessageArrivesAndATapMarksItSeen() {
        app.launch()
        let banner = springboard.staticTexts.containing(
            NSPredicate(format: "label CONTAINS %@", said)).firstMatch
        XCTAssertTrue(banner.waitForExistence(timeout: 90), "the message shows as a notification")
        shot("message-1-banner")
        banner.tap()
        sleep(3)
        shot("message-2-opened")
    }

    /// With the app closed: the message waits in Notification Center.
    func testMessageInNotificationCenter() {
        XCUIDevice.shared.press(.home)
        let top = springboard.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.0))
        top.press(forDuration: 0.1, thenDragTo: springboard.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.9)))
        let note = springboard.staticTexts.containing(
            NSPredicate(format: "label CONTAINS %@", said)).firstMatch
        XCTAssertTrue(note.waitForExistence(timeout: 20), "the message is in Notification Center")
        shot("message-3-notification-center")
    }

    /// The settings (opened at launch by `-hf.debug.settings YES`): the
    /// notifications section, and the scene the control runs.
    func testSettingsAndTheControlsScene() {
        app.launchArguments += ["-hf.debug.settings", "YES"]
        app.launch()
        XCTAssertTrue(app.navigationBars.firstMatch.waitForExistence(timeout: 20))
        app.swipeUp()
        shot("settings-1-personal")
        let row = app.staticTexts["It runs"]
        XCTAssertTrue(row.waitForExistence(timeout: 5), "the control's row")
        row.tap()
        let wanted = ProcessInfo.processInfo.environment["HF_TILE"] ?? ""
        let choice = wanted.isEmpty ? app.cells.buttons.firstMatch : app.buttons[wanted]
        XCTAssertTrue(choice.waitForExistence(timeout: 15), "the server's scenes and scripts")
        shot("settings-2-scenes")
        choice.tap()
        sleep(1)
        shot("settings-3-chosen")
    }

    /// The Home Screen's widget gallery, as far as a script can drive it: the
    /// app's widgets with this person's data, and each one added.
    func testWidgetGalleryAndPlacing() {
        XCUIDevice.shared.press(.home)
        sleep(1)
        XCUIDevice.shared.press(.home)
        let empty = springboard.coordinate(withNormalizedOffset: CGVector(dx: 0.12, dy: 0.825))
        empty.press(forDuration: 1.6)
        let edit = springboard.buttons["Edit"]
        if edit.waitForExistence(timeout: 5) {
            edit.tap()
            let add = springboard.buttons["Add Widget"]
            XCTAssertTrue(add.waitForExistence(timeout: 5))
            add.tap()
        } else {
            // iOS 16 and 17: a plus in the corner.
            let plus = springboard.buttons["Add Widget"]
            XCTAssertTrue(plus.waitForExistence(timeout: 5))
            plus.tap()
        }
        let search = springboard.searchFields.firstMatch
        XCTAssertTrue(search.waitForExistence(timeout: 10), "the widget gallery")
        search.tap()
        search.typeText("Homeframe")
        sleep(2)
        shot("widgets-1-search")
        let found = springboard.collectionViews.cells.containing(
            NSPredicate(format: "label CONTAINS[c] 'Homeframe'")).firstMatch
        XCTAssertTrue(found.waitForExistence(timeout: 10), "Homeframe is in the gallery")
        found.tap()
        let count = Int(ProcessInfo.processInfo.environment["HF_WIDGETS"] ?? "") ?? 3
        for page in 1...count {
            sleep(2)
            shot("widgets-2-gallery-\(page)")
            if page < count { springboard.swipeLeft() }
        }
        let place = springboard.buttons.containing(
            NSPredicate(format: "label CONTAINS[c] 'Add Widget'")).firstMatch
        if place.waitForExistence(timeout: 5) {
            place.tap()
            sleep(2)
            let done = springboard.buttons["Done"]
            if done.waitForExistence(timeout: 5) { done.tap() }
            sleep(3)
            shot("widgets-3-placed")
        }
    }

    /// iOS 17 and later: a chore ticked on the chores widget (`HF_CHORE`, its name).
    func testTickAChoreOnTheWidget() {
        XCUIDevice.shared.press(.home)
        let name = ProcessInfo.processInfo.environment["HF_CHORE"] ?? ""
        let chore = springboard.descendants(matching: .any).matching(
            NSPredicate(format: "label BEGINSWITH %@", name)).firstMatch
        XCTAssertTrue(chore.waitForExistence(timeout: 15), "the chore is on the widget")
        shot("chores-1-before")
        chore.tap()
        sleep(6)
        shot("chores-2-ticked")
    }

    /// iOS 18 and later: the control added to Control Center and pressed.
    func testAddTheControlAndPressIt() {
        XCUIDevice.shared.press(.home)
        let corner = springboard.coordinate(withNormalizedOffset: CGVector(dx: 0.9, dy: 0.0))
        corner.press(forDuration: 0.1, thenDragTo: springboard.coordinate(withNormalizedOffset: CGVector(dx: 0.7, dy: 0.6)))
        sleep(2)
        shot("control-1-control-center")
        springboard.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.93)).press(forDuration: 1.6)
        let add = springboard.buttons.containing(
            NSPredicate(format: "label CONTAINS[c] 'Add a Control'")).firstMatch
        XCTAssertTrue(add.waitForExistence(timeout: 8), "Control Center's edit mode")
        add.tap()
        let search = springboard.searchFields.firstMatch
        XCTAssertTrue(search.waitForExistence(timeout: 8), "the controls gallery")
        search.tap()
        search.typeText("Homeframe")
        sleep(2)
        shot("control-2-gallery")
        let ours = springboard.descendants(matching: .any).matching(
            NSPredicate(format: "label CONTAINS[c] 'Goodnight' OR label CONTAINS[c] 'Homeframe scene'")).firstMatch
        XCTAssertTrue(ours.waitForExistence(timeout: 8), "the Homeframe control is offered")
        ours.tap()
        sleep(2)
        shot("control-3-added")
        // Leave edit mode, then press the control.
        springboard.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.97)).tap()
        sleep(1)
        let control = springboard.descendants(matching: .any).matching(
            NSPredicate(format: "label CONTAINS[c] 'Goodnight'")).firstMatch
        if control.waitForExistence(timeout: 5) {
            control.tap()
            sleep(4)
            shot("control-4-pressed")
        }
    }

    /// The Home Screen as it is (after widgets were placed).
    func testHomeScreen() {
        XCUIDevice.shared.press(.home)
        sleep(4)
        shot(ProcessInfo.processInfo.environment["HF_NAME"] ?? "home")
    }
}
