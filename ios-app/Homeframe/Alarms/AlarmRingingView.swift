import SwiftUI

/// The words of the app's own alarm ring and its notification. The String
/// Catalog (Localizable.xcstrings) holds the same ids for translators.
extension L10n {
    /// The app's own alarm ring, and its notification, when the alarm has no label.
    static var alarmTitle: String {
        String(localized: "alarm.title", defaultValue: "Alarm")
    }
    /// The app's own alarm ring: ring again later; %lld is the minutes.
    static func alarmSnooze(_ minutes: Int) -> String {
        String(format: String(localized: "alarm.snooze", defaultValue: "Snooze %lld min"), minutes)
    }
    /// The app's own alarm ring: stop it.
    static var alarmDismiss: String {
        String(localized: "alarm.dismiss", defaultValue: "Dismiss")
    }
    /// An alarm's notification, shown when the app is not open in front.
    static var alarmNotificationBody: String {
        String(localized: "alarm.notification.body", defaultValue: "Open Homeframe to snooze or dismiss it.")
    }
}

/// The app's own ring, over the board: the time, the alarm's words, Snooze
/// and Dismiss. Shown only when the board cannot ring the alarm itself.
struct AlarmRingingView: View {
    @ObservedObject var alarms: AlarmCenter

    var body: some View {
        if let ring = alarms.current {
            ZStack {
                Theme.rest.ignoresSafeArea()
                VStack(spacing: 24) {
                    TimelineView(.periodic(from: .now, by: 1)) { context in
                        Text(context.date, format: .dateTime.hour().minute())
                            .font(.system(size: 120, weight: .light, design: .rounded))
                            .monospacedDigit()
                            .foregroundStyle(Theme.ink)
                            .minimumScaleFactor(0.4)
                            .lineLimit(1)
                    }
                    Text(AlarmNotice.title(ring))
                        .font(.title.weight(.semibold))
                        .foregroundStyle(Theme.ink)
                        .multilineTextAlignment(.center)
                        .accessibilityAddTraits(.isHeader)
                    HStack(spacing: 16) {
                        Button(L10n.alarmSnooze(ring.snoozeMinutes)) { alarms.snooze() }
                            .buttonStyle(QuietButtonStyle())
                        Button(L10n.alarmDismiss) { alarms.dismiss() }
                            .buttonStyle(PrimaryButtonStyle())
                    }
                    .padding(.top, 8)
                }
                .padding(Theme.margin)
            }
            .transition(.opacity)
        }
    }
}
