#if DEBUG
import Foundation

/// Debug builds only: the simulator's tools cannot tap a button, so the
/// app's own alarm ring also takes its Snooze and Dismiss as Darwin
/// notifications:
///
///     xcrun simctl spawn booted notifyutil -p app.homeframe.debug.alarm.snooze
///     xcrun simctl spawn booted notifyutil -p app.homeframe.debug.alarm.dismiss
///
/// Nothing of this is in a release build.
@MainActor
enum DebugHooks {
    private static weak var alarms: AlarmCenter?
    private static var listening = false

    static func attach(_ center: AlarmCenter) {
        alarms = center
        guard !listening else { return }
        listening = true
        let darwin = CFNotificationCenterGetDarwinNotifyCenter()
        for name in ["app.homeframe.debug.alarm.snooze", "app.homeframe.debug.alarm.dismiss"] {
            CFNotificationCenterAddObserver(darwin, nil, { _, _, name, _, _ in
                let snooze = (name?.rawValue as String?)?.hasSuffix("snooze") == true
                Task { @MainActor in
                    if snooze { DebugHooks.alarms?.snooze() } else { DebugHooks.alarms?.dismiss() }
                }
            }, name as CFString, nil, .deliverImmediately)
        }
    }
}
#endif
