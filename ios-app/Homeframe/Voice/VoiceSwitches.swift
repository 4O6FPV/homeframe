import Foundation

/// The satellite's two switches in Home Assistant, as the Android tablet has
/// them (tv-app/tablet voice/VoiceSatellite.kt): same keys, object ids, names
/// and icons, so `switch.<name>_mute_microphone` and
/// `switch.<name>_enable_wake_sound` read the same on both apps. Each is kept
/// on the device, like the tablet's preferences.
enum VoiceSwitch: UInt32, CaseIterable {
    /// On: the microphone stays closed. A tap on the button says so, and
    /// nothing Home Assistant asks for (a follow-up question, an announcement
    /// that wants an answer) opens it.
    case muteMicrophone = 1
    /// Off: a run starts without the "go ahead" sound.
    case wakeSound = 2

    var objectId: String {
        switch self {
        case .muteMicrophone: return "mute_microphone"
        case .wakeSound: return "enable_wake_sound"
        }
    }

    var name: String {
        switch self {
        case .muteMicrophone: return "Mute Microphone"
        case .wakeSound: return "Enable Wake Sound"
        }
    }

    var icon: String {
        switch self {
        case .muteMicrophone: return "mdi:microphone-off"
        case .wakeSound: return "mdi:bullhorn"
        }
    }

    /// The tablet's defaults: the microphone open, the wake sound on.
    var initial: Bool { self == .wakeSound }

    var defaultsKey: String {
        switch self {
        case .muteMicrophone: return "hf.voice.micMuted"
        case .wakeSound: return "hf.voice.wakeSound"
        }
    }

    /// `ListEntitiesSwitchResponse`, in the "config" category as the tablet's.
    var entity: EspMessage {
        .listEntitiesSwitch(key: rawValue, objectId: objectId, name: name, icon: icon, category: 1)
    }

    func value(in defaults: UserDefaults) -> Bool {
        defaults.object(forKey: defaultsKey) as? Bool ?? initial
    }
}
