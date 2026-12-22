import UserNotifications
import XCTest
@testable import Homeframe

/// Quick add and the household inbox: the pure parts (Personal/QuickAdd.swift,
/// HouseholdInbox.swift), as the Android app's QuickTest and InboxTest hold them.
final class QuickInboxLogicTests: XCTestCase {
    private var utc: Calendar = {
        var calendar = Calendar(identifier: .gregorian)
        calendar.timeZone = TimeZone(identifier: "UTC")!
        return calendar
    }()

    private func at(_ text: String) -> Date { ISO8601DateFormatter().date(from: text)! }

    func testAChatLinkCodeIsReadAndOnlyASignalAddressIsOpened() {
        let ok = ChatLink.parse(["code": "K7MQ2X", "bot": "+15550100", "link": "https://signal.me/#p/+15550100"])
        XCTAssertEqual(ok, ChatLink(code: "K7MQ2X", number: "+15550100", link: URL(string: "https://signal.me/#p/+15550100")))
        XCTAssertNil(ChatLink.parse(["code": "K7MQ2X", "bot": "+15550100", "link": "https://evil.example/x"])?.link)
        let tg = ChatLink.parse(["code": "K7MQ2X", "bot": "homeframe_bot", "link": "https://t.me/homeframe_bot?start=K7MQ2X"], site: "https://t.me/")
        XCTAssertEqual(tg?.link, URL(string: "https://t.me/homeframe_bot?start=K7MQ2X"))
        XCTAssertNil(ChatLink.parse(["code": "K7MQ2X", "link": "https://t.me/x"])?.link)
        XCTAssertNil(ChatLink.parse(["detail": "Turn on Signal"]))
    }

    func testAnInboxItemIsNewsOnceAndAgainWhenItProposesMore() {
        let waiting = InboxWaiting.parseAll([
            ["id": "flyer-1", "count": 3, "headline": "3 things from the school flyer", "at": "x"],
            ["id": "000000000000", "count": 0, "headline": ""], ["count": 2], "junk",
        ])
        XCTAssertEqual(waiting.map(\.id), ["flyer-1", "000000000000"])
        XCTAssertEqual(InboxNotifyPolicy.fresh(waiting, known: []).map(\.headline), ["3 things from the school flyer"])
        let known = InboxNotifyPolicy.remembered(waiting, known: [])
        XCTAssertEqual(known, ["flyer-1=3", "000000000000=0"])
        XCTAssertTrue(InboxNotifyPolicy.fresh(waiting, known: known).isEmpty)
        // Two were decided: still not news. Read again, five now: news.
        let fewer = [InboxWaiting(id: "flyer-1", count: 1, headline: "1 thing")]
        XCTAssertTrue(InboxNotifyPolicy.fresh(fewer, known: known).isEmpty)
        XCTAssertEqual(InboxNotifyPolicy.remembered(fewer, known: known), ["flyer-1=3"])
        let more = [InboxWaiting(id: "flyer-1", count: 5, headline: "5 things")]
        XCTAssertEqual(InboxNotifyPolicy.fresh(more, known: known).count, 1)
        // An item that left the inbox is forgotten.
        XCTAssertEqual(InboxNotifyPolicy.remembered([], known: known), [])
    }

    func testAProposalReadsTheServersFieldsAndSaysWhen() {
        let entries = InboxEntry.parseAll(["items": [[
            "id": "flyer-1", "title": "School flyer", "note": "from the fridge", "by_name": "Sam",
            "reading": "done",
            "proposals": [
                ["id": "p1", "kind": "event", "status": "proposed", "title": "Science fair", "confidence": 0.9,
                 "who": [["id": "ada", "name": "Ada"]], "all_day": false,
                 "start": "2026-03-12T18:30:00-07:00", "end": "2026-03-12T20:00:00-07:00",
                 "location": "Gym", "repeat": "", "calendar": "calendar.family", "warnings": ["Overlaps Dinner"],
                 "may": true],
                ["id": "p2", "kind": "event", "all_day": true, "start": "2026-03-09", "end": "2026-03-10"],
                ["id": "p3", "kind": "todo", "title": "Permission slip", "due": "2026-03-06", "confidence": 0.5,
                 "list": "todo.family", "status": "approved"],
                ["id": "p4", "kind": "meal", "title": "Tacos", "date": "2026-03-12", "slot": "dinner"],
            ],
        ], ["title": "no id"]]])
        XCTAssertEqual(entries.count, 1)
        let p = entries[0].proposals
        XCTAssertEqual(entries[0].byName, "Sam")
        XCTAssertEqual(p[0].who, ["Ada"])
        XCTAssertTrue(p[0].may)
        XCTAssertFalse(p[1].may, "the server did not say yes")
        XCTAssertEqual(p.map(\.waiting), [true, true, false, true])
        XCTAssertEqual(InboxWords.whenText(p[0]), "Thu, Mar 12 · 6:30 PM")
        XCTAssertEqual(InboxWords.whenText(p[1]), "Mon, Mar 9 (all day)")
        XCTAssertEqual(InboxWords.whenText(p[2]), "Due Fri, Mar 6")
        XCTAssertEqual(InboxWords.whenText(p[3]), "Thu, Mar 12 · dinner")
        XCTAssertEqual(InboxWords.whenText(InboxProposal(id: "x", kind: "todo")), "")
        XCTAssertEqual(InboxWords.sureness(0.9), .sure)
        XCTAssertEqual(InboxWords.sureness(0.6), .likely)
        XCTAssertEqual(InboxWords.sureness(0.5), .check)
        XCTAssertEqual(InboxWords.timeOf(p[0]), "18:30")
        XCTAssertNil(InboxWords.timeOf(p[1]))
    }

    func testAnEditKeepsAnEventsLengthAndSendsOnlyWhatChanged() {
        let timed = InboxProposal(id: "p1", kind: "event", title: "Science fair",
                                  start: "2026-03-12T18:30:00-07:00", end: "2026-03-12T20:00:00-07:00",
                                  location: "Gym", repeat: "weekly", calendar: "calendar.family")
        var edits = InboxWords.edits(timed, title: "  Science fair!  ", date: "2026-03-13", time: "17:00")
        XCTAssertEqual(edits["title"] as? String, "Science fair!")
        XCTAssertEqual(edits["start"] as? String, "2026-03-13T17:00")
        XCTAssertEqual(edits["end"] as? String, "2026-03-13T18:30")
        // The day alone: its own time stays.
        edits = InboxWords.edits(timed, title: "Science fair", date: "2026-03-13", time: nil)
        XCTAssertEqual(edits["start"] as? String, "2026-03-13T18:30")
        // The title alone.
        XCTAssertEqual(InboxWords.edits(timed, title: "Fair", date: nil, time: nil).keys.sorted(), ["title"])

        let days = InboxProposal(id: "p2", kind: "event", allDay: true, start: "2026-03-09", end: "2026-03-11")
        edits = InboxWords.edits(days, title: "Trip", date: "2026-03-30", time: nil)
        XCTAssertEqual(edits["start"] as? String, "2026-03-30")
        XCTAssertEqual(edits["end"] as? String, "2026-04-01", "two days stay two days, across the month's end")

        XCTAssertEqual(InboxWords.edits(InboxProposal(id: "p", kind: "meal", date: "2026-03-12"), title: "Tacos",
                                        date: "2026-03-14", time: nil)["date"] as? String, "2026-03-14")
        XCTAssertEqual(InboxWords.edits(InboxProposal(id: "p", kind: "todo", due: "2026-03-06"), title: "Slip",
                                        date: "2026-03-07", time: nil)["due"] as? String, "2026-03-07")

        // The fuller edit: only what differs, and "only once" for one that repeats.
        let same = InboxWords.fullEdits(timed, title: "Science fair", date: nil, time: nil,
                                        more: InboxMore(location: "Gym", calendar: "calendar.family"))
        XCTAssertEqual(same.keys.sorted(), ["title"])
        let changed = InboxWords.fullEdits(timed, title: "Science fair", date: nil, time: nil,
                                           more: InboxMore(location: " Hall ", calendar: "calendar.sam", once: true))
        XCTAssertEqual(changed["location"] as? String, "Hall")
        XCTAssertEqual(changed["calendar"] as? String, "calendar.sam")
        XCTAssertEqual(changed["rrule"] as? String, "")
        let meal = InboxWords.fullEdits(InboxProposal(id: "p", kind: "meal", slot: "dinner"), title: "Tacos",
                                        date: nil, time: nil, more: InboxMore(list: "todo.x", slot: "lunch"))
        XCTAssertEqual(meal["slot"] as? String, "lunch")
        XCTAssertNil(meal["list"])
        // A list item the reader found no list for: the one the sheet shows goes with it
        // (the server refuses one with nowhere to go).
        let unplaced = InboxWords.fullEdits(InboxProposal(id: "p", kind: "todo"), title: "Buy cleats",
                                            date: nil, time: nil, more: InboxMore(list: "todo.shopping"))
        XCTAssertEqual(unplaced["list"] as? String, "todo.shopping")
        XCTAssertEqual(InboxWords.nameOf("calendar.soccer_club", choices: []), "Soccer club")
        XCTAssertEqual(InboxWords.nameOf("calendar.family", choices: [QuickChoice(id: "calendar.family", name: "Family")]), "Family")
    }

    func testQuickAddOffersOnlyWhatThisPersonMayAdd() {
        let choices = QuickChoices.from([
            "calendars": [["id": "calendar.sam", "name": "Sam"], ["name": "no id"]], "calendar": "calendar.sam",
            "lists": [["id": "todo.shopping_list", "name": "Shopping list"]], "list": "todo.shopping_list",
            "task_lists": [["id": "todo.tasks", "name": "Tasks", "due": true], ["id": "todo.shopping_list", "name": "Shopping list", "due": false]],
            "task_list": "todo.tasks", "meals": true, "slots": ["breakfast", "dinner"], "slot": "dinner",
            "inbox": true, "message": ["send": true],
        ])
        XCTAssertEqual(choices.kinds(known: true), [.event, .task, .todo, .meal])
        XCTAssertEqual(choices.calendars, [QuickChoice(id: "calendar.sam", name: "Sam")])
        XCTAssertTrue(choices.keepsDue(nil))
        XCTAssertFalse(choices.keepsDue("todo.shopping_list"))
        XCTAssertEqual(choices.slots, ["breakfast", "dinner"])
        // A Kid's phone: the shopping list, and nothing else.
        let kid = QuickChoices.from(["calendars": [], "lists": [["id": "todo.shopping_list", "name": "Shopping list"]],
                                     "task_lists": [], "meals": false])
        XCTAssertEqual(kid.kinds(known: true), [.todo])
        XCTAssertEqual(kid.slots, ["breakfast", "lunch", "dinner", "side"])
        // Before the server has said, everything is offered (and the queue holds it).
        XCTAssertEqual(QuickChoices().kinds(known: false), QuickKind.allCases)
        XCTAssertEqual(QuickChoices().kinds(known: true), [])
        XCTAssertEqual(QuickKind.of("meal"), .meal)
        XCTAssertEqual(QuickKind.of("message"), .todo)
        XCTAssertEqual(QuickKind.of(nil), .todo)
    }

    func testTheSmartDefaultsAndTheActionsQuickAddSends() {
        XCTAssertEqual(QuickDefaults.start(now: at("2026-03-12T14:10:00Z"), calendar: utc), at("2026-03-12T14:30:00Z"))
        XCTAssertEqual(QuickDefaults.start(now: at("2026-03-12T14:20:00Z"), calendar: utc), at("2026-03-12T15:00:00Z"))
        XCTAssertEqual(QuickDefaults.start(now: at("2026-03-12T14:50:00Z"), calendar: utc), at("2026-03-12T15:30:00Z"))
        var denver = Calendar(identifier: .gregorian)
        denver.timeZone = TimeZone(identifier: "America/Denver")!
        let start = at("2026-03-13T01:30:00Z")

        var draft = QuickDraft(kind: .event, title: "  Dentist ", when: start, calendar: "calendar.sam")
        var body = draft.body(calendar: denver)
        XCTAssertEqual(body["kind"] as? String, "event")
        XCTAssertEqual(body["title"] as? String, "Dentist")
        XCTAssertEqual(body["calendar"] as? String, "calendar.sam")
        XCTAssertEqual(body["all_day"] as? Bool, false)
        XCTAssertEqual(body["start"] as? String, "2026-03-12T19:30:00-06:00")
        XCTAssertEqual(body["end"] as? String, "2026-03-12T20:30:00-06:00")
        draft.allDay = true
        body = draft.body(calendar: denver)
        XCTAssertEqual(body["start"] as? String, "2026-03-12")
        XCTAssertEqual(body["end"] as? String, "2026-03-13")

        body = QuickDraft(kind: .task, title: "Taxes", taskList: "todo.tasks", due: start).body(calendar: denver)
        XCTAssertEqual(body["list"] as? String, "todo.tasks")
        XCTAssertEqual(body["due"] as? String, "2026-03-12")
        XCTAssertNil(QuickDraft(kind: .task, title: "Taxes").body(calendar: denver)["due"])

        body = QuickDraft(kind: .todo, title: "Milk", list: "todo.shopping_list").body(calendar: denver)
        XCTAssertEqual(body as NSDictionary, ["kind": "todo", "title": "Milk", "list": "todo.shopping_list"])

        body = QuickDraft(kind: .meal, title: "Tacos", when: start, slot: "lunch").body(calendar: denver)
        XCTAssertEqual(body as NSDictionary, ["kind": "meal", "title": "Tacos", "date": "2026-03-12", "slot": "lunch"])

        XCTAssertFalse(QuickDraft(title: "  ").ready)
        let pending = QuickDraft(kind: .todo, title: " Milk ").pending(at: start)
        XCTAssertEqual(pending.kind, "todo")
        XCTAssertEqual(pending.label, "Milk")
        XCTAssertNotNil(pending.id.range(of: "^[A-Za-z0-9-]{8,64}$", options: .regularExpression),
                        "an id the server takes (panels/quick.py CLIENT_ID)")
    }

    func testLinksAndNotificationsLeadToTheRightSheet() {
        XCTAssertEqual(PersonalLink.of(URL(string: "homeframe://quick")!), .quick(nil))
        XCTAssertEqual(PersonalLink.of(URL(string: "homeframe://quick/meal")!), .quick(.meal))
        XCTAssertEqual(PersonalLink.of(URL(string: "homeframe://inbox/flyer-1")!), .inbox("flyer-1"))
        XCTAssertEqual(PersonalLink.of(URL(string: "homeframe://inbox/..%2Fadmin")!), .inbox(nil))
        XCTAssertNil(PersonalLink.of(URL(string: "homeframe://open")!))
        XCTAssertNil(PersonalLink.of(URL(string: "https://quick/")!))

        let id = InboxNames.identifier("flyer-1")
        let tap = UNNotificationDefaultActionIdentifier
        XCTAssertEqual(NotificationRoute.of(identifier: id, action: tap, userInfo: [InboxNames.itemKey: "flyer-1"]),
                       .inbox("flyer-1"))
        XCTAssertEqual(NotificationRoute.of(identifier: id, action: tap, userInfo: [:]), .inbox("flyer-1"))
        // Swiped away: nothing opens. Something dropped from the queue: a tap only opens the app.
        XCTAssertEqual(NotificationRoute.of(identifier: id, action: UNNotificationDismissActionIdentifier, userInfo: [:]), .other)
        XCTAssertEqual(NotificationRoute.of(identifier: InboxNames.droppedPrefix + "x", action: tap, userInfo: [:]), .other)
        // A message's is still a message's.
        XCTAssertEqual(NotificationRoute.of(identifier: NotificationNames.identifier("0ba5b0906845"), action: tap, userInfo: [:]),
                       .message("0ba5b0906845"))
    }
}

/// Quick add, the queue and the household inbox against the fake server (Personal/PersonalSync.swift).
@MainActor
final class QuickInboxSyncTests: XCTestCase {
    private let lan = "http://192.0.2.10:8080"
    private var server: PersonalServer!
    private var notifier: FakeMessageNotifier!
    private var files: SharedFiles!
    private var reloads = 0

    private func make() -> PersonalSync {
        server = PersonalServer()
        notifier = FakeMessageNotifier()
        let defaults = scratchDefaults()
        let store = PairingStore(defaults: defaults, secrets: MemorySecrets())
        store.save(Pairing(serverURL: lan, panelId: "sams-iphone", token: "key-1", discoverySecret: ""))
        store.use = .personal
        files = scratchFiles()
        reloads = 0
        let sync = PersonalSync(store: store, prefs: PersonalPrefs(defaults: defaults), files: files,
                                notifier: notifier, send: server.send, form: "phone")
        sync.reloadWidgets = { [weak self] in self?.reloads += 1 }
        return sync
    }

    private func milk(_ id: String = "add-00001") -> Pending {
        var item = QuickDraft(kind: .todo, title: "Milk", list: "todo.shopping_list").pending(at: Date())
        item.id = id
        return item
    }

    func testTheInboxNotifiesOncePerItemAndAgainWhenItProposesMore() async {
        let sync = make()
        server.personal["inbox"] = [["id": "flyer-1", "count": 3, "headline": "3 things from the school flyer"],
                                    ["id": "cd34ef56ab12", "count": 1, "headline": ""]]
        await assertSame(await sync.poll(), .answered(posted: 2))
        XCTAssertEqual(notifier.shown, [
            PlainNote(identifier: "homeframe-inbox-flyer-1", title: "3 things from the school flyer",
                      body: "Tap to approve, edit or reject each one.", thread: "homeframe-inbox",
                      info: ["homeframe_inbox": "flyer-1"]),
            PlainNote(identifier: "homeframe-inbox-cd34ef56ab12", title: "Household inbox",
                      body: "Tap to approve, edit or reject each one.", thread: "homeframe-inbox",
                      info: ["homeframe_inbox": "cd34ef56ab12"]),
        ])
        await assertSame(await sync.poll(), .answered(posted: 0))
        server.personal["inbox"] = [["id": "flyer-1", "count": 4, "headline": "4 things from the school flyer"]]
        await assertSame(await sync.poll(), .answered(posted: 1))
        XCTAssertEqual(notifier.shown.last?.title, "4 things from the school flyer")
    }

    func testTheInboxWaitsForPermissionAndFollowsTheSwitch() async {
        let sync = make()
        notifier.allowed = .notAsked
        server.personal["inbox"] = [["id": "flyer-1", "count": 3, "headline": "3 things"]]
        await assertSame(await sync.poll(), .answered(posted: 0))
        notifier.allowed = .allowed
        await assertSame(await sync.poll(), .answered(posted: 1))
        let quiet = make()
        quiet.prefs.notifyMessages = false
        server.personal["inbox"] = [["id": "flyer-1", "count": 3, "headline": "3 things"]]
        await quiet.poll()
        XCTAssertTrue(notifier.shown.isEmpty)
    }

    func testQuickAddIsSentAtOnceWithItsIdAndTheServersWordsComeBackWhenRefused() async {
        let sync = make()
        let (outcome, _) = await sync.submit(milk())
        XCTAssertEqual(outcome, .sent)
        let body = server.calls(to: "/api/agent/personal/do")[0].body
        XCTAssertEqual(body as NSDictionary, ["kind": "todo", "title": "Milk", "list": "todo.shopping_list",
                                               "client_id": "add-00001"])
        XCTAssertTrue(sync.outbox.items.isEmpty)

        server.doAnswer = (403, ["detail": "Your profile does not add to lists."])
        let (refused, words) = await sync.submit(milk("add-00002"))
        XCTAssertEqual(refused, .drop)
        XCTAssertEqual(words, "Your profile does not add to lists.")
        XCTAssertTrue(sync.outbox.items.isEmpty)
        XCTAssertTrue(notifier.shown.isEmpty, "the sheet in front says it; no notification")
    }

    func testQuickAddWithNoConnectionWaitsAndGoesOnceAtTheNextCheck() async {
        let sync = make()
        server.deadHosts = ["192.0.2.10"]
        let (outcome, _) = await sync.submit(milk())
        XCTAssertEqual(outcome, .retry)
        XCTAssertEqual(sync.outbox.items.map(\.label), ["Milk"])
        await assertSame(await sync.poll(), .unreachable)
        XCTAssertEqual(sync.outbox.items.count, 1)

        server.deadHosts = []
        await sync.poll()
        await sync.poll()
        let sent = server.calls(to: "/api/agent/personal/do").filter { $0.body["client_id"] as? String == "add-00001" }
        XCTAssertEqual(sent.count, 2, "once while away, once when the server was back, and never again")
        XCTAssertTrue(sync.outbox.items.isEmpty)
        XCTAssertTrue(notifier.shown.isEmpty)
    }

    func testWhatIsRefusedLaterIsSaidOnceAsANotification() async {
        let sync = make()
        server.deadHosts = ["192.0.2.10"]
        _ = await sync.submit(milk())
        server.deadHosts = []
        server.doAnswer = (422, ["detail": "Choose a list."])
        await sync.poll()
        XCTAssertEqual(notifier.shown, [PlainNote(identifier: "homeframe-outbox-add-00001", title: "Couldn’t add “Milk”",
                                                  body: "Choose a list.", thread: "homeframe-inbox")])
        await sync.poll()
        XCTAssertEqual(notifier.shown.count, 1)
    }

    func testAWaitingTickGoesWithTheAppsCheckAndTheWidgetsAreDrawnAgain() async {
        let sync = make()
        sync.publishLink()
        var snapshot = WidgetSnapshot()
        snapshot.chores = [ChoreItem(id: "a", name: "Feed the cat", points: 1, done: false)]
        files.save(snapshot)
        sync.outbox.add(.tick(choreId: "a", name: "Feed the cat", done: true, id: "tick-0001", at: Date()))
        server.doAnswer = (200, ["ok": true, "chores": [["id": "a", "name": "Feed the cat", "done": true]]])
        reloads = 0
        await sync.poll()
        XCTAssertEqual(server.calls(to: "/api/agent/personal/do").map { $0.body["client_id"] as? String }, ["tick-0001"])
        XCTAssertEqual(files.snapshot.chores?.map(\.done), [true])
        XCTAssertGreaterThan(reloads, 0)
    }

    func testQuickAddsChoicesAreKeptForTheNextOpen() async {
        let sync = make()
        XCTAssertFalse(sync.quickChoices.known)
        server.quickAnswer = (200, ["calendars": [["id": "calendar.sam", "name": "Sam"]], "calendar": "calendar.sam",
                                    "lists": [], "task_lists": [], "meals": false])
        let fresh = await sync.refreshQuickChoices()
        XCTAssertEqual(fresh?.kinds(known: true), [.event])
        XCTAssertTrue(sync.quickChoices.known)
        XCTAssertEqual(sync.quickChoices.choices.calendar, "calendar.sam")
        server.deadHosts = ["192.0.2.10"]
        await assertSame(await sync.refreshQuickChoices(), nil)
        XCTAssertEqual(sync.quickChoices.choices.calendars.count, 1, "what was known stays")
    }

    func testTheInboxIsReadAndAProposalApprovedWithEditsOrRejected() async {
        let sync = make()
        let item: [String: Any] = ["id": "flyer-1", "title": "School flyer", "by_name": "Sam", "proposals": [
            ["id": "p1", "kind": "event", "status": "proposed", "title": "Science fair", "may": true],
            ["id": "p2", "kind": "todo", "status": "proposed", "title": "Permission slip", "may": true]]]
        server.inboxAnswer = (200, ["items": [item], "may": ["event", "todo"]])
        guard case .items(let entries) = await sync.inbox() else { return XCTFail("no inbox") }
        XCTAssertEqual(entries.first?.proposals.map(\.title), ["Science fair", "Permission slip"])

        server.decideAnswer = (200, ["id": "flyer-1", "title": "School flyer", "proposals": [
            ["id": "p1", "kind": "event", "status": "approved", "title": "Fair", "may": true],
            ["id": "p2", "kind": "todo", "status": "proposed", "title": "Permission slip", "may": true]]])
        let approved = await sync.decide(item: "flyer-1", proposal: "p1", approve: true, edits: ["title": "Fair"])
        guard case .done(let after) = approved else { return XCTFail("not approved") }
        XCTAssertEqual(after.proposals.map(\.waiting), [false, true])
        let call = server.calls.last!
        XCTAssertEqual(call.path, "/api/agent/personal/inbox/flyer-1/proposals/p1")
        XCTAssertEqual(call.body as NSDictionary, ["action": "approve", "edits": ["title": "Fair"]])
        XCTAssertTrue(notifier.clearedIdentifiers.isEmpty, "one still waits: the notification stays")

        server.decideAnswer = (200, ["id": "flyer-1", "proposals": [
            ["id": "p1", "status": "approved"], ["id": "p2", "status": "rejected"]]])
        _ = await sync.decide(item: "flyer-1", proposal: "p2", approve: false)
        XCTAssertEqual(server.calls.last?.body as NSDictionary?, ["action": "reject"])
        XCTAssertEqual(notifier.clearedIdentifiers, ["homeframe-inbox-flyer-1"])

        // A Kid approving an event: the server's words. No answer: none.
        server.decideAnswer = (403, ["detail": "An adult approves calendar events."])
        await assertSame(await sync.decide(item: "flyer-1", proposal: "p1", approve: true),
                         .failed("An adult approves calendar events."))
        server.deadHosts = ["192.0.2.10"]
        await assertSame(await sync.decide(item: "flyer-1", proposal: "p1", approve: true), .failed(nil))
        await assertSame(await sync.inbox(), .away)
    }
}
