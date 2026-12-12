import XCTest
@testable import HomeframeTV

final class MusicLogicTests: XCTestCase {
    static let session = """
    {"active": true, "volume": 30, "shuffle": false, "repeat": "all", "now": 1000,
     "rooms": [{"id": "den", "name": "Den", "in": true, "available": true, "tv": "den-tv", "volume": 28, "muted": false},
               {"id": "kitchen", "name": "Kitchen", "in": false, "available": true},
               {"id": "attic", "name": "Attic", "in": false, "available": false}],
     "now_playing": {"state": "playing", "uri": "library://track/1", "title": "Blue in Green", "artist": "Miles Davis",
                     "album": "Kind of Blue", "image": "/api/media/cover?url=x", "duration": 300,
                     "position": 100, "position_at": 990},
     "queue": {"index": 0, "items": [{"id": "1", "title": "Blue in Green", "artist": "Miles Davis"},
                                      {"id": "2", "title": "All Blues", "artist": "Miles Davis"},
                                      {"id": "3", "title": "Flamenco Sketches", "artist": "Miles Davis"}]}}
    """

    private var session: MusicSession { MusicSession(json(Self.session))! }

    func testASessionIsRead() {
        XCTAssertTrue(session.active)
        XCTAssertEqual(MusicLogic.roomNames(session), ["Den"])
        XCTAssertEqual(session.nowPlaying?.title, "Blue in Green")
        XCTAssertEqual(session.nowPlaying?.playing, true)
        XCTAssertEqual(session.repeat, "all")
        XCTAssertEqual(MusicLogic.upNext(session).map(\.title), ["All Blues", "Flamenco Sketches"])
        XCTAssertEqual(MusicLogic.myRoom(session, tvId: "den-tv")?.id, "den")
        XCTAssertNil(MusicLogic.myRoom(session, tvId: ""))
        XCTAssertNil(MusicSession(json("[]")))
    }

    func testTheSocketsMusicMessages() {
        let pushed = MusicLogic.directive(json(#"{"type": "music_mode", "state": \#(Self.session)}"#))
        XCTAssertEqual(pushed, .state(session))
        XCTAssertEqual(MusicLogic.directive(json(#"{"type": "music_mode_open"}"#)), .open)
        XCTAssertEqual(MusicLogic.directive(json(#"{"type": "command", "action": "music_mode_close", "data": {}}"#)), .close)
        XCTAssertNil(MusicLogic.directive(json(#"{"type": "config"}"#)))
        XCTAssertNil(MusicLogic.directive(json(#"{"type": "command", "action": "go_home"}"#)))
    }

    func testARepliesSessionAndARefusalsWords() {
        XCTAssertEqual(MusicLogic.replySession(json(Self.session))?.volume, 30)
        XCTAssertNil(MusicLogic.replySession(json(#"{"ok": true}"#)), "no session in it: wait for the push")
        XCTAssertEqual(MusicLogic.errorText(Data(#"{"detail": {"error": "Music Assistant is not answering", "code": "ma_down"}}"#.utf8)),
                       "Music Assistant is not answering")
        XCTAssertEqual(MusicLogic.errorText(Data(#"{"detail": "Not allowed"}"#.utf8)), "Not allowed")
        XCTAssertNil(MusicLogic.errorText(Data("<html>".utf8)))
    }

    func testWhatTheTVSends() {
        XCTAssertEqual(J(MusicLogic.transportBody("next"))["action"].str, "next")
        XCTAssertEqual(J(MusicLogic.startBody(room: "den"))["rooms"].strings, ["den"])
        XCTAssertEqual(J(MusicLogic.startBody(room: nil))["rooms"].str, "all")
        let rooms = session.rooms
        XCTAssertEqual(J(MusicLogic.roomsBody(rooms[0]))["remove"].strings, ["den"])
        XCTAssertEqual(J(MusicLogic.roomsBody(rooms[1]))["add"].strings, ["kitchen"])
        XCTAssertEqual(J(MusicLogic.volumeBody(40, room: "den"))["room"].str, "den")
        XCTAssertFalse(J(MusicLogic.volumeBody(40))["room"].exists)
        XCTAssertEqual(["off", "all", "one"].map(MusicLogic.nextRepeat), ["all", "one", "off"])
        XCTAssertEqual(MusicLogic.stepVolume(99, up: true), 100)
        XCTAssertEqual(MusicLogic.stepVolume(1, up: false), 0)
        XCTAssertEqual(MusicLogic.stepVolume(30, up: true), 30 + MusicLogic.volumeStep)
    }

    func testTheTrackMovesOnBetweenReports() {
        let np = session.nowPlaying!
        // Ten seconds on the server's clock since the report, this box's clock 5 s behind.
        let now = Date(timeIntervalSince1970: 995)
        XCTAssertEqual(MusicLogic.livePosition(np, now: now, offset: 5), 110, accuracy: 0.001)
        var paused = np
        paused.state = "paused"
        XCTAssertEqual(MusicLogic.livePosition(paused, now: now, offset: 5), 100, accuracy: 0.001)
        XCTAssertLessThanOrEqual(MusicLogic.livePosition(np, now: Date(timeIntervalSince1970: 99_999), offset: 0), 300)
        XCTAssertEqual(MusicLogic.clock(65), "1:05")
        XCTAssertEqual(MusicLogic.clock(3725), "1:02:05")
        XCTAssertEqual(MusicLogic.clock(-4), "0:00")
    }

    func testNowPlayingIsTheSessionElseTheSpeaker() {
        var config = TVConfig()
        config.musicPlayers = ["media_player.tv_bar", "media_player.den"]
        let now = Date(timeIntervalSince1970: 10_000)
        let fromSession = NowPlayingCard.from(session: session, config: config, states: [:], now: now)
        XCTAssertEqual(fromSession?.source, .session)
        XCTAssertEqual(fromSession?.rooms, ["Den"])
        let held = states(
            entity("media_player.tv_bar", "playing", ["media_title": "TV Audio"]),
            entity("media_player.den", "playing",
                   ["media_title": "So What", "media_artist": "Miles Davis", "friendly_name": "Den Speaker"]))
        let speaker = NowPlayingCard.from(session: nil, config: config, states: held, now: now)
        XCTAssertEqual(speaker?.source, .speaker("media_player.den"))
        XCTAssertEqual(speaker?.title, "So What")
        XCTAssertEqual(speaker?.rooms, ["Den"], "the TV's own sound through a soundbar is not music")
        // A house with no Music Assistant: the room's own speaker still counts.
        var plain = TVConfig()
        plain.musicPlayer = "media_player.den"
        XCTAssertEqual(NowPlayingCard.from(session: nil, config: plain, states: held, now: now)?.title, "So What")
        XCTAssertEqual(plain.speakers, ["media_player.den"])
        // Paused since last night: not "now playing".
        let stale = states(entity("media_player.den", "paused", ["media_title": "So What"], changed: 10_000 - 7200))
        XCTAssertNil(NowPlayingCard.from(session: nil, config: config, states: stale, now: now))
        XCTAssertNil(NowPlayingCard.from(session: nil, config: config, states: [:], now: now))
    }
}

final class BriefLogicTests: XCTestCase {
    func testGreetingAndNames() {
        XCTAssertEqual(BriefLogic.greeting(hour: 7), "Good morning")
        XCTAssertEqual(BriefLogic.greeting(hour: 13), "Good afternoon")
        XCTAssertEqual(BriefLogic.greeting(hour: 21), "Good evening")
        XCTAssertEqual(BriefLogic.greeting(hour: 2), "Good evening")
        XCTAssertEqual(BriefLogic.joinNames([]), "")
        XCTAssertEqual(BriefLogic.joinNames(["Alex"]), "Alex")
        XCTAssertEqual(BriefLogic.joinNames(["Alex", "Sam", "Kim"]), "Alex, Sam and Kim")
        let one = Brief(json(#"{"person": {"name": "Alex Doe"}}"#))
        XCTAssertEqual(BriefLogic.names(one), ["Alex"])
        let two = Brief(json(#"{"people": [{"person": {"name": "Alex Doe"}}, {"person": {"name": "Sam"}}]}"#))
        XCTAssertEqual(BriefLogic.names(two), ["Alex", "Sam"])
        XCTAssertEqual(BriefLogic.names(nil), [])
    }

    func testSleepAndWhenToLeave() {
        var brief = Brief()
        brief.sleepMinutes = 440
        XCTAssertEqual(BriefLogic.sleep(brief), "Slept 7h 20m")
        brief.sleepMinutes = 480
        XCTAssertEqual(BriefLogic.sleep(brief), "Slept 8h")
        brief.sleepMinutes = 0
        XCTAssertNil(BriefLogic.sleep(brief))

        let now = Date(timeIntervalSince1970: 1_800_000_000)
        func leave(_ minutes: Double) -> Brief {
            var brief = Brief()
            brief.leaveBy = [Brief.Leave(atMs: (now.timeIntervalSince1970 + minutes * 60) * 1000,
                                         event: "Dentist", minutes: 20, name: "")]
            return brief
        }
        XCTAssertTrue(BriefLogic.leaves(leave(20), now: now)[0].text.hasPrefix("Leaving in 20 min · "))
        XCTAssertTrue(BriefLogic.leaves(leave(20), now: now)[0].text.hasSuffix(" · Dentist"))
        XCTAssertTrue(BriefLogic.leaves(leave(120), now: now)[0].text.hasPrefix("Leave by "))
        XCTAssertTrue(BriefLogic.leaves(leave(-5), now: now)[0].text.hasPrefix("Was leaving at "))
        XCTAssertTrue(BriefLogic.leaves(leave(-30), now: now).isEmpty, "long past: no longer said")
        XCTAssertTrue(BriefLogic.leaves(leave(20), now: now, name: "Sam")[0].text.hasPrefix("Sam leaves in 20 min"))
    }

    func testTodayIsTheTVsEventsAndTheBriefsOnceEach() {
        let now = Fixed.date(2026, 12, 1, 7)
        let dinner = Fixed.date(2026, 12, 1, 19)
        let own = [CalEvent(title: "Dinner", start: dinner, allDay: false, calendar: "family"),
                   CalEvent(title: "Tomorrow's thing", start: Fixed.date(2026, 12, 2, 9), allDay: false, calendar: "")]
        var brief = Brief()
        brief.events = [
            Brief.Event(title: "Dinner", startMs: dinner.timeIntervalSince1970 * 1000, allDay: false, calendar: "calendar.family"),
            Brief.Event(title: "Dentist", startMs: Fixed.date(2026, 12, 1, 9).timeIntervalSince1970 * 1000,
                        allDay: false, calendar: "calendar.alex"),
            Brief.Event(title: "Secret plan", startMs: Fixed.date(2026, 12, 1, 10).timeIntervalSince1970 * 1000,
                        allDay: false, calendar: "calendar.alex"),
        ]
        let today = BriefLogic.today(own: own, brief: brief, hide: ["secret"], now: now, calendar: Fixed.calendar)
        XCTAssertEqual(today.map(\.title), ["Dentist", "Dinner"])
    }

    func testClosingNotes() {
        XCTAssertEqual(BriefLogic.notes(configured: ["Feed {pets}", " ", "Be kind"], pets: "Milo"),
                       ["Feed Milo", "Be kind"])
        XCTAssertEqual(BriefLogic.notes(configured: ["Feed {pets}"], pets: ""), BriefLogic.builtInNotes)
        XCTAssertFalse(BriefLogic.builtInNotes.isEmpty)
    }

    func testTimesAreWrittenForTheTVsLanguage() {
        let at = Fixed.date(2026, 12, 1, 19, 5)
        XCTAssertEqual(TVFormat.time(at, locale: Fixed.locale, timeZone: Fixed.zone)
            .replacingOccurrences(of: "\u{202F}", with: " "), "7:05 PM")
        XCTAssertEqual(TVFormat.clock(at, locale: Fixed.locale, timeZone: Fixed.zone), "7:05")
        XCTAssertEqual(TVFormat.weekday(at, locale: Fixed.locale, timeZone: Fixed.zone), "Tuesday")
        XCTAssertTrue(TVFormat.dayDate(at, locale: Fixed.locale, timeZone: Fixed.zone).contains("December 1"))
    }
}

final class TopShelfTests: XCTestCase {
    func testLinksOpenAScreen() {
        let link = TVLink.url("camera", item: "front door")!
        XCTAssertEqual(link.scheme, "homeframe-tv")
        let parsed = TVLink.parse(link)
        XCTAssertEqual(parsed?.screen, "camera")
        XCTAssertEqual(parsed?.item, "front door")
        XCTAssertEqual(TVLink.parse(TVLink.url("music")!)?.screen, "music")
        XCTAssertNil(TVLink.parse(TVLink.url("music")!)?.item)
        XCTAssertNil(TVLink.parse(URL(string: "https://example.com/music")!))
        XCTAssertEqual(TVScreen.named("camera", item: "front"), .camera("front"))
        XCTAssertEqual(TVScreen.named("cameras", item: nil), .cameras)
        XCTAssertNil(TVScreen.named("nowhere", item: nil))
    }

    func testTheShelfShowsOnlyWhatIsStillTrue() {
        let now = Fixed.date(2026, 12, 1, 12)
        var snapshot = TopShelfSnapshot(writtenAt: now.addingTimeInterval(-60))
        snapshot.events = [
            .init(title: "Over", start: Fixed.date(2026, 12, 1, 9), allDay: false, image: "a.png"),
            .init(title: "Today, all day", start: Fixed.date(2026, 12, 1), allDay: true, image: "b.png"),
            .init(title: "Yesterday, all day", start: Fixed.date(2026, 11, 30), allDay: true, image: "c.png"),
            .init(title: "Dinner", start: Fixed.date(2026, 12, 1, 19), allDay: false, image: "d.png"),
        ]
        snapshot.playing = .init(title: "So What", artist: "Miles Davis", rooms: "Den", image: "p.png")
        snapshot.cameras = [
            .init(id: "front", name: "Front door", image: "f.jpg", takenAt: now.addingTimeInterval(-3600)),
            .init(id: "old", name: "Garage", image: "g.jpg", takenAt: now.addingTimeInterval(-3 * 86_400)),
        ]
        XCTAssertEqual(TopShelfLogic.events(snapshot, now: now, calendar: Fixed.calendar).map(\.title),
                       ["Today, all day", "Dinner"])
        XCTAssertEqual(TopShelfLogic.playing(snapshot, now: now)?.title, "So What")
        XCTAssertEqual(TopShelfLogic.cameras(snapshot, now: now).map(\.id), ["front"])
        XCTAssertFalse(TopShelfLogic.isEmpty(snapshot, now: now, calendar: Fixed.calendar))
        // The app has been closed for two days: no music claimed, no stale cameras, no past events.
        let later = now.addingTimeInterval(2 * 86_400)
        XCTAssertNil(TopShelfLogic.playing(snapshot, now: later))
        XCTAssertTrue(TopShelfLogic.isEmpty(snapshot, now: later, calendar: Fixed.calendar))
    }

    func testTheShelfsFilesAreKeptAndPruned() throws {
        let folder = FileManager.default.temporaryDirectory.appendingPathComponent("shelf-\(UUID().uuidString)")
        try FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        addTeardownBlock { try? FileManager.default.removeItem(at: folder) }
        let files = TopShelfFiles(directory: folder)
        XCTAssertEqual(files.snapshot, TopShelfSnapshot())
        var snapshot = TopShelfSnapshot(writtenAt: Date(timeIntervalSince1970: 1000))
        snapshot.cameras = [.init(id: "front", name: "Front", image: "front.jpg",
                                  takenAt: Date(timeIntervalSince1970: 900))]
        XCTAssertTrue(files.saveImage(Data([1, 2, 3]), name: "front.jpg"))
        XCTAssertTrue(files.saveImage(Data([4]), name: "gone.jpg"))
        files.save(snapshot)
        XCTAssertEqual(files.snapshot, snapshot)
        files.prune(keeping: snapshot)
        XCTAssertTrue(FileManager.default.fileExists(atPath: files.imageURL("front.jpg")!.path))
        XCTAssertFalse(FileManager.default.fileExists(atPath: files.imageURL("gone.jpg")!.path))
        files.clear()
        XCTAssertEqual(files.snapshot, TopShelfSnapshot())
    }
}
