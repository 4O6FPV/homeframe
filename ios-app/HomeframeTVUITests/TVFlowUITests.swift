import XCTest

/// The Apple TV app driven with the remote in a simulator, for an end-to-end
/// run against a real (demo) server: the presses `simctl` cannot make, and the
/// proof that every screen works by the remote's arrows, Select, Menu and
/// Play/Pause alone. Not part of the `HomeframeTV` scheme's tests, which touch
/// no network; run with the `HomeframeTVUITests` scheme (docs/APPLE-TV.md, "For
/// developers"). Every test expects the app to be paired already.
///
/// `TEST_RUNNER_HF_SHOTS=/some/folder` keeps a screenshot of each step there.
final class TVFlowUITests: XCTestCase {
    private let app = XCUIApplication()
    private let remote = XCUIRemote.shared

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

    private func press(_ button: XCUIRemote.Button, _ times: Int = 1) {
        for _ in 0..<times {
            remote.press(button)
            usleep(450_000)
        }
    }

    /// Left or right along a row until `id` has the focus.
    private func walk(to id: String) {
        for direction in [XCUIRemote.Button.left, .right] {
            var steps = 0
            while focused != id && steps < 6 { press(direction); steps += 1 }
        }
    }

    /// The one element that has the focus, by its identifier or label.
    private var focused: String {
        let element = app.descendants(matching: .any).matching(NSPredicate(format: "hasFocus == true")).firstMatch
        guard element.exists else { return "" }
        return element.identifier.isEmpty ? element.label : element.identifier
    }

    private func home() -> XCUIElement {
        app.launch()
        let lights = app.buttons["tile-lights"]
        XCTAssertTrue(lights.waitForExistence(timeout: 30), "the home screen comes up, paired")
        sleep(2)
        return lights
    }

    /// The home screen opens with the focus on the Lights tile; the arrows walk
    /// both rows; Select opens the lights; a light turns off and on; Menu comes
    /// back to the tile it left from.
    func testHomeAndLightsByRemote() {
        let lights = home()
        XCTAssertTrue(lights.hasFocus, "focus starts on the Lights tile, was on \(focused)")
        shot("ui-1-home")
        press(.right)
        XCTAssertFalse(lights.hasFocus, "Right moves along the row")
        XCTAssertFalse(focused.isEmpty, "something always has the focus")
        press(.left)
        XCTAssertTrue(lights.hasFocus)
        press(.down)
        XCTAssertEqual(focused, "tile-cameras", "Down reaches the row of screens")
        press(.right, 4)
        XCTAssertEqual(focused, "tile-settings")
        press(.left, 4)
        press(.up)
        XCTAssertTrue(lights.hasFocus, "and Up comes back")

        press(.select)
        let all = app.buttons["light-all"]
        XCTAssertTrue(all.waitForExistence(timeout: 5), "Select opens the lights")
        sleep(1)
        XCTAssertTrue(all.hasFocus, "focus starts on the first row, was on \(focused)")
        shot("ui-2-lights")
        press(.down)
        let first = focused
        XCTAssertTrue(first.hasPrefix("light-"), "Down reaches a light, got \(first)")
        let light = app.buttons[first]
        let before = light.label
        press(.select)
        sleep(2)
        let switched = light.label
        XCTAssertNotEqual(switched, before, "Select switched it: the server's new state shows")
        shot("ui-3-light-switched")
        press(.select)
        sleep(2)
        // On again (a house may bring it back at another level than it had).
        let level = light.label
        XCTAssertNotEqual(level, switched, "and back")
        // The arrows only move the focus: Right goes to the dimmer button, and changes nothing.
        press(.right)
        XCTAssertNotEqual(focused, first)
        XCTAssertEqual(light.label, level)
        press(.select)
        sleep(2)
        XCTAssertNotEqual(light.label, level, "the dimmer button dimmed it")
        shot("ui-4-light-dimmed")
        press(.right)
        press(.select)
        sleep(2)
        XCTAssertEqual(light.label, level, "and the brighter button brought it back")
        press(.menu)
        XCTAssertTrue(lights.waitForExistence(timeout: 5))
        sleep(1)
        XCTAssertTrue(lights.hasFocus, "Menu comes back to the tile it left from, was on \(focused)")
    }

    /// The cameras: the grid, one full screen, Left and Right for another, Menu back a level at a time.
    func testCamerasByRemote() {
        _ = home()
        press(.down)
        XCTAssertEqual(focused, "tile-cameras")
        press(.select)
        sleep(6)
        let grid = focused
        XCTAssertTrue(grid.hasPrefix("camera-"), "focus is on a camera, got \(grid)")
        shot("ui-5-cameras")
        press(.right)
        XCTAssertNotEqual(focused, grid, "Right moves to the next camera")
        press(.left)
        press(.select)
        let full = app.descendants(matching: .any).matching(identifier: "camera-full").firstMatch
        XCTAssertTrue(full.waitForExistence(timeout: 5), "Select opens the camera full screen")
        sleep(3)
        shot("ui-6-camera-full")
        let name = full.label
        press(.right)
        sleep(3)
        XCTAssertNotEqual(full.label, name, "Right shows another camera")
        shot("ui-7-camera-next")
        press(.menu)
        sleep(1)
        XCTAssertEqual(focused, grid, "Menu: back on the grid, where it was")
        press(.menu)
        sleep(1)
        XCTAssertEqual(focused, "tile-cameras", "Menu again: home")
    }

    /// Music with a speaker playing: Play/Pause on the remote pauses it from the
    /// home screen; the music screen's button plays it again. Then the brief.
    func testMusicAndBriefByRemote() {
        _ = home()
        let card = app.buttons["home-nowplaying"]
        XCTAssertTrue(card.waitForExistence(timeout: 10), "something is playing in the demo house")
        shot("ui-8-home-playing")
        press(.playPause)
        sleep(3)
        shot("ui-9-home-paused")
        press(.down)
        press(.right)
        XCTAssertEqual(focused, "tile-music")
        press(.select)
        sleep(2)
        shot("ui-10-music")
        press(.select)
        sleep(3)
        shot("ui-11-music-playing")
        press(.menu)
        sleep(1)
        XCTAssertEqual(focused, "tile-music")
        press(.right)
        XCTAssertEqual(focused, "tile-brief")
        press(.select)
        XCTAssertTrue(app.descendants(matching: .any).matching(identifier: "brief").firstMatch
            .waitForExistence(timeout: 5), "Select opens the brief")
        sleep(1)
        shot("ui-12-brief")
        press(.menu)
        sleep(1)
        XCTAssertEqual(focused, "tile-brief")
    }

    /// Music mode (run against a server with a session on): transport, shuffle,
    /// volume, and a room added from the rooms panel.
    func testMusicModeByRemote() {
        app.launchArguments += ["-hf.debug.screen", "music"]
        app.launch()
        let play = app.buttons["music-play"]
        XCTAssertTrue(play.waitForExistence(timeout: 30), "music mode is on")
        sleep(2)
        XCTAssertTrue(play.hasFocus, "focus starts on play/pause, was on \(focused)")
        let title = app.staticTexts["music-title"]
        let first = title.label
        shot("mode-1")
        press(.right)
        press(.select)
        sleep(2)
        XCTAssertNotEqual(title.label, first, "Next moved on")
        shot("mode-2-next")
        press(.right)
        press(.select)
        sleep(2)
        shot("mode-3-shuffle")
        press(.down)
        sleep(1)
        let volume = app.staticTexts["music-volume"]
        let was = volume.label
        let rooms = app.buttons["music-rooms"]
        // Walk the bottom row to the louder button, then to the rooms.
        var guardCount = 0
        while focused != "Louder" && guardCount < 6 { press(.right); guardCount += 1 }
        if focused != "Louder" { guardCount = 0; while focused != "Louder" && guardCount < 6 { press(.left); guardCount += 1 } }
        XCTAssertEqual(focused, "Louder")
        press(.select)
        sleep(2)
        XCTAssertNotEqual(volume.label, was, "Louder raised the volume")
        press(.down)
        walk(to: "music-rooms")
        XCTAssertTrue(rooms.hasFocus, "then the rooms in the row below, was on \(focused)")
        press(.select)
        sleep(2)
        shot("mode-4-rooms")
        XCTAssertTrue(focused.hasPrefix("room-"), "focus is on a room, got \(focused)")
        press(.down, 2)
        let room = app.buttons[focused]
        let out = room.label
        press(.select)
        sleep(2)
        XCTAssertNotEqual(room.label, out, "Select put the room in")
        shot("mode-5-room-added")
        press(.menu)
        sleep(1)
        XCTAssertTrue(rooms.hasFocus, "Menu closes the rooms and comes back, was on \(focused)")
        shot("mode-6-back")
    }

    /// Music mode's queue and the library's search, by the remote alone: the
    /// queue opens on the next song, Select asks what to do with a song and
    /// "Play next" moves it; the search box takes typing, the results take the
    /// focus, and Select on a song adds it to the queue.
    func testMusicQueueAndSearchByRemote() {
        app.launchArguments += ["-hf.debug.screen", "music"]
        app.launch()
        let play = app.buttons["music-play"]
        XCTAssertTrue(play.waitForExistence(timeout: 30), "music mode is on")
        sleep(2)
        press(.down, 2)
        walk(to: "music-queue")
        XCTAssertEqual(focused, "music-queue", "Down twice reaches the row with the queue")
        shot("queue-0-stage")
        press(.select)
        sleep(2)
        XCTAssertTrue(focused.hasPrefix("queue-"), "the queue opens with the focus on a song, got \(focused)")
        let start = focused
        shot("queue-1-open")
        press(.down)
        let chosen = focused
        XCTAssertNotEqual(chosen, start, "Down moves along the queue")
        let song = app.buttons[chosen].label
        let above = app.buttons[start]
        XCTAssertNotEqual(above.label, song)
        press(.select)
        sleep(2)
        shot("queue-2-options")
        XCTAssertTrue(app.buttons["Play next"].exists, "Select asks what to do with the song")
        // The options: Play now, Play next, …; the arrows move between them.
        var steps = 0
        while focused != "Play next" && steps < 5 { press(.down); steps += 1 }
        XCTAssertEqual(focused, "Play next")
        press(.select)
        sleep(2)
        XCTAssertEqual(above.label, song, "Play next moved it up to be next")
        XCTAssertFalse(focused.isEmpty, "something has the focus after the move")
        shot("queue-3-moved")
        press(.menu)
        sleep(1)
        XCTAssertEqual(focused, "music-queue", "Menu closes the queue and comes back")

        press(.right)
        XCTAssertEqual(focused, "music-search")
        press(.select)
        sleep(2)
        let box = app.textFields["search-box"]
        XCTAssertTrue(box.exists, "the search opens")
        XCTAssertTrue(box.hasFocus, "with the focus on its box, was on \(focused)")
        shot("search-1-open")
        press(.select)
        sleep(2)
        shot("search-2-keyboard")
        app.typeText("blue")
        // The keyboard's Done, by the remote, searches.
        steps = 0
        while focused != "done" && steps < 6 { press(.down); steps += 1 }
        XCTAssertEqual(focused, "done")
        press(.select)
        sleep(4)
        shot("search-3-results")
        XCTAssertTrue(focused.hasPrefix("result-"), "the results take the focus, got \(focused)")
        // Down the rows to a song.
        steps = 0
        while !focused.hasPrefix("result-tracks-") && steps < 6 { press(.down); steps += 1 }
        XCTAssertTrue(focused.hasPrefix("result-tracks-"), "Down reaches the songs, got \(focused)")
        press(.right)
        XCTAssertTrue(focused.hasPrefix("result-tracks-"), "Right moves along the row")
        let picked = app.buttons[focused].label
        press(.select)
        sleep(2)
        shot("search-4-options")
        steps = 0
        while focused != "Add to the queue" && steps < 5 { press(.down); steps += 1 }
        XCTAssertEqual(focused, "Add to the queue")
        press(.select)
        sleep(2)
        shot("search-5-added")
        XCTAssertTrue(app.otherElements["banner"].exists || app.staticTexts["Added to the queue"].exists,
                      "it says the song was added")
        press(.menu)
        sleep(1)
        XCTAssertEqual(focused, "music-search", "Menu closes the search and comes back")
        press(.left)
        press(.select)
        sleep(2)
        let last = app.buttons.matching(NSPredicate(format: "identifier BEGINSWITH 'queue-' AND identifier != 'queue-clear'"))
        XCTAssertEqual(last.element(boundBy: last.count - 1).label.components(separatedBy: ",")[0],
                       picked.components(separatedBy: ",")[0], "and it is at the end of the queue")
        shot("search-6-queue")
    }

    /// The Top Shelf: with Homeframe on the Apple TV Home Screen's top row and
    /// the focus on it, the shelf shows what the app last wrote. Asserts
    /// nothing about the shelf itself: it keeps pictures to look at.
    func testTopShelfOnTheHomeScreen() {
        app.launch()
        XCTAssertTrue(app.buttons["tile-lights"].waitForExistence(timeout: 30))
        sleep(8)  // the shelf's data is written a few seconds after the house changes
        press(.home)
        sleep(3)
        shot("shelf-0-home-screen")
        // The Home Screen does not say which icon has the focus, so this only
        // walks the top row and keeps a picture at each icon: look at them.
        // The focus starts on the newest icon (the test's own runner), at the row's end.
        for step in 1...3 {
            sleep(5)
            shot("shelf-\(step)")
            press(.left)
        }
        sleep(5)
        shot("shelf-1-focused")
    }

    /// The lists page (#241) and a task's details (#239): Lists from the home
    /// screen, Right from a task to its Details, a priority chosen and saved
    /// with the remote alone, the line under the task saying it, and Menu
    /// closing the details, then the page.
    func testListsAndATasksDetailsByRemote() {
        let lights = home()
        _ = lights
        press(.down)
        walk(to: "tile-lists")
        XCTAssertEqual(focused, "tile-lists")
        press(.select)
        sleep(3)
        // The focus starts on the lists: Down to a to-do list (a Homeframe list keeps every detail), Select.
        var down = 0
        while !focused.hasSuffix("_todo") && down < 6 { press(.down); down += 1 }
        XCTAssertTrue(focused.hasPrefix("list-"), "a list has the focus, got \(focused)")
        press(.select)
        sleep(1)
        shot("lists-1-page")
        // Right reaches the first task, Right again its Details.
        press(.right)
        let task = focused
        XCTAssertTrue(task.hasPrefix("item-"), "Right reaches a task, got \(task)")
        press(.right)
        let details = focused
        guard details.hasPrefix("details-") else {
            shot("lists-x-no-details")
            return XCTFail("this list keeps no details: got \(details)")
        }
        // A priority it hasn't got yet, so there is something to save.
        let had = app.buttons[task].label
        let (pick, words) = had.contains("High priority") ? ("chip-Low", "Low priority") : ("chip-High", "High priority")
        press(.select)
        sleep(2)
        XCTAssertTrue(app.buttons["chip-save"].exists, "Select opens the task's details")
        shot("lists-2-details")
        // Down to the priority row (below the due date, and its time when it has a day), High.
        var steps = 0
        var seen: [String] = [focused]
        while !focused.hasPrefix("chip-None") && !focused.hasPrefix("chip-High") && steps < 4 { press(.down); steps += 1; seen.append(focused) }
        XCTAssertTrue(focused.hasPrefix("chip-None") || focused.hasPrefix("chip-High"), "Down reaches the priorities: \(seen)")
        // Right along the row (Left would leave the details for the lists).
        for _ in 0..<3 where focused != pick { press(.right) }
        XCTAssertEqual(focused, pick)
        press(.select)
        shot("lists-3-high")
        for _ in 0..<6 where focused != "chip-save" && !focused.hasPrefix("chip-Cancel") { press(.down) }
        for _ in 0..<3 where focused != "chip-save" { press(.left) }
        XCTAssertEqual(focused, "chip-save")
        press(.select)
        sleep(3)
        XCTAssertFalse(app.buttons["chip-save"].exists, "Saved: the details close")
        let row = app.buttons[task]
        XCTAssertTrue(row.label.contains(words), "the line under the task says so: \(row.label)")
        XCTAssertEqual(focused, details, "the focus is back on the task's Details")
        shot("lists-4-saved")
        press(.select)
        sleep(1)
        press(.menu)
        sleep(1)
        XCTAssertFalse(app.buttons["chip-save"].exists, "Menu closes the details")
        XCTAssertTrue(app.buttons[task].exists, "and the list is back")
        press(.menu)
        XCTAssertTrue(app.buttons["tile-lists"].waitForExistence(timeout: 5), "Menu again leaves the page")
    }
}
