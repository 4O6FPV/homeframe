import Foundation
import UserNotifications

/// Whether the app may notify.
enum NotifyPermission: Equatable {
    case notAsked
    case allowed
    case denied
}

/// A notification the app posts itself.
struct LocalNote: Equatable {
    /// The message's id: one notification per message, however often it is posted.
    var messageId: String
    var title: String
    var body: String
}

/// A notification that is not a message's: the household inbox has something
/// to decide, or something added with no connection was refused later.
struct PlainNote: Equatable {
    var identifier: String
    var title: String
    var body: String
    var thread: String
    /// What a tap needs to know.
    var info: [String: String] = [:]
}

/// The phone's notifications. The app's is `UNUserNotificationCenter`
/// (`SystemNotifier`); the tests' records what was asked.
protocol Notifying: AnyObject {
    func permission() async -> NotifyPermission
    /// The system's own question; true when allowed.
    func request() async -> Bool
    func post(_ note: LocalNote) async
    func show(_ note: PlainNote) async
    /// Take the app's message notifications off the phone: those named, or all of them.
    func clear(messageIds: [String]?)
    /// Take these notifications off the phone, by their identifiers.
    func clear(identifiers: [String])
}

/// What the app's notifications are called, the same for one it posts itself
/// and one the server sends through Apple (backend messages/apns.py).
enum NotificationNames {
    /// The category of a message: it has the **Got it** button.
    static let messageCategory = "HOMEFRAME_MESSAGE"
    static let gotItAction = "HOMEFRAME_GOT_IT"
    /// All of a house's messages gather under one heading.
    static let thread = "homeframe-messages"
    /// The key of the message's id in a notification's `userInfo`.
    static let messageKey = "homeframe_message"
    private static let prefix = "homeframe-msg-"

    /// The notification's identifier (and the server's `apns-collapse-id`).
    static func identifier(_ messageId: String) -> String { prefix + messageId }

    /// The message a notification is about, from what it carries.
    static func messageId(userInfo: [AnyHashable: Any], identifier: String) -> String? {
        if let id = userInfo[messageKey] as? String, MessageLink.isId(id) { return id }
        guard identifier.hasPrefix(prefix) else { return nil }
        let id = String(identifier.dropFirst(prefix.count))
        return MessageLink.isId(id) ? id : nil
    }
}

final class SystemNotifier: Notifying {
    private var center: UNUserNotificationCenter { .current() }

    /// The app's categories and their buttons, said once at launch: a
    /// message's, and a room's alarm's (Snooze and Dismiss).
    func registerCategories() {
        let gotIt = UNNotificationAction(
            identifier: NotificationNames.gotItAction, title: PersonalL10n.notifyGotIt, options: [])
        center.setNotificationCategories([
            UNNotificationCategory(
                identifier: NotificationNames.messageCategory, actions: [gotIt], intentIdentifiers: [],
                options: []),
            AlarmNotificationActions.category,
        ])
    }

    func permission() async -> NotifyPermission {
        switch await center.notificationSettings().authorizationStatus {
        case .notDetermined: return .notAsked
        case .denied: return .denied
        default: return .allowed
        }
    }

    func request() async -> Bool {
        (try? await center.requestAuthorization(options: [.alert, .sound, .badge])) ?? false
    }

    func post(_ note: LocalNote) async {
        let content = UNMutableNotificationContent()
        content.title = note.title
        content.body = note.body
        content.sound = .default
        content.categoryIdentifier = NotificationNames.messageCategory
        content.threadIdentifier = NotificationNames.thread
        content.userInfo = [NotificationNames.messageKey: note.messageId]
        try? await center.add(UNNotificationRequest(
            identifier: NotificationNames.identifier(note.messageId), content: content, trigger: nil))
    }

    func show(_ note: PlainNote) async {
        let content = UNMutableNotificationContent()
        content.title = note.title
        content.body = note.body
        content.sound = .default
        content.threadIdentifier = note.thread
        content.userInfo = note.info
        try? await center.add(UNNotificationRequest(identifier: note.identifier, content: content, trigger: nil))
    }

    func clear(identifiers: [String]) {
        center.removeDeliveredNotifications(withIdentifiers: identifiers)
    }

    func clear(messageIds: [String]?) {
        if let messageIds {
            center.removeDeliveredNotifications(
                withIdentifiers: messageIds.map(NotificationNames.identifier))
            return
        }
        let center = center
        center.getDeliveredNotifications { delivered in
            let ours = delivered.map(\.request).filter {
                NotificationNames.messageId(
                    userInfo: $0.content.userInfo, identifier: $0.identifier) != nil
            }
            center.removeDeliveredNotifications(withIdentifiers: ours.map(\.identifier))
        }
    }
}
