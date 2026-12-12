import Foundation
import UserNotifications

extension AlarmNotice {
    /// The category of a ring's notification: it carries Snooze and Dismiss.
    static let category = "hf.alarm"
    static let snoozeAction = "hf.alarm.snooze"
    static let dismissAction = "hf.alarm.dismiss"

    /// What a response to a notification asks for: the ring and whether to
    /// snooze it. Nil for a notification that is not a ring's, and for a
    /// plain tap, which only opens the app (the ring is picked up there).
    static func press(identifier: String, action: String,
                      userInfo: [AnyHashable: Any]) -> (ring: AlarmRing, snooze: Bool)? {
        guard identifier.hasPrefix(prefix), action == snoozeAction || action == dismissAction,
              let text = userInfo["ring"] as? String, let data = text.data(using: .utf8),
              let object = try? JSONSerialization.jsonObject(with: data) as? [String: Any],
              let ring = AlarmRing.from(object), identifier == AlarmNotice.identifier(ring)
        else { return nil }
        return (ring, action == snoozeAction)
    }
}

/// Whose a notification is. The app has one notification delegate
/// (`PersonalRuntime`), and it asks here: an alarm's notification belongs to
/// a room's screen, a message's to someone's own app.
enum NotificationRoute: Equatable {
    /// Snooze or Dismiss pressed on an alarm's notification.
    case alarm(AlarmRing, snooze: Bool)
    /// An alarm's notification tapped or cleared: the app picks the ring up itself.
    case alarmOpened
    case message(String)
    /// The household inbox's notification tapped: the item to decide.
    case inbox(String)
    case other

    static func of(identifier: String, action: String, userInfo: [AnyHashable: Any]) -> NotificationRoute {
        if let press = AlarmNotice.press(identifier: identifier, action: action, userInfo: userInfo) {
            return .alarm(press.ring, snooze: press.snooze)
        }
        if identifier.hasPrefix(AlarmNotice.prefix) { return .alarmOpened }
        if action != UNNotificationDismissActionIdentifier,
           let id = NotificationNames.messageId(userInfo: userInfo, identifier: identifier) {
            return .message(id)
        }
        if action == UNNotificationDefaultActionIdentifier,
           let item = InboxNames.itemId(userInfo: userInfo, identifier: identifier) {
            return .inbox(item)
        }
        return .other
    }

    /// With the app in front a message still shows as a banner; an alarm
    /// does not, because there the app (or its board) rings it properly.
    static func showsInFront(identifier: String) -> Bool { !identifier.hasPrefix(AlarmNotice.prefix) }
}

/// Snooze and Dismiss on an alarm's notification, for a device that is not
/// kept in front: pressed there, the alarm is answered without opening the
/// app (the server is told, a snooze waits as its own notification).
///
/// The category is registered with the app's other categories
/// (`SystemNotifier.registerCategories`), and the app's one notification
/// delegate (`PersonalRuntime`) hands an alarm's press to `handle`.
@MainActor
enum AlarmNotificationActions {
    private static weak var alarms: AlarmCenter?
    private static var waiting: [(AlarmRing, Bool)] = []

    /// The alarm notification's category, with its two buttons.
    nonisolated static var category: UNNotificationCategory {
        UNNotificationCategory(
            identifier: AlarmNotice.category,
            actions: [
                UNNotificationAction(identifier: AlarmNotice.snoozeAction, title: L10n.alarmActionSnooze, options: []),
                UNNotificationAction(identifier: AlarmNotice.dismissAction, title: L10n.alarmDismiss, options: []),
            ],
            intentIdentifiers: [], options: [])
    }

    /// The room's alarms, which a press is handed to; a press that came
    /// before there were any (the app was started by it) is handed over now.
    static func attach(_ center: AlarmCenter) {
        alarms = center
        let held = waiting
        waiting = []
        for (ring, snooze) in held { Task { await center.answered(ring, snooze: snooze) } }
    }

    /// A response to a notification. True when it was an alarm's Snooze or
    /// Dismiss: then `done` is called once the press is dealt with. False
    /// when it is somebody else's, and `done` is theirs to call.
    @discardableResult
    static func handle(identifier: String, action: String, userInfo: [AnyHashable: Any],
                       done: @escaping () -> Void) -> Bool {
        guard let press = AlarmNotice.press(identifier: identifier, action: action, userInfo: userInfo)
        else { return false }
        NSLog("HfAlarm: %@ pressed on the alarm's notification", press.snooze ? "snooze" : "dismiss")
        guard let alarms else {
            waiting.append(press)
            done()
            return true
        }
        Task {
            await alarms.answered(press.ring, snooze: press.snooze)
            done()
        }
        return true
    }
}
