import Foundation

/// The words of the personal app's notifications and their settings, by id,
/// with their US English (Localizable.xcstrings holds the same ids).
enum PersonalL10n {
    /// The notification question's heading, the settings switch, and a notification with no sender.
    static var notifyTitle: String {
        String(localized: "notify.title", defaultValue: "Messages for you")
    }
    /// The notification question: why, and what the app does to know.
    static var notifyWhy: String {
        String(localized: "notify.why", defaultValue: "When someone sends you a message in Homeframe and it comes to this device, it shows as a notification, even while the app is closed. The app asks your own Homeframe server when you open it and, when iOS allows, now and then in the background; nothing goes anywhere else.")
    }
    /// The notification question: yes.
    static var notifyAllow: String {
        String(localized: "notify.allow", defaultValue: "Allow notifications")
    }
    /// The notification question: no, for now.
    static var notifyLater: String {
        String(localized: "notify.later", defaultValue: "Not now")
    }
    /// A notification's title; %@ is who sent the message.
    static func notifyFrom(_ value: String) -> String {
        String(format: String(localized: "notify.from", defaultValue: "From %@"), value)
    }
    /// The button on a message's notification: seen, gone from every screen.
    static var notifyGotIt: String {
        String(localized: "notify.gotIt", defaultValue: "Got it")
    }
    /// Settings: the notifications section's heading.
    static var settingsNotifyTitle: String {
        String(localized: "settings.notify.title", defaultValue: "Notifications")
    }
    /// Settings: under the notifications section.
    static var settingsNotifyDetail: String {
        String(localized: "settings.notify.detail", defaultValue: "A message sent to you in Homeframe, when it comes to this device. The app asks your server when you open it and, when iOS allows, in the background, so a message can take a while to arrive.")
    }
    /// Settings: notifications were refused in iOS's own settings.
    static var settingsNotifyOff: String {
        String(localized: "settings.notify.off", defaultValue: "Notifications are off for Homeframe in this device’s Settings.")
    }
    /// Settings: the button that opens iOS's settings for the app.
    static var settingsNotifyOpen: String {
        String(localized: "settings.notify.open", defaultValue: "Open Settings")
    }
    /// Settings: the control section's heading.
    static var settingsControlTitle: String {
        String(localized: "settings.control.title", defaultValue: "Control Center button")
    }
    /// Settings: the row that names what the control runs, and the chooser's title.
    static var settingsControlRuns: String {
        String(localized: "settings.control.runs", defaultValue: "It runs")
    }
    /// Settings: no scene chosen for the control yet.
    static var settingsControlNone: String {
        String(localized: "settings.control.none", defaultValue: "Choose")
    }
    /// Settings: under the control section.
    static var settingsControlDetail: String {
        String(localized: "settings.control.detail", defaultValue: "On iOS 18 and later, add the Homeframe button to Control Center or the Lock Screen, then choose the scene or script it runs here (for example Goodnight). Never a lock, the garage or the alarm.")
    }
    /// Settings: the server has no scene or script to offer.
    static var settingsControlEmpty: String {
        String(localized: "settings.control.empty", defaultValue: "No scene or script to choose. Make one in Home Assistant first.")
    }
    /// Settings: the server did not answer with its scenes.
    static var settingsControlAway: String {
        String(localized: "settings.control.away", defaultValue: "Can’t reach your Homeframe server.")
    }
}
