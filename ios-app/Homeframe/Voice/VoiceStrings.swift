import Foundation

/// The voice satellite's and the remote view's words (see `L10n`): the
/// String Catalog (Localizable.xcstrings) holds the same ids for translators.
extension L10n {
    /// The microphone button, for VoiceOver: start talking to the assistant.
    static var voiceTalk: String {
        String(localized: "voice.talk", defaultValue: "Talk to the assistant")
    }
    /// The microphone button during a run, for VoiceOver.
    static var voiceStop: String {
        String(localized: "voice.stop", defaultValue: "Stop the assistant")
    }
    /// The microphone button while a timer rings, for VoiceOver.
    static var voiceStopTimer: String {
        String(localized: "voice.stopTimer", defaultValue: "Stop the timer")
    }
    /// Under the microphone button: Home Assistant has not connected to this device.
    static var voiceHintNotConnected: String {
        String(localized: "voice.hint.notConnected",
               defaultValue: "The voice assistant is not connected. Add this device in Home Assistant, under ESPHome.")
    }
    /// Under the microphone button: iOS has not allowed the microphone.
    static var voiceHintNoMicrophone: String {
        String(localized: "voice.hint.noMicrophone",
               defaultValue: "Allow the microphone for Homeframe in this device’s Settings to talk to the assistant.")
    }
    /// Under the microphone button: a call or an alarm is using the sound.
    static var voiceHintBusy: String {
        String(localized: "voice.hint.busy", defaultValue: "Try again after the call or the alarm.")
    }
    /// Under the microphone button: Home Assistant's Mute Microphone switch is on.
    static var voiceHintMuted: String {
        String(localized: "voice.hint.muted",
               defaultValue: "The microphone is muted. Turn off Mute Microphone for this device in Home Assistant.")
    }
    /// On the board's voice pill: the assistant heard no words.
    static var voiceNoText: String {
        String(localized: "voice.noText", defaultValue: "Sorry, I didn’t catch that")
    }
    /// On the board's voice pill: the microphone would not open.
    static var voiceNoMicrophone: String {
        String(localized: "voice.noMicrophone", defaultValue: "The microphone is not available")
    }
    /// The notice at the top of the screen while an admin looks at it remotely.
    static var remoteViewWatched: String {
        String(localized: "remote.watched", defaultValue: "This screen is being viewed from the Homeframe admin")
    }
    /// A button on an alarm's notification: ring again later.
    static var alarmActionSnooze: String {
        String(localized: "alarm.action.snooze", defaultValue: "Snooze")
    }
}
