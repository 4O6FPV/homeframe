import XCTest
@testable import Homeframe

/// What the widgets show and ask (Shared/): the server's fields, the kept
/// snapshot, when to ask again, and the calls the widget extension makes.
final class WidgetDataTests: XCTestCase {
    private let utc = TimeZone(identifier: "UTC")!
    private let us = Locale(identifier: "en_US")

    func testANextEventReadsTheServersFieldsAndSaysItsTimeAndPlace() {
        let event = NextEvent.from(["title": "Dentist", "start_ms": 1_800_000_000_000.0,
                                    "all_day": false, "location": "Clinic", "start": "ignored"])
        XCTAssertEqual(event?.title, "Dentist")
        XCTAssertEqual(event?.line(locale: us, timeZone: utc).replacingOccurrences(of: "\u{202F}", with: " "),
                       "8:00 AM · Clinic")
        XCTAssertEqual(NextEvent.from(["title": "Trip", "all_day": true])?.line(locale: us, timeZone: utc),
                       "All day")
        XCTAssertNil(NextEvent.from(["title": "  "]))
        XCTAssertNil(NextEvent.from(nil))
    }

    func testChoresShowWhatIsLeftFirst() {
        let chores = ChoreItem.parseAll([
            ["id": "a", "name": "Feed the cat", "points": 1, "done": true, "state": "done"],
            ["id": "b", "name": "Recycling", "points": 2, "done": false],
            ["name": "no id"], "junk",
        ])
        XCTAssertEqual(chores?.map(\.id), ["a", "b"])
        XCTAssertEqual(ChoreItem.shown(chores ?? []).map(\.id), ["b", "a"])
        XCTAssertEqual(ChoreItem.left(chores ?? []), 1)
        XCTAssertNil(ChoreItem.parseAll(nil), "not asked for is not the same as none")
    }

    func testTheHouseholdSaysWhoIsHomeAndWhatIsOpen() {
        let house = Household.from(["home": ["Ada", "Sam"], "away": ["Jo"],
                                    "open": ["Back door"], "open_count": 3])
        XCTAssertEqual(house?.homeLine, "Home: Ada, Sam")
        XCTAssertEqual(house?.openLine, "Open: Back door and 2 more")
        let closed = Household.from(["home": [], "away": ["Jo"], "open": [], "open_count": 0])
        XCTAssertEqual(closed?.homeLine, "Nobody’s home")
        XCTAssertEqual(closed?.openLine, "Doors and windows closed")
        // A Kid's app is not told what is open: the server leaves it out.
        XCTAssertNil(Household.from(["home": ["Ada"], "away": []])?.openLine)
    }

    func testAnAnswerWithoutChoresKeepsTheChoresTheWidgetHad() {
        let now = Date(timeIntervalSince1970: 1_000)
        let first = WidgetSnapshot().merged(
            ["next_event": ["title": "Dentist", "start_ms": 5_000],
             "chores": [["id": "a", "name": "Feed the cat", "done": false]]], at: now)
        XCTAssertEqual(first.chores?.count, 1)
        // The app's own check asks for no widgets: the event follows, the chores stay.
        let second = first.merged(["next_event": NSNull()], at: now.addingTimeInterval(60))
        XCTAssertNil(second.nextEvent)
        XCTAssertEqual(second.chores?.count, 1)
        XCTAssertEqual(second.updatedAt, now.addingTimeInterval(60))
    }

    func testTheWidgetsTryTheAddressThatAnsweredLastAndOnlyTheServersOwn() {
        var link = AppLink(personal: true, lan: "http://192.0.2.10:8080",
                           publicURL: "https://home.example.com", lastGood: "https://home.example.com")
        XCTAssertEqual(link.bases, ["https://home.example.com", "http://192.0.2.10:8080"])
        link.lastGood = "https://old.example.com"
        XCTAssertEqual(link.bases, ["http://192.0.2.10:8080", "https://home.example.com"])
    }

    func testAWidgetAsksAgainInTwentyMinutesOrJustAfterTheNextEventStarts() {
        let now = Date(timeIntervalSince1970: 10_000)
        XCTAssertEqual(WidgetSchedule.nextRefresh(now: now, event: nil), now.addingTimeInterval(1200))
        let soon = NextEvent(title: "Call", startMs: 10_300_000, allDay: false, location: "")
        XCTAssertEqual(WidgetSchedule.nextRefresh(now: now, event: soon),
                       Date(timeIntervalSince1970: 10_360))
        let later = NextEvent(title: "Call", startMs: 99_000_000, allDay: false, location: "")
        XCTAssertEqual(WidgetSchedule.nextRefresh(now: now, event: later), now.addingTimeInterval(1200))
        let allDay = NextEvent(title: "Trip", startMs: 10_300_000, allDay: true, location: "")
        XCTAssertEqual(WidgetSchedule.nextRefresh(now: now, event: allDay), now.addingTimeInterval(1200))
    }
}

final class WidgetLoaderTests: XCTestCase {
    private let lan = "http://192.0.2.10:8080"
    private let away = "https://home.example.com"
    private let utc = TimeZone(identifier: "UTC")!
    private let us = Locale(identifier: "en_US")

    private func loader(_ server: PersonalServer, _ files: SharedFiles, token: String? = "key-1") -> WidgetLoader {
        WidgetLoader(files: files, token: { token }, send: server.send,
                     now: { Date(timeIntervalSince1970: 2_000) })
    }

    func testADeviceThatIsNotSomeonesOwnAppSaysSetUpAndAsksNothing() async {
        let server = PersonalServer()
        let content = await loader(server, scratchFiles()).load(widgets: ["chores"])
        XCTAssertEqual(content, .setup)
        XCTAssertTrue(server.calls.isEmpty)
    }

    func testAWidgetAsksTheServerForItsOwnDataAndKeepsIt() async {
        let server = PersonalServer()
        server.personal["next_event"] = ["title": "Dentist", "start_ms": 5_000, "all_day": false]
        server.personal["chores"] = [["id": "a", "name": "Feed the cat", "points": 1, "done": false]]
        let files = scratchFiles()
        files.save(AppLink(personal: true, lan: lan))
        let content = await loader(server, files).load(widgets: ["chores"])
        guard case .ready(let snapshot) = content else { return XCTFail("no content") }
        XCTAssertEqual(snapshot.nextEvent?.title, "Dentist")
        XCTAssertEqual(snapshot.chores?.map(\.name), ["Feed the cat"])
        let call = server.calls(to: "/api/agent/personal")[0]
        XCTAssertEqual(call.query, "widgets=chores")
        XCTAssertEqual(call.headers["X-Panel-Token"], "key-1")
        XCTAssertEqual(files.snapshot, snapshot, "kept for when the server is away")
        XCTAssertEqual(files.link.lastGood, lan)
    }

    func testAwayFromHomeTheOtherAddressAnswersAndWithNoneTheKeptDataShows() async {
        let server = PersonalServer()
        server.deadHosts = ["192.0.2.10"]
        server.personal["next_event"] = ["title": "Dentist", "start_ms": 5_000]
        let files = scratchFiles()
        files.save(AppLink(personal: true, lan: lan, publicURL: away))
        guard case .ready(let fresh) = await loader(server, files).load(widgets: []) else {
            return XCTFail("no content")
        }
        XCTAssertEqual(fresh.nextEvent?.title, "Dentist")
        XCTAssertEqual(files.link.lastGood, away)

        server.deadHosts = ["192.0.2.10", "home.example.com"]
        await assertSame(await loader(server, files).load(widgets: []), .ready(fresh))
        // A key the server refuses shows the kept data too; the app says what is wrong.
        server.deadHosts = []
        await assertSame(await loader(server, files, token: "old").load(widgets: []), .ready(fresh))
        await assertSame(await loader(server, files, token: nil).load(widgets: []), .ready(fresh))
    }

    func testAnAppTheAdminMadeARoomsScreenHasNoWidgets() async {
        let server = PersonalServer()
        server.personal = ["use": "room", "person": NSNull(), "public_url": NSNull()]
        let files = scratchFiles()
        files.save(AppLink(personal: true, lan: lan))
        await assertSame(await loader(server, files).load(widgets: []), .setup)
    }

    func testATickOnTheWidgetIsSentOnceByItsIdAndTheServersListIsKept() async {
        let server = PersonalServer()
        server.doAnswer = (200, ["ok": true, "chores": [
            ["id": "a", "name": "Feed the cat", "done": true],
            ["id": "b", "name": "Recycling", "done": false]]])
        let files = scratchFiles()
        files.save(AppLink(personal: true, lan: lan))
        let chores = await loader(server, files).tick(choreId: "a", done: true, clientId: "tick-1")
        XCTAssertEqual(chores?.map(\.done), [true, false])
        let body = server.calls(to: "/api/agent/personal/do")[0].body
        XCTAssertEqual(body["kind"] as? String, "chore")
        XCTAssertEqual(body["chore_id"] as? String, "a")
        XCTAssertEqual(body["done"] as? Bool, true)
        XCTAssertEqual(body["client_id"] as? String, "tick-1")
        XCTAssertEqual(files.snapshot.chores?.map(\.done), [true, false])

        // Refused (a Kid may not untick): the tick is dropped, nothing changes on the widget.
        server.doAnswer = (403, ["detail": "Ask a grown-up."])
        let refused = await loader(server, files).tick(choreId: "a", done: false)
        XCTAssertEqual(refused?.map(\.done), [true, false])
        XCTAssertEqual(files.snapshot.chores?.map(\.done), [true, false])
        XCTAssertTrue(loader(server, files).outbox.items.isEmpty)
    }

    func testTheChoresWidgetKeepsItsChoresUpForGrabsAndPets() {
        let now = Date(timeIntervalSince1970: 1_800_000_000)
        let snapshot = WidgetSnapshot().merged([
            "chores": [["id": "bed", "name": "Make the bed", "done": false]],
            "grabs": [["id": "bins", "name": "Bins out", "points": 4, "from_name": "Alex"], ["name": "no id"]],
            "pets": [["id": "rex", "name": "Rex", "fed": [["at": "2026-12-14T15:12:00+00:00", "by_name": "Sam"]],
                      "meals": ["07:00", "18:00"]]],
        ], at: now)
        XCTAssertEqual(snapshot.grabs, [GrabItem(id: "bins", name: "Bins out", points: 4, fromName: "Alex")])
        XCTAssertEqual(snapshot.pets?.first?.fed, [Feeding(at: "2026-12-14T15:12:00+00:00", byName: "Sam")])
        XCTAssertEqual(snapshot.pets?.first?.meals, ["07:00", "18:00"])
        // An answer without them (another widget's) keeps them.
        let later = snapshot.merged(["next_event": NSNull()], at: now)
        XCTAssertEqual(later.grabs?.count, 1)
        XCTAssertEqual(later.pets?.count, 1)
    }

    func testAPetsMealIsReckonedAsTheBoardDoes() {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = utc
        func at(_ hour: Int, _ minute: Int = 0) -> Date {
            calendar.date(from: DateComponents(year: 2026, month: 12, day: 14, hour: hour, minute: minute))!
        }
        let breakfast = Feeding(at: "2026-12-14T07:12:00Z", byName: "Sam")
        let pet = PetItem(id: "rex", name: "Rex", fed: [breakfast], meals: ["07:00", "18:00"])
        XCTAssertEqual(PetMeal.of(PetItem(id: "rex", name: "Rex", fed: [], meals: pet.meals), now: at(5), calendar: calendar),
                       PetMeal(fed: false, last: nil, next: "07:00", waiting: true))
        XCTAssertTrue(PetMeal.of(pet, now: at(12), calendar: calendar).fed)
        XCTAssertEqual(PetMeal.of(pet, now: at(12), calendar: calendar).next, "18:00")
        XCTAssertFalse(PetMeal.of(pet, now: at(17, 30), calendar: calendar).fed, "an hour before dinner, breakfast is past")
        XCTAssertTrue(PetMeal.of(PetItem(id: "rex", name: "Rex", fed: [breakfast]), now: at(23), calendar: calendar).fed)
        let words = PetMeal.of(pet, now: at(12), calendar: calendar).words(locale: us, timeZone: utc)
        XCTAssertEqual(words.replacingOccurrences(of: "\u{202F}", with: " "), "Fed 7:12 AM · Sam")
    }

    func testAClaimAndAFeedingOnTheWidgetShowAtOnceAndAreSentByTheirKinds() async {
        let server = PersonalServer()
        let files = scratchFiles()
        files.save(AppLink(personal: true, lan: lan))
        var kept = WidgetSnapshot()
        kept.chores = [ChoreItem(id: "bed", name: "Make the bed", points: 0, done: false)]
        kept.grabs = [GrabItem(id: "bins", name: "Bins out", points: 4, fromName: nil)]
        kept.pets = [PetItem(id: "rex", name: "Rex", fed: [])]
        files.save(kept)

        // Away: both wait, and the widget shows them already.
        server.deadHosts = ["192.0.2.10"]
        let claimed = await loader(server, files).claim(choreId: "bins", clientId: "claim-1")
        XCTAssertEqual(claimed?.grabs, [])
        XCTAssertEqual(claimed?.chores?.map { "\($0.id):\($0.done)" }, ["bed:false", "bins:true"])
        let fed = await loader(server, files).feed(petId: "rex", clientId: "fed-1")
        XCTAssertEqual(fed?.pets?.first?.fed.count, 1)
        XCTAssertEqual(loader(server, files).outbox.items.map(\.kind), ["claim", "fed"])

        // Back: sent by their kinds and ids; the server's answer is the widget's state.
        let tried = server.calls(to: "/api/agent/personal/do").count
        server.deadHosts = []
        server.doAnswer = (200, ["ok": true, "grabs": [], "pets": [["id": "rex", "name": "Rex",
                                  "fed": [["at": "2026-12-14T15:12:00+00:00", "by_name": "Sam"]]]]])
        _ = await loader(server, files).load(widgets: ["chores"])
        let bodies = server.calls(to: "/api/agent/personal/do").dropFirst(tried).map(\.body)
        XCTAssertEqual(bodies.map { $0["kind"] as? String }, ["claim", "fed"])
        XCTAssertEqual(bodies.first?["chore_id"] as? String, "bins")
        XCTAssertEqual(bodies.last?["pet_id"] as? String, "rex")
        XCTAssertEqual(bodies.map { $0["client_id"] as? String }, ["claim-1", "fed-1"])
        XCTAssertTrue(loader(server, files).outbox.items.isEmpty)
    }

    func testTheControlRunsItsSceneAndSaysWhyNot() async {
        let server = PersonalServer()
        let files = scratchFiles()
        await assertSame(await loader(server, files).runTile(), .personalOnly)
        files.save(AppLink(personal: true, lan: lan))
        await assertSame(await loader(server, files).runTile(), .nothingChosen)
        XCTAssertTrue(server.calls.isEmpty)

        files.save(AppLink(personal: true, lan: lan, tileEntity: "scene.goodnight", tileName: "Goodnight"))
        await assertSame(await loader(server, files).runTile(), .done)
        XCTAssertEqual(server.calls(to: "/api/agent/tile")[0].body["entity_id"] as? String, "scene.goodnight")

        server.tileAnswer = (422, ["detail": "Not one that locks, opens the garage or sets the alarm."])
        let refused = await loader(server, files).runTile()
        XCTAssertEqual(refused, .refused("Not one that locks, opens the garage or sets the alarm."))
        XCTAssertEqual(refused.message, "Not one that locks, opens the garage or sets the alarm.")

        server.deadHosts = ["192.0.2.10"]
        await assertSame(await loader(server, files).runTile(), .away)
        XCTAssertNil(WidgetLoader.Ran.done.message)
    }

    // MARK: the messages widget (#241)

    func testTheMessagesWidgetReadsTheLatestMessagesAndKeepsThemWhenNotAsked() {
        let now = Date(timeIntervalSince1970: 1_000)
        let first = WidgetSnapshot().merged(
            ["recent_messages": [
                ["id": "aaaaaaaaaaaa", "text": "Dinner’s ready", "from": "Alex", "urgent": true,
                 "sent_at": 900.5, "live": true],
                ["id": "bbbbbbbbbbbb", "text": "Back at six", "sent_at": 800, "live": false],
                ["id": "", "text": "no id"],
                ["id": "cccccccccccc", "text": "  "],
                "not a message",
            ]], at: now)
        XCTAssertEqual(first.messages?.map(\.id), ["aaaaaaaaaaaa", "bbbbbbbbbbbb"])
        XCTAssertEqual(first.messages?.first?.sentAt, 900.5)
        XCTAssertEqual(first.messages?.first?.link, MessageLink.url("aaaaaaaaaaaa"))
        XCTAssertNil(first.messages?.last?.link, "a seen one opens the app")
        // The app's own check asks for no widgets: the messages stay.
        XCTAssertEqual(first.merged(["next_event": NSNull()], at: now).messages, first.messages)
        // Opened in the app: no longer new on the widget.
        let seen = first.seen("aaaaaaaaaaaa")
        XCTAssertEqual(seen.messages?.map(\.live), [false, false])
        XCTAssertNil(WidgetSnapshot().seen("aaaaaaaaaaaa").messages)
    }

    func testAWidgetMessageSaysTodaysTimeAWeekdayThisWeekElseADate() {
        let utc = TimeZone(identifier: "UTC")!
        let us = Locale(identifier: "en_US")
        let now = Date(timeIntervalSince1970: 1_765_900_800) // a Tuesday, 16:00 UTC
        func at(_ ago: Double, from: String = "", urgent: Bool = false) -> RecentMessage {
            RecentMessage(id: "aaaaaaaaaaaa", text: "Hi", from: from, urgent: urgent,
                          sentAt: now.timeIntervalSince1970 - ago, live: true)
        }
        XCTAssertTrue(at(3_600).time(now: now, locale: us, timeZone: utc).hasPrefix("3:00"))
        XCTAssertEqual(at(2 * 86_400).time(now: now, locale: us, timeZone: utc), "Sun")
        XCTAssertTrue(at(15 * 86_400).time(now: now, locale: us, timeZone: utc).hasPrefix("12/1/"))
        XCTAssertEqual(at(2 * 86_400, from: "Alex", urgent: true).meta(now: now, locale: us, timeZone: utc),
                       "From Alex · Sun · Urgent")
        XCTAssertEqual(RecentMessage(id: "a", text: "Hi", from: "", urgent: false, sentAt: 0, live: false)
            .time(now: now), "")
    }
}
