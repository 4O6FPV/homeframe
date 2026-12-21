import SwiftUI
import XCTest
@testable import HomeframeTV

/// The lists page (#241) and a task's details on it (#239): ListsLogic, and the
/// house asking the server over the socket.
final class TVListsLogicTests: XCTestCase {
    private let calendar = Fixed.calendar
    private let all = TaskFields(due: true, dueTime: true, priorities: ["high", "medium", "low"], parent: true)

    func testOnlyWhatTheListKeepsIsOffered() {
        let lists = ListsLogic.parse(json("""
            {"ok":true,"lists":[
            {"id":"todo.ha","name":"HA","may_check":true,"read":true,"fields":{"due":true,"due_time":false,"priorities":[],"parent":false},"items":[]},
            {"id":"todo.mine","name":"Mine","may_check":true,"fields":{"due":true,"due_time":true,"priorities":["low","high"],"parent":true},"items":[]},
            {"id":"todo.read","name":"Read","may_check":false,"read":false,"items":[]}]}
            """))!
        XCTAssertEqual(lists[0].fields, TaskFields(due: true))
        XCTAssertEqual(lists[1].fields.priorities, ["high", "low"], "in the screens' order")
        XCTAssertTrue(lists[1].fields.parent && lists[1].fields.dueTime)
        XCTAssertFalse(lists[2].fields.any)
        XCTAssertFalse(lists[2].read)
        XCTAssertNil(ListsLogic.parse(json(#"{"ok":false}"#)))
        XCTAssertFalse(TaskFields(json(#"{"due":false,"due_time":true}"#)).dueTime)
    }

    func testAnItemReadsItsDetailsAndWhetherItWaits() {
        let list = ListsLogic.parse(json("""
            {"ok":true,"lists":[{"id":"todo.mine","name":"Mine","may_check":true,"items":[
            {"uid":"a","summary":"Plumber","done":false,"due":"2026-12-24","priority":"high","waiting":true},
            {"uid":"b","summary":"Receipt","done":true,"parent":"a"}]}]}
            """))![0]
        XCTAssertEqual(list.items[0], ListItem(uid: "a", summary: "Plumber", done: false, due: "2026-12-24",
                                               priority: "high", waiting: true))
        XCTAssertEqual(list.items[1].parent, "a")
        XCTAssertEqual(list.open.map(\.uid), ["a"])
        XCTAssertEqual(TVListWords.meta(list.items[0], now: Fixed.date(2026, 12, 20, 12), calendar: calendar)
                        .components(separatedBy: " · ").last, "Waiting to sync")
    }

    func testThePageOpensTheListAskedFor() {
        let lists = [HouseList(id: "todo.chores", name: "Chores", mayCheck: true, read: true, items: []),
                     HouseList(id: "todo.shopping_list", name: "Shopping List", mayCheck: true, read: true, items: [])]
        XCTAssertEqual(ListsLogic.pick(lists, wanted: "shopping"), 1)
        XCTAssertEqual(ListsLogic.pick(lists, wanted: "Shopping list"), 1)
        XCTAssertEqual(ListsLogic.pick(lists, wanted: "nope"), 0)
        XCTAssertEqual(ListsLogic.pick(lists, wanted: nil), 0)
    }

    func testTheDraftReadsADayOrADayAndATime() {
        let day = ListsLogic.draft(of: ListItem(uid: "a", summary: "x", done: false, due: "2026-12-24"), calendar: calendar)
        XCTAssertEqual(day, TaskDraft(day: "2026-12-24", time: nil))
        // Chicago is six hours behind UTC in December.
        let timed = ListsLogic.draft(of: ListItem(uid: "a", summary: "x", done: false, due: "2026-12-24T15:30:00+00:00",
                                                  priority: "urgent"), calendar: calendar)
        XCTAssertEqual(timed, TaskDraft(day: "2026-12-24", time: 9 * 60 + 30))
        let local = ListsLogic.draft(of: ListItem(uid: "a", summary: "x", done: false, due: "2026-12-24T17:00:00"), calendar: calendar)
        XCTAssertEqual(local.time, 17 * 60)
        XCTAssertEqual(ListsLogic.draft(of: ListItem(uid: "a", summary: "x", done: false, due: "soon"), calendar: calendar), TaskDraft())
    }

    func testTheDayAndTheTimeMoveBySteps() {
        XCTAssertEqual(ListsLogic.shiftDay(nil, by: 1, today: "2026-12-20", calendar: calendar), "2026-12-21")
        XCTAssertEqual(ListsLogic.shiftDay("2027-01-01", by: -1, today: "2026-12-20", calendar: calendar), "2026-12-31")
        XCTAssertEqual(ListsLogic.shiftTime(nil, by: 30), 9 * 60)
        XCTAssertEqual(ListsLogic.shiftTime(9 * 60 + 30, by: 30), 10 * 60)
        XCTAssertEqual(ListsLogic.shiftTime(23 * 60 + 30, by: 30), 23 * 60 + 30)
        XCTAssertEqual(ListsLogic.shiftTime(0, by: -30), 0)
    }

    func testOnlyWhatChangedIsSentAndOnlyWhatTheListKeeps() {
        let first = TaskDraft(day: "2026-12-24", time: nil, priority: "low", parent: "")
        XCTAssertNil(ListsLogic.patch(first, from: first, fields: all))
        var draft = first
        draft.priority = "high"
        XCTAssertEqual(ListsLogic.patch(draft, from: first, fields: all)?["priority"] as? String, "high")
        XCTAssertEqual(ListsLogic.patch(draft, from: first, fields: all)?.count, 1)
        draft = first
        draft.day = nil
        XCTAssertTrue(ListsLogic.patch(draft, from: first, fields: all)?["due_date"] is NSNull, "null clears")
        draft = first
        draft.time = 9 * 60 + 30
        XCTAssertEqual(ListsLogic.patch(draft, from: first, fields: all)?["due_datetime"] as? String, "2026-12-24T09:30:00")
        // A list that keeps no time: the day alone; no priority or parent: never sent.
        let dayOnly = TaskFields(due: true)
        draft = TaskDraft(day: "2026-12-25", time: 9 * 60, priority: "high", parent: "b")
        let sent = ListsLogic.patch(draft, from: first, fields: dayOnly)!
        XCTAssertEqual(sent.keys.sorted(), ["due_date"])
        XCTAssertEqual(sent["due_date"] as? String, "2026-12-25")
        // And the message goes as JSON with null.
        XCTAssertEqual(JSONText.encode(["due_date": NSNull()]), #"{"due_date":null}"#)
    }

    func testATaskSitsUnderAnOpenTaskNotItselfNorItsOwnSubTask() {
        let a = ListItem(uid: "a", summary: "A", done: false)
        let items = [a, ListItem(uid: "b", summary: "B", done: false, parent: "a"),
                     ListItem(uid: "c", summary: "C", done: true), ListItem(uid: "d", summary: "D", done: false)]
        XCTAssertEqual(ListsLogic.parentChoices(a, in: items).map(\.uid), ["d"])
    }

    func testSubTasksSitUnderTheirParentOneLevelDeep() {
        let items = [ListItem(uid: "b", summary: "B", done: false, parent: "a"), ListItem(uid: "a", summary: "A", done: false),
                     ListItem(uid: "c", summary: "C", done: false), ListItem(uid: "x", summary: "X", done: false, parent: "y"),
                     ListItem(uid: "y", summary: "Y", done: false, parent: "x")]
        let rows = ListsLogic.nested(items)
        XCTAssertEqual(rows.map(\.item.uid), ["a", "b", "c", "x", "y"])
        XCTAssertEqual(rows.map(\.sub), [false, true, false, true, true])
    }

    func testTheLineUnderATaskSaysWhenItIsDue() {
        let now = Fixed.date(2026, 12, 20, 12)
        func due(_ s: String, done: Bool = false) -> TaskDue? {
            ListsLogic.due(ListItem(uid: "a", summary: "x", done: done, due: s), now: now, calendar: calendar)
        }
        XCTAssertEqual(due("2026-12-19"), .overdue)
        XCTAssertEqual(due("2026-12-20"), .today(time: nil))
        XCTAssertEqual(due("2026-12-20T11:00:00"), .overdue)
        XCTAssertEqual(due("2026-12-20T15:00:00"), .today(time: 15 * 60))
        XCTAssertEqual(due("2026-12-21"), .tomorrow(time: nil))
        XCTAssertEqual(due("2026-12-24"), .on(day: "2026-12-24"))
        XCTAssertNil(due("2026-12-19", done: true))
        XCTAssertNil(due(""))
    }

    func testASavedChangeShowsAtOnce() {
        let lists = [HouseList(id: "todo.mine", name: "Mine", mayCheck: true, read: true,
                               items: [ListItem(uid: "a", summary: "A", done: false, due: "2026-12-24")])]
        let draft = TaskDraft(day: "2026-12-25", time: 9 * 60, priority: "high", parent: "")
        let item = ListsLogic.applied(lists, list: "todo.mine", uid: "a", draft: draft, fields: all)[0].items[0]
        XCTAssertEqual(item.due, "2026-12-25T09:00:00")
        XCTAssertEqual(item.priority, "high")
        XCTAssertEqual(ListsLogic.applied(lists, list: "todo.mine", uid: "a", draft: draft,
                                          fields: TaskFields(due: true))[0].items[0].due, "2026-12-25")
    }
}

private let identity = TVIdentity(version: "0.1.0", bundleId: "app.homeframe.ios", model: "AppleTV14,1",
                                  system: "tvOS 26.2")
private let pairing = TVPairing(hubURL: "http://192.0.2.7:8520", pairServer: "http://192.0.2.7:8080",
                                tvId: "den-tv", room: "den", token: "k1", discoverySecret: "d1")

@MainActor
final class TVListsHouseTests: XCTestCase {
    private func house() async -> (TVHouse, FakeHubSocket) {
        let connector = FakeHubConnector()
        let house = TVHouse(pairing: pairing, connector: connector, transport: FakeTVServer(), identity: identity)
        house.start()
        await until("dialed") { connector.sockets.count == 1 }
        let socket = connector.sockets[0]
        socket.say(J(text: TVBundleTests.bundle).raw as! [String: Any])
        await until("ready") { house.ready && house.hubConnected }
        addTeardownBlock { @MainActor in house.stop() }
        return (house, socket)
    }

    private let answer: [String: Any] = ["ok": true, "lists": [
        ["id": "todo.chores", "name": "Chores", "may_check": true, "read": true,
         "fields": ["due": true, "due_time": true, "priorities": ["high", "medium", "low"], "parent": true],
         "items": [["uid": "c1", "summary": "Water the plants", "done": false]]],
        ["id": "todo.shopping_list", "name": "Shopping", "may_check": true, "read": true,
         "items": [["uid": "s1", "summary": "Milk", "done": false]]],
    ]]

    func testOpenedBeforeTheSocketIsUpThePageWaitsInsteadOfGivingUp() async {
        let house = TVHouse(pairing: pairing, connector: FakeHubConnector(), transport: FakeTVServer(), identity: identity)
        await house.readLists()
        XCTAssertFalse(house.listsLoaded, "still loading, not \"can't be read\"")
        XCTAssertNil(house.lists)
    }

    func testTheHelloSaysItHasAListsPage() async {
        let (_, socket) = await house()
        await until("hello") { !socket.sent(type: "hello").isEmpty }
        XCTAssertEqual(socket.sent(type: "hello")[0]["pages"].strings, ["lists"])
    }

    func testShowTheShoppingListOpensItAndADetailIsSaved() async {
        let (house, socket) = await house()
        socket.say(["type": "command", "id": "1", "action": "show_lists", "data": ["list": "shopping"]])
        await until("asked") { !socket.sent(type: "tv_lists").isEmpty }
        XCTAssertEqual(house.path.last, .lists)
        let asked = socket.sent(type: "tv_lists")[0]
        socket.say(["type": "tv_answer", "id": asked["id"].int!].merging(answer) { a, _ in a })
        await until("read") { house.listsLoaded }
        XCTAssertEqual(house.chosenList, 1)

        let chores = house.lists![0], item = chores.items[0]
        let first = ListsLogic.draft(of: item, calendar: .current)
        var draft = first
        draft.priority = "high"
        async let saved = house.save(draft, from: first, item: item, list: chores)
        await until("sent") { !socket.sent(type: "tv_list_update").isEmpty }
        let update = socket.sent(type: "tv_list_update")[0]
        XCTAssertEqual(update["list"].str, "todo.chores")
        XCTAssertEqual(update["uid"].str, "c1")
        XCTAssertEqual(update["priority"].str, "high")
        XCTAssertFalse(update["due_date"].exists, "only what changed")
        socket.say(["type": "tv_answer", "id": update["id"].int!, "ok": true])
        let refused = await saved
        XCTAssertNil(refused)
        XCTAssertEqual(house.lists?[0].items[0].priority, "high", "shown at once")
    }

    func testARefusalIsSaidInTheServicesWords() async {
        let (house, socket) = await house()
        house.openLists()
        await until("asked") { !socket.sent(type: "tv_lists").isEmpty }
        socket.say(["type": "tv_answer", "id": socket.sent(type: "tv_lists")[0]["id"].int!].merging(answer) { a, _ in a })
        await until("read") { house.listsLoaded }
        let chores = house.lists![0], item = chores.items[0]
        let first = ListsLogic.draft(of: item, calendar: .current)
        var draft = first
        draft.parent = "x"
        async let saved = house.save(draft, from: first, item: item, list: chores)
        await until("sent") { !socket.sent(type: "tv_list_update").isEmpty }
        socket.say(["type": "tv_answer", "id": socket.sent(type: "tv_list_update")[0]["id"].int!, "ok": false,
                    "error": "Microsoft To Do keeps no sub-tasks."])
        let refused = await saved
        XCTAssertEqual(refused, "Microsoft To Do keeps no sub-tasks.")
        XCTAssertEqual(house.lists?[0].items[0].parent, "", "nothing changed")
    }

    func testATickIsShownAtOnceAndPutBackWhenRefused() async {
        let (house, socket) = await house()
        house.openLists()
        await until("asked") { !socket.sent(type: "tv_lists").isEmpty }
        socket.say(["type": "tv_answer", "id": socket.sent(type: "tv_lists")[0]["id"].int!].merging(answer) { a, _ in a })
        await until("read") { house.listsLoaded }
        house.tick(house.lists![1], house.lists![1].items[0])
        XCTAssertEqual(house.lists?[1].items[0].done, true)
        await until("sent") { !socket.sent(type: "tv_list_check").isEmpty }
        socket.say(["type": "tv_answer", "id": socket.sent(type: "tv_list_check")[0]["id"].int!, "ok": false])
        await until("put back") { house.lists?[1].items[0].done == false }
    }
}

/// Pictures of the lists page and a task's details, for a person to look at
/// (HF_SHOTS=folder; nothing is written without it). They also prove the
/// views build from real answers without trapping.
@MainActor
final class TVListsPictureTests: XCTestCase {
    func testThePageAndTheDetailsDraw() async throws {
        let connector = FakeHubConnector()
        let house = TVHouse(pairing: pairing, connector: connector, transport: FakeTVServer(), identity: identity)
        house.start()
        await until("dialed") { connector.sockets.count == 1 }
        let socket = connector.sockets[0]
        socket.say(J(text: TVBundleTests.bundle).raw as! [String: Any])
        await until("ready") { house.ready && house.hubConnected }
        addTeardownBlock { @MainActor in house.stop() }
        let today = ListsLogic.today(Date(), calendar: .current)
        let tomorrow = ListsLogic.shiftDay(today, by: 1, today: today, calendar: .current)
        house.openLists()
        await until("asked") { !socket.sent(type: "tv_lists").isEmpty }
        socket.say(["type": "tv_answer", "id": socket.sent(type: "tv_lists")[0]["id"].int!, "ok": true, "lists": [
            ["id": "todo.chores", "name": "Chores", "may_check": true, "read": true,
             "fields": ["due": true, "due_time": true, "priorities": ["high", "medium", "low"], "parent": true],
             "items": [
                ["uid": "c1", "summary": "Call the plumber", "done": false, "due": "\(today)T15:00:00", "priority": "high"],
                ["uid": "c2", "summary": "Find the receipt", "done": false, "parent": "c1", "waiting": true],
                ["uid": "c3", "summary": "Water the plants", "done": false, "due": tomorrow],
                ["uid": "c4", "summary": "Take out recycling", "done": true]]],
            ["id": "todo.shopping_list", "name": "Shopping", "may_check": true, "read": true,
             "items": [["uid": "s1", "summary": "Milk", "done": false]]],
        ]])
        await until("read") { house.listsLoaded }
        let list = try XCTUnwrap(house.lists?.first)
        XCTAssertEqual(ListsLogic.nested(list.open).map(\.sub), [false, true, false])
        let page = ImageRenderer(content: TVListsView(house: house).frame(width: 1920, height: 1080))
        let editor = ImageRenderer(content: ZStack { TVGround(); TVTaskEditor(house: house, item: list.items[1], list: list) {} .padding(80) }
            .frame(width: 1920, height: 1080))
        let pictures = [("lists-page", page.uiImage), ("task-details", editor.uiImage)]
        for (_, image) in pictures { XCTAssertNotNil(image) }
        guard let folder = ProcessInfo.processInfo.environment["HF_SHOTS"] else { return }
        for (name, image) in pictures {
            try image?.pngData()?.write(to: URL(fileURLWithPath: folder).appendingPathComponent("\(name).png"))
        }
    }
}
