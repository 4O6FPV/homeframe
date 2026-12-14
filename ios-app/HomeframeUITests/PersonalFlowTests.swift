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

    /// The message's notification on the system's side. iOS 17 and later give
    /// a banner its own text elements; iOS 16 gives the whole banner one
    /// element whose label holds the app, the title and the text. Any element
    /// of SpringBoard's whose label holds the message matches both.
    private var notification: XCUIElement {
        springboard.descendants(matching: .any).matching(
            NSPredicate(format: "label CONTAINS %@", said)).firstMatch
    }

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
        let banner = notification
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
        let note = notification
        XCTAssertTrue(note.waitForExistence(timeout: 20), "the message is in Notification Center")
        shot("message-3-notification-center")
    }

    /// Quick add from the plus over the board: a list item (`HF_TEXT`) added
    /// and the sheet closed. Check the server's list after.
    func testQuickAddAListItem() {
        app.launch()
        let plus = app.buttons["quick-add"]
        XCTAssertTrue(plus.waitForExistence(timeout: 20), "the plus over the board")
        plus.tap()
        let field = app.textFields["quick-title"]
        XCTAssertTrue(field.waitForExistence(timeout: 10), "quick add opens")
        let kind = app.segmentedControls.buttons["To-do"]
        if kind.exists { kind.tap() }
        field.tap()
        field.typeText(said)
        shot("quick-1-typed")
        app.navigationBars.buttons["Add"].tap()
        // "Added to …" shows for under a second before the sheet closes: a
        // slow query can miss it. A refusal keeps the sheet open with its words.
        let words = app.staticTexts["quick-said"]
        if words.waitForExistence(timeout: 3) {
            shot("quick-2-added")
            XCTAssertFalse(words.label.hasPrefix("Couldn"), "the server took it: \(words.label)")
        }
        XCTAssertTrue(field.waitForNonExistence(timeout: 10), "the sheet closes, so nothing was refused")
        shot("quick-3-closed")
    }

    /// The household inbox: its notification ("2 things from …", `HF_INBOX`)
    /// shows, a tap opens the inbox at that item, and the first proposal this
    /// person may approve is approved through the edit sheet (so a proposal
    /// with no list gets the one the sheet shows).
    func testInboxNotificationOpensTheInbox() {
        app.launch()
        let headline = ProcessInfo.processInfo.environment["HF_INBOX"] ?? "things from"
        let note = springboard.descendants(matching: .any).matching(
            NSPredicate(format: "label CONTAINS %@", headline)).firstMatch
        XCTAssertTrue(note.waitForExistence(timeout: 90), "the inbox's notification shows")
        shot("inbox-1-notification")
        note.tap()
        let approve = app.buttons["Approve"].firstMatch
        XCTAssertTrue(approve.waitForExistence(timeout: 15), "the inbox opens with a proposal to approve")
        shot("inbox-2-open")
        app.buttons["Edit"].firstMatch.tap()
        let sheetApprove = app.navigationBars.buttons["Approve"]
        XCTAssertTrue(sheetApprove.waitForExistence(timeout: 10), "the edit sheet")
        shot("inbox-3-edit")
        sheetApprove.tap()
        let words = app.staticTexts["inbox-said"]
        XCTAssertTrue(words.waitForExistence(timeout: 15), "the inbox says what happened")
        XCTAssertTrue(words.label.hasPrefix("Added"), "approved: \(words.label)")
        shot("inbox-4-approved")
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

    /// iOS 18 and later: the control added to Control Center and pressed
    /// (`HF_CONTROL`: the Quick add one, by its label).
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
        // `HF_CONTROL`: which control, by a word of its label ("Quick add"); else the scene's.
        let wanted = ProcessInfo.processInfo.environment["HF_CONTROL"] ?? ""
        let offered = wanted.isEmpty
            ? NSPredicate(format: "label CONTAINS[c] 'Goodnight' OR label CONTAINS[c] 'Homeframe scene'")
            : NSPredicate(format: "label CONTAINS[c] %@", wanted)
        let ours = springboard.descendants(matching: .any).matching(offered).firstMatch
        XCTAssertTrue(ours.waitForExistence(timeout: 8), "the Homeframe control is offered")
        ours.tap()
        sleep(2)
        shot("control-3-added")
        // Leave edit mode, then press the control.
        springboard.coordinate(withNormalizedOffset: CGVector(dx: 0.5, dy: 0.97)).tap()
        sleep(1)
        let control = springboard.descendants(matching: .any).matching(
            NSPredicate(format: "label CONTAINS[c] %@", wanted.isEmpty ? "Goodnight" : wanted)).firstMatch
        if control.waitForExistence(timeout: 5) {
            control.tap()
            sleep(4)
            shot("control-4-pressed")
        }
    }

    /// iOS 18 and later: a control already in Control Center pressed
    /// (`HF_CONTROL`, a word of its label), and what is in front after it.
    func testPressTheControl() {
        XCUIDevice.shared.press(.home)
        let corner = springboard.coordinate(withNormalizedOffset: CGVector(dx: 0.9, dy: 0.0))
        corner.press(forDuration: 0.1, thenDragTo: springboard.coordinate(withNormalizedOffset: CGVector(dx: 0.7, dy: 0.6)))
        sleep(2)
        let wanted = ProcessInfo.processInfo.environment["HF_CONTROL"] ?? "Goodnight"
        let control = springboard.descendants(matching: .any).matching(
            NSPredicate(format: "label CONTAINS[c] %@", wanted)).firstMatch
        XCTAssertTrue(control.waitForExistence(timeout: 5), "the control is in Control Center")
        control.tap()
        sleep(4)
        shot("control-5-after-press")
    }

    /// The Home Screen as it is (after widgets were placed).
    func testHomeScreen() {
        XCUIDevice.shared.press(.home)
        sleep(4)
        shot(ProcessInfo.processInfo.environment["HF_NAME"] ?? "home")
    }
}
