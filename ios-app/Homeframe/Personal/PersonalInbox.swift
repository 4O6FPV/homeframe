import Foundation

/// A message for this app's person, as `GET /api/agent/personal` lists it
/// (backend panels/personal.py `inbox`; Android `InboxMessage`).
struct InboxMessage: Equatable {
    var id: String
    var text: String
    var from: String
    var urgent: Bool

    static func parseAll(_ value: Any?) -> [InboxMessage] {
        ((value as? [Any]) ?? []).compactMap { row in
            guard let object = row as? [String: Any], let id = object["id"] as? String,
                  !id.isEmpty else { return nil }
            return InboxMessage(
                id: id, text: object["text"] as? String ?? "", from: object["from"] as? String ?? "",
                urgent: object["urgent"] as? Bool ?? false)
        }
    }
}

/// Which messages are news (Android `InboxPolicy`).
enum InboxPolicy {
    /// The most message ids remembered as already shown.
    static let remembered = 50

    /// The messages not notified yet, oldest first (so the newest ends on top).
    static func fresh(_ messages: [InboxMessage], notified: [String]) -> [InboxMessage] {
        messages.filter { !notified.contains($0.id) }.reversed()
    }

    /// What to remember after notifying: every id still live (so it is never
    /// shown twice), then the newest of the rest, capped. A message that left
    /// the inbox and came back is not news.
    static func remembered(_ messages: [InboxMessage], notified: [String]) -> [String] {
        var live: [String] = []
        for message in messages where !live.contains(message.id) { live.append(message.id) }
        return Array((live + notified.filter { !live.contains($0) }).prefix(remembered))
    }
}

/// What the app keeps about its notifications, in its defaults.
final class PersonalPrefs {
    private let defaults: UserDefaults

    private enum Key {
        static let notified = "hf.personal.notified"
        static let messagesOff = "hf.personal.messagesOff"
        static let asked = "hf.personal.notifyAsked"
        static let pushToken = "hf.personal.pushToken"
        static let tileEntity = "hf.personal.tileEntity"
        static let tileName = "hf.personal.tileName"
        static let inboxNotified = "hf.personal.inboxNotified"
        static let quickChoices = "hf.personal.quickChoices"
        static let quickKind = "hf.personal.quickKind"
        static let quickCalendar = "hf.personal.quickCalendar"
        static let quickList = "hf.personal.quickList"
        static let quickTaskList = "hf.personal.quickTaskList"
    }

    init(defaults: UserDefaults = .standard) { self.defaults = defaults }

    /// The messages already shown as a notification, newest first.
    var notified: [String] {
        get { defaults.stringArray(forKey: Key.notified) ?? [] }
        set { defaults.set(newValue, forKey: Key.notified) }
    }

    /// "Messages for you" in the app's settings; on unless switched off.
    var notifyMessages: Bool {
        get { !defaults.bool(forKey: Key.messagesOff) }
        set { defaults.set(!newValue, forKey: Key.messagesOff) }
    }

    /// The app's own question about notifications was answered, either way.
    var askedNotify: Bool {
        get { defaults.bool(forKey: Key.asked) }
        set { defaults.set(newValue, forKey: Key.asked) }
    }

    /// The device's Apple Push Notification token, as hex; "" for none.
    var pushToken: String {
        get { defaults.string(forKey: Key.pushToken) ?? "" }
        set { defaults.set(newValue, forKey: Key.pushToken) }
    }

    /// The scene or script the control runs.
    var tileEntity: String {
        get { defaults.string(forKey: Key.tileEntity) ?? "" }
        set { defaults.set(newValue, forKey: Key.tileEntity) }
    }

    var tileName: String {
        get { defaults.string(forKey: Key.tileName) ?? "" }
        set { defaults.set(newValue, forKey: Key.tileName) }
    }

    /// The inbox items already notified, as "id=count" (`InboxNotifyPolicy`).
    var inboxNotified: [String] {
        get { defaults.stringArray(forKey: Key.inboxNotified) ?? [] }
        set { defaults.set(newValue, forKey: Key.inboxNotified) }
    }

    /// What quick add offers, as the server last said it (JSON); nil before it has.
    var quickChoices: [String: Any]? {
        get {
            defaults.data(forKey: Key.quickChoices)
                .flatMap { try? JSONSerialization.jsonObject(with: $0) } as? [String: Any]
        }
        set {
            defaults.set(newValue.flatMap { try? JSONSerialization.data(withJSONObject: $0) }, forKey: Key.quickChoices)
        }
    }

    /// What quick add was last used for, and where it went: next time's start.
    var quickKind: String {
        get { defaults.string(forKey: Key.quickKind) ?? "" }
        set { defaults.set(newValue, forKey: Key.quickKind) }
    }

    var quickCalendar: String {
        get { defaults.string(forKey: Key.quickCalendar) ?? "" }
        set { defaults.set(newValue, forKey: Key.quickCalendar) }
    }

    var quickList: String {
        get { defaults.string(forKey: Key.quickList) ?? "" }
        set { defaults.set(newValue, forKey: Key.quickList) }
    }

    var quickTaskList: String {
        get { defaults.string(forKey: Key.quickTaskList) ?? "" }
        set { defaults.set(newValue, forKey: Key.quickTaskList) }
    }

    /// Unpaired: nothing of the last pairing's is kept.
    func forget() {
        for key in [Key.notified, Key.asked, Key.tileEntity, Key.tileName, Key.inboxNotified,
                    Key.quickChoices, Key.quickKind, Key.quickCalendar, Key.quickList, Key.quickTaskList] {
            defaults.removeObject(forKey: key)
        }
    }
}
