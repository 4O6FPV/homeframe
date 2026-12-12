import XCTest
@testable import Homeframe

/// The offline queue (Shared/Outbox.swift): a tick made with no connection
/// waits and is sent once when the server answers again.
final class OutboxTests: XCTestCase {
    private let lan = "http://192.0.2.10:8080"
    private var clock = Date(timeIntervalSince1970: 1_800_000_000)
    private var utc: Calendar = {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        return calendar
    }()

    private func loader(_ server: PersonalServer, _ files: SharedFiles) -> WidgetLoader {
        let at = clock
        return WidgetLoader(files: files, token: { "key-1" }, send: server.send, now: { at })
    }

    private func outbox(_ server: PersonalServer, _ files: SharedFiles) -> Outbox {
        let at = clock
        return Outbox(files: files, token: { "key-1" }, send: server.send, now: { at }, calendar: utc)
    }

    private func paired(_ chores: [[String: Any]]) -> (PersonalServer, SharedFiles) {
        let server = PersonalServer()
        server.personal["chores"] = chores
        let files = scratchFiles()
        files.save(AppLink(personal: true, lan: lan))
        var snapshot = WidgetSnapshot()
        snapshot.chores = ChoreItem.parseAll(chores)
        files.save(snapshot)
        return (server, files)
    }

    private let two: [[String: Any]] = [["id": "a", "name": "Feed the cat", "done": false],
                                        ["id": "b", "name": "Recycling", "done": false]]

    func testWhatTheServersAnswerMeansForTheQueue() {
        XCTAssertEqual(OutboxPolicy.outcome(status: nil), .retry)
        XCTAssertEqual(OutboxPolicy.outcome(status: 200), .sent)
        XCTAssertEqual(OutboxPolicy.outcome(status: 403), .drop)
        XCTAssertEqual(OutboxPolicy.outcome(status: 422), .drop)
        XCTAssertEqual(OutboxPolicy.outcome(status: 401), .retry)
        XCTAssertEqual(OutboxPolicy.outcome(status: 408), .retry)
        XCTAssertEqual(OutboxPolicy.outcome(status: 429), .retry)
        XCTAssertEqual(OutboxPolicy.outcome(status: 503), .retry)
    }

    func testATickWithNoConnectionShowsAtOnceWaitsAndIsSentOnceWhenTheServerIsBack() async {
        let (server, files) = paired(two)
        server.deadHosts = ["192.0.2.10"]
        let shown = await loader(server, files).tick(choreId: "a", done: true, clientId: "tick-0001")
        XCTAssertEqual(shown?.map(\.done), [true, false], "ticked on the widget at once")
        XCTAssertEqual(files.snapshot.chores?.map(\.done), [false, false], "the server's state is kept apart")
        XCTAssertEqual(outbox(server, files).items.map(\.id), ["tick-0001"])
        // Still away: the widget's next draw shows the tick, and it still waits.
        guard case .ready(let away) = await loader(server, files).load(widgets: ["chores"]) else {
            return XCTFail("no content")
        }
        XCTAssertEqual(away.chores?.map(\.done), [true, false])
        XCTAssertEqual(outbox(server, files).items.map(\.tries), [1])

        // Back: the widget's next draw sends it, once, by its id.
        server.deadHosts = []
        server.doAnswer = (200, ["ok": true, "chores": [["id": "a", "name": "Feed the cat", "done": true],
                                                         ["id": "b", "name": "Recycling", "done": false]]])
        let before = server.calls(to: "/api/agent/personal/do").count
        _ = await loader(server, files).load(widgets: ["chores"])
        let sent = server.calls(to: "/api/agent/personal/do").dropFirst(before)
        XCTAssertEqual(sent.count, 1)
        XCTAssertEqual(sent.first?.body["client_id"] as? String, "tick-0001")
        XCTAssertEqual(sent.first?.body["chore_id"] as? String, "a")
        XCTAssertEqual(sent.first?.body["done"] as? Bool, true)
        XCTAssertTrue(outbox(server, files).items.isEmpty)
        // And never again.
        _ = await loader(server, files).load(widgets: ["chores"])
        _ = await outbox(server, files).flush()
        XCTAssertEqual(server.calls(to: "/api/agent/personal/do").count, before + 1)
    }

    func testAnAnswerThatNeverArrivedIsSentAgainUnderTheSameId() async {
        let (server, files) = paired(two)
        // 503: the server may or may not have done it. The same id goes again.
        server.doAnswer = (503, ["detail": "busy"])
        _ = await loader(server, files).tick(choreId: "a", done: true, clientId: "tick-0002")
        server.doAnswer = (200, ["ok": true, "again": true])
        _ = await outbox(server, files).flush()
        let ids = server.calls(to: "/api/agent/personal/do").map { $0.body["client_id"] as? String }
        XCTAssertEqual(ids, ["tick-0002", "tick-0002"])
        XCTAssertTrue(outbox(server, files).items.isEmpty)
        XCTAssertEqual(files.snapshot.chores?.map(\.done), [true, false])
    }

    func testATickOlderThanItsChoresStateLoses() async {
        let (server, files) = paired(two)
        server.deadHosts = ["192.0.2.10"]
        _ = await loader(server, files).tick(choreId: "a", done: true, clientId: "tick-000a")
        _ = await loader(server, files).tick(choreId: "b", done: true, clientId: "tick-000b")
        // Meanwhile someone ticked "a" on the wall: the server has it done already.
        server.deadHosts = []
        server.personal["chores"] = [["id": "a", "name": "Feed the cat", "done": true],
                                     ["id": "b", "name": "Recycling", "done": false]]
        let report = await outbox(server, files).flush()
        XCTAssertEqual(report.lost.map(\.id), ["tick-000a"])
        XCTAssertTrue(report.dropped.isEmpty, "nothing to tell the person")
        let sent = server.calls(to: "/api/agent/personal/do").filter { $0.host == "192.0.2.10" }
            .suffix(1).map { $0.body["client_id"] as? String }
        XCTAssertEqual(sent, ["tick-000b"], "only the tick that still means something is sent")
        XCTAssertEqual(server.calls(to: "/api/agent/personal/do").filter {
            $0.body["client_id"] as? String == "tick-000a" }.count, 1, "its one try while away, and no more")
        XCTAssertTrue(outbox(server, files).items.isEmpty)
    }

    func testTheRulesOfATickThatLost() {
        let now = clock
        func tick(_ chore: String, _ done: Bool, _ id: String, ago: TimeInterval = 10) -> Pending {
            .tick(choreId: chore, name: chore, done: done, id: id, at: now.addingTimeInterval(-ago))
        }
        let chores = ChoreItem.parseAll(two) ?? []
        // Ticked, then unticked: the last one counts, and it asks for what already is.
        let twice = ChoreTicks.settle([tick("a", true, "1"), tick("a", false, "2")], chores: chores, now: now, calendar: utc)
        XCTAssertEqual(twice.lost.map(\.id), ["1", "2"])
        XCTAssertTrue(twice.send.isEmpty)
        // Yesterday's tick is not for today's chore.
        let old = ChoreTicks.settle([tick("a", true, "3", ago: 30 * 3600)], chores: chores, now: now, calendar: utc)
        XCTAssertEqual(old.lost.map(\.id), ["3"])
        // A chore that left their list.
        let gone = ChoreTicks.settle([tick("z", true, "4")], chores: chores, now: now, calendar: utc)
        XCTAssertEqual(gone.lost.map(\.id), ["4"])
        // The server did not say how the chores are: today's last tick is sent.
        let unknown = ChoreTicks.settle([tick("z", true, "5")], chores: nil, now: now, calendar: utc)
        XCTAssertEqual(unknown.send.map(\.id), ["5"])
        // What the widget shows meanwhile.
        XCTAssertEqual(ChoreTicks.applied(chores, queue: [tick("a", true, "1"), tick("a", false, "2"), tick("b", true, "6")])
            .map(\.done), [false, true])
    }

    func testTheQueueStopsAtTheFirstThatCannotGoAndKeepsItsOrder() async {
        let (server, files) = paired(two)
        let box = outbox(server, files)
        box.add(Pending(id: "add-00001", kind: "todo", label: "Milk", body: ["kind": "todo", "title": "Milk"], addedAt: clock))
        box.add(Pending(id: "add-00002", kind: "todo", label: "Eggs", body: ["kind": "todo", "title": "Eggs"], addedAt: clock))
        server.deadHosts = ["192.0.2.10"]
        let away = await box.flush()
        XCTAssertEqual(away.outcomes, ["add-00001": .retry])
        XCTAssertEqual(box.items.map(\.id), ["add-00001", "add-00002"])
        XCTAssertEqual(box.items.map(\.tries), [1, 0])
        // The widget extension sends ticks only: these wait for the app.
        server.deadHosts = []
        let ticksOnly = await box.flush(kinds: ["chore"])
        XCTAssertTrue(ticksOnly.outcomes.isEmpty)
        // Refused for good: dropped, with the server's words, and the next one goes.
        server.doAnswer = (403, ["detail": "Your profile does not add to lists."])
        let refused = await box.flush()
        XCTAssertEqual(refused.dropped.map(\.label), ["Milk", "Eggs"])
        XCTAssertEqual(refused.said["add-00001"], "Your profile does not add to lists.")
        XCTAssertTrue(box.items.isEmpty)
    }

    func testTheOldestGiveWayPastTheCap() {
        let box = outbox(PersonalServer(), scratchFiles())
        var over: [Pending] = []
        for i in 0..<(OutboxPolicy.maxItems + 2) {
            over += box.add(Pending(id: "add-\(10_000 + i)", kind: "todo", label: "\(i)", body: ["title": "\(i)"], addedAt: clock))
        }
        XCTAssertEqual(over.map(\.label), ["0", "1"])
        XCTAssertEqual(box.items.count, OutboxPolicy.maxItems)
        XCTAssertEqual(box.items.first?.label, "2")
    }
}
