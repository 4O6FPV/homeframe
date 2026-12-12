import XCTest
@testable import Homeframe

/// Someone's own app beyond its board (Personal/): which messages are news,
/// the check with the server, the notifications it posts, and what it tells
/// its widgets.
final class InboxPolicyTests: XCTestCase {
    private func message(_ id: String) -> InboxMessage {
        InboxMessage(id: id, text: "t", from: "", urgent: false)
    }

    func testOnlyMessagesNotShownYetAreNewsOldestFirst() {
        let inbox = [message("c"), message("b"), message("a")] // the server's order: newest first
        XCTAssertEqual(InboxPolicy.fresh(inbox, notified: ["b"]).map(\.id), ["a", "c"])
        XCTAssertTrue(InboxPolicy.fresh(inbox, notified: ["a", "b", "c"]).isEmpty)
    }

    func testAMessageThatLeftTheInboxAndCameBackIsNotNews() {
        let remembered = InboxPolicy.remembered([message("b")], notified: ["a"])
        XCTAssertEqual(remembered, ["b", "a"])
        XCTAssertTrue(InboxPolicy.fresh([message("a")], notified: remembered).isEmpty)
        let many = (0..<80).map { "old-\($0)" }
        XCTAssertEqual(InboxPolicy.remembered([message("new")], notified: many).count, 50)
        XCTAssertEqual(InboxPolicy.remembered([message("new")], notified: many).first, "new")
    }

    func testAMessageReadsTheServersFields() {
        let parsed = InboxMessage.parseAll([
            ["id": "0ba5b0906845", "text": "Dinner", "from": "Alex", "urgent": true, "sent_at": 1.0],
            ["text": "no id"], 7,
        ])
        XCTAssertEqual(parsed, [InboxMessage(id: "0ba5b0906845", text: "Dinner", from: "Alex", urgent: true)])
    }

    func testAMessageLinkIsOursOnlyWithAMessageId() {
        XCTAssertEqual(MessageLink.id(URL(string: "homeframe://message/0ba5b0906845")!), "0ba5b0906845")
        XCTAssertEqual(MessageLink.id(URL(string: "HOMEFRAME://Message/0ba5b0906845/")!), "0ba5b0906845")
        XCTAssertNil(MessageLink.id(URL(string: "homeframe://message/0BA5B0906845")!))
        XCTAssertNil(MessageLink.id(URL(string: "homeframe://message/../admin")!))
        XCTAssertNil(MessageLink.id(URL(string: "homeframe://open")!))
        XCTAssertNil(MessageLink.id(URL(string: "https://message/0ba5b0906845")!))
        XCTAssertEqual(MessageLink.url("0ba5b0906845")?.absoluteString, "homeframe://message/0ba5b0906845")
    }

    func testANotificationNamesItsMessageByWhatItCarriesOrItsIdentifier() {
        let id = "0ba5b0906845"
        // One the server sent through Apple carries the id (backend messages/apns.py).
        XCTAssertEqual(NotificationNames.messageId(userInfo: ["homeframe_message": id], identifier: "x"), id)
        XCTAssertEqual(NotificationNames.messageId(userInfo: [:], identifier: "homeframe-msg-\(id)"), id)
        XCTAssertNil(NotificationNames.messageId(userInfo: ["homeframe_message": "nope"], identifier: "x"))
        XCTAssertEqual(NotificationNames.identifier(id), "homeframe-msg-\(id)")
    }
}

@MainActor
final class PersonalSyncTests: XCTestCase {
    private let lan = "http://192.0.2.10:8080"
    private var server: PersonalServer!
    private var notifier: FakeMessageNotifier!
    private var store: PairingStore!
    private var files: SharedFiles!
    private var reloads = 0

    private func make(paired: Bool = true, use: Use = .personal) -> PersonalSync {
        server = PersonalServer()
        notifier = FakeMessageNotifier()
        let defaults = scratchDefaults()
        store = PairingStore(defaults: defaults, secrets: MemorySecrets())
        if paired {
            store.save(Pairing(serverURL: lan, panelId: "sams-iphone", token: "key-1", discoverySecret: ""))
            store.use = use
        }
        files = scratchFiles()
        reloads = 0
        let sync = PersonalSync(store: store, prefs: PersonalPrefs(defaults: defaults), files: files,
                                notifier: notifier, send: server.send, form: "phone")
        sync.reloadWidgets = { [weak self] in self?.reloads += 1 }
        return sync
    }

    private func messages(_ ids: String...) -> [[String: Any]] {
        ids.map { ["id": $0, "text": "Text \($0)", "from": $0 == "aaaaaaaaaaaa" ? "Alex" : "", "urgent": false] }
    }

    func testNewMessagesBecomeNotificationsOnceOldestFirst() async {
        let sync = make()
        server.personal["messages"] = messages("bbbbbbbbbbbb", "aaaaaaaaaaaa")
        let first = await sync.poll()
        XCTAssertEqual(first, .answered(posted: 2))
        XCTAssertEqual(notifier.posted, [
            LocalNote(messageId: "aaaaaaaaaaaa", title: "From Alex", body: "Text aaaaaaaaaaaa"),
            LocalNote(messageId: "bbbbbbbbbbbb", title: "Messages for you", body: "Text bbbbbbbbbbbb"),
        ])
        XCTAssertEqual(server.calls(to: "/api/agent/personal")[0].query, "form=phone")
        let again = await sync.poll()
        XCTAssertEqual(again, .answered(posted: 0))
        XCTAssertEqual(notifier.posted.count, 2)
    }

    func testMessagesWaitUntilNotificationsAreAllowed() async {
        let sync = make()
        notifier.allowed = .notAsked
        server.personal["messages"] = messages("aaaaaaaaaaaa")
        let waiting = await sync.poll()
        XCTAssertEqual(waiting, .answered(posted: 0))
        XCTAssertTrue(notifier.posted.isEmpty)
        notifier.allowed = .allowed
        let allowed = await sync.poll()
        XCTAssertEqual(allowed, .answered(posted: 1))
    }

    func testWithMessagesSwitchedOffNothingIsPostedThenOrLater() async {
        let sync = make()
        sync.prefs.notifyMessages = false
        server.personal["messages"] = messages("aaaaaaaaaaaa")
        await sync.poll()
        sync.prefs.notifyMessages = true
        await sync.poll()
        XCTAssertTrue(notifier.posted.isEmpty, "an old message is not news when the switch comes back on")
    }

    func testAMessageApplesPushShowedIsNotShownAgain() async {
        let sync = make()
        sync.noteShown("aaaaaaaaaaaa")
        server.personal["messages"] = messages("aaaaaaaaaaaa")
        await sync.poll()
        XCTAssertTrue(notifier.posted.isEmpty)
    }

    func testARoomsScreenAndAnUnpairedAppAskNothing() async {
        let room = make(use: .room)
        let asked = await room.poll()
        XCTAssertEqual(asked, .notPersonal)
        let nobody = make(paired: false)
        let none = await nobody.poll()
        XCTAssertEqual(none, .notPersonal)
        XCTAssertTrue(server.calls.isEmpty)
    }

    func testAnAppTheAdminMadeARoomsScreenPutsItsNotificationsAway() async {
        let sync = make()
        server.personal = ["use": "room", "person": NSNull(), "public_url": NSNull()]
        let polled = await sync.poll()
        XCTAssertEqual(polled, .answered(posted: 0))
        XCTAssertEqual(notifier.cleared.count, 1)
        XCTAssertNil(notifier.cleared[0])
    }

    func testAServerThatIsAwayOrRefusesTheKeySaysSo() async {
        let sync = make()
        server.deadHosts = ["192.0.2.10"]
        let away = await sync.poll()
        XCTAssertEqual(away, .unreachable)
        server.deadHosts = []
        server.validToken = "another"
        let refused = await sync.poll()
        XCTAssertEqual(refused, .rejected)
    }

    func testSeenIsSentWithTheAppsKeyAndACsrfPairAndTheNotificationGoes() async {
        let sync = make()
        await sync.seen("0ba5b0906845")
        let call = server.calls(to: "/api/messages/0ba5b0906845/seen")[0]
        XCTAssertEqual(call.method, "POST")
        XCTAssertEqual(call.headers["X-Panel-Token"], "key-1")
        let nonce = call.headers["X-CSRF-Token"] ?? ""
        XCTAssertFalse(nonce.isEmpty)
        XCTAssertEqual(call.headers["Cookie"], "hadash_csrf=\(nonce)")
        XCTAssertEqual(notifier.cleared.last ?? nil, ["0ba5b0906845"])
        // Never a path made from a link's text.
        await sync.seen("../../admin")
        XCTAssertEqual(server.calls.count, 1)
    }

    func testTheApplePushTokenGoesToTheServerOnlyFromSomeonesOwnApp() async {
        let sync = make()
        let none = await sync.registerPush(environment: "development", bundleId: "app.homeframe.ios")
        XCTAssertFalse(none, "no token yet")
        sync.prefs.pushToken = String(repeating: "ab", count: 32)
        let sent = await sync.registerPush(environment: "development", bundleId: "app.homeframe.ios")
        XCTAssertTrue(sent)
        let body = server.calls(to: "/api/agent/personal/push")[0].body
        XCTAssertEqual(body["provider"] as? String, "apns")
        XCTAssertEqual(body["token"] as? String, String(repeating: "ab", count: 32))
        XCTAssertEqual(body["environment"] as? String, "development")
        XCTAssertEqual(body["topic"] as? String, "app.homeframe.ios")

        let room = make(use: .room)
        room.prefs.pushToken = String(repeating: "ab", count: 32)
        let asRoom = await room.registerPush(environment: "development", bundleId: "app.homeframe.ios")
        XCTAssertFalse(asRoom)
    }

    func testTheWidgetsAreToldWhereTheServerIsAndNeverTheKey() async throws {
        let sync = make()
        store.known = KnownServers(publicURL: "https://home.example.com", lastGood: lan)
        sync.publishLink()
        XCTAssertEqual(files.link, AppLink(personal: true, lan: lan, publicURL: "https://home.example.com",
                                           lastGood: lan))
        XCTAssertEqual(reloads, 1)
        sync.publishLink()
        XCTAssertEqual(reloads, 1, "nothing changed: the widgets are left alone")
        let data = try Data(contentsOf: XCTUnwrap(files.directory).appendingPathComponent("link.json"))
        XCTAssertFalse(String(decoding: data, as: UTF8.self).contains("key-1"))

        server.personal["next_event"] = ["title": "Dentist", "start_ms": 5_000]
        await sync.poll()
        XCTAssertEqual(files.snapshot.nextEvent?.title, "Dentist")
        XCTAssertEqual(files.link.person, "Sam")
        XCTAssertEqual(reloads, 2, "a new next event draws the widgets again")

        sync.chooseTile(TileChoice(entityId: "scene.goodnight", name: "Goodnight"))
        XCTAssertEqual(files.link.tileEntity, "scene.goodnight")
        XCTAssertEqual(files.link.tileName, "Goodnight")
    }

    func testARoomsScreenAndAnUnpairedAppHaveNoWidgetsAndKeepNothing() async {
        let sync = make()
        sync.publishLink()
        server.personal["next_event"] = ["title": "Dentist", "start_ms": 5_000]
        await sync.poll()
        store.use = .room
        sync.publishLink()
        XCTAssertEqual(files.link, AppLink())
        XCTAssertEqual(files.snapshot, WidgetSnapshot())

        store.use = .personal
        sync.prefs.notified = ["aaaaaaaaaaaa"]
        sync.prefs.askedNotify = true
        sync.chooseTile(TileChoice(entityId: "scene.goodnight", name: "Goodnight"))
        store.clear()
        sync.forgetIfUnpaired()
        XCTAssertEqual(files.link, AppLink())
        XCTAssertTrue(sync.prefs.notified.isEmpty)
        XCTAssertFalse(sync.prefs.askedNotify)
        XCTAssertEqual(sync.prefs.tileEntity, "")
    }

    func testTheControlsChoicesComeFromTheServer() async {
        let sync = make()
        let choices = await sync.tileChoices()
        XCTAssertEqual(choices, [TileChoice(entityId: "scene.goodnight", name: "Goodnight")])
        server.deadHosts = ["192.0.2.10"]
        let none = await sync.tileChoices()
        XCTAssertNil(none)
    }
}
