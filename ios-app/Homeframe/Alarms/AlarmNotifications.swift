import Foundation
import UserNotifications

/// What a ring's notification says and when; pure, for the tests.
enum AlarmNotice {
    static let prefix = "hf.alarm."
    /// iOS plays at most 30 seconds of a notification's own sound. This is
    /// the app's tone, for a ring whose own sound it has no readable copy of
    /// (AlarmNoticeSound.swift makes the others).
    static let soundName = "homeframe-alarm.wav"
    static let soundSeconds = 29

    static func identifier(_ ring: AlarmRing) -> String { prefix + ring.key }

    /// The alarm's own words, or "Alarm".
    static func title(_ ring: AlarmRing) -> String {
        let label = ring.label.trimmingCharacters(in: .whitespacesAndNewlines)
        return label.isEmpty ? L10n.alarmTitle : label
    }

    /// The ring's moment on the device's own calendar, to the second.
    static func when(_ ring: AlarmRing, calendar: Calendar = .current) -> DateComponents {
        calendar.dateComponents([.year, .month, .day, .hour, .minute, .second],
                                from: Date(timeIntervalSince1970: Double(ring.at) / 1000))
    }

    /// What a waiting notification was made from: the ring's text, and the
    /// sound file it plays when it has one of its own.
    static func mark(_ ring: AlarmRing, soundFile: String = "") -> String {
        soundFile.isEmpty ? Wire.text(ring.json) : Wire.text(ring.json) + "\n" + soundFile
    }

    /// The same, read back from a waiting notification.
    static func mark(userInfo: [AnyHashable: Any]) -> String {
        let ring = userInfo["ring"] as? String ?? ""
        let file = userInfo["sound_file"] as? String ?? ""
        return file.isEmpty ? ring : ring + "\n" + file
    }

    /// Which waiting notifications to take out and which rings to add, from
    /// what waits now (identifier → its `mark`). `soundFile` names the file a
    /// ring's notification plays ("" for none of its own).
    static func diff(pending: [String: String], wanted: [AlarmRing],
                     soundFile: (AlarmRing) -> String = { _ in "" }) -> (remove: [String], add: [AlarmRing]) {
        let keep = Dictionary(wanted.map { (identifier($0), $0) }, uniquingKeysWith: { first, _ in first })
        let remove = pending.keys.filter { $0.hasPrefix(prefix) && keep[$0] == nil }.sorted()
        // A ring whose label or sound changed is set again, and one whose
        // sound's file is there now and was not (an upload fetched since).
        let add = wanted.filter { pending[identifier($0)] != mark($0, soundFile: soundFile($0)) }
        return (remove, add)
    }
}

/// The rings ahead, as local notifications: what an iPhone or iPad has for an
/// alarm when the app is not in front. iOS shows it and plays the alarm's own
/// sound once (up to 30 seconds, AlarmNoticeSound.swift); it cannot ring on and on, and it is silent when the
/// device is muted or in a Focus that hides it. Opening the app rings it
/// properly.
///
/// Self-contained on purpose: it sets no delegate on the notification center
/// and touches only requests whose identifier starts with `hf.alarm.`.
@MainActor
final class AlarmNotifications: AlarmNotifying {
    private let center = UNUserNotificationCenter.current()
    private let sounds: AlarmNoticeSounds
    private var asked = false
    private var soundWritten = false

    /// `sounds`: the app's copies of the server's sound files, when it keeps any.
    init(sounds: AlarmSounds? = nil) {
        self.sounds = AlarmNoticeSounds.forApp(sounds: sounds)
    }

    /// Launch argument `-hf.debug.quietPermissions YES` (debug builds): never
    /// put up a permission question, for runs nobody is there to answer.
    nonisolated static var quiet: Bool {
        #if DEBUG
        return UserDefaults.standard.bool(forKey: "hf.debug.quietPermissions")
        #else
        return false
        #endif
    }

    func replace(with rings: [AlarmRing]) {
        let center = center
        let tone = notificationSound()
        let sounds = sounds
        // The question first: iOS refuses a notification added before its answer.
        allowed(asking: !rings.isEmpty) {
          // Each ring's own sound as a file iOS plays for a notification
          // (made once, off the main thread); the tone for one it cannot read.
          let wanted = Set(rings.map(\.sound))
          var files: [String: String] = [:]
          for sound in wanted { files[sound] = sounds.name(for: sound) }
          sounds.prune(keeping: wanted)
          let own = files
          center.getPendingNotificationRequests { requests in
            var pending: [String: String] = [:]
            for request in requests where request.identifier.hasPrefix(AlarmNotice.prefix) {
                pending[request.identifier] = AlarmNotice.mark(userInfo: request.content.userInfo)
            }
            let (remove, add) = AlarmNotice.diff(pending: pending, wanted: rings) { own[$0.sound] ?? "" }
            if !remove.isEmpty { center.removePendingNotificationRequests(withIdentifiers: remove) }
            for ring in add {
                let content = UNMutableNotificationContent()
                content.title = AlarmNotice.title(ring)
                content.body = L10n.alarmNotificationBody
                var info = ["ring": Wire.text(ring.json)]
                if let file = own[ring.sound] {
                    content.sound = UNNotificationSound(named: UNNotificationSoundName(file))
                    info["sound_file"] = file
                } else {
                    content.sound = tone
                }
                content.userInfo = info
                content.threadIdentifier = "hf.alarm"
                // Snooze and Dismiss on the notification itself (AlarmNotificationActions.swift).
                content.categoryIdentifier = AlarmNotice.category
                let trigger = UNCalendarNotificationTrigger(
                    dateMatching: AlarmNotice.when(ring), repeats: false)
                center.add(UNNotificationRequest(
                    identifier: AlarmNotice.identifier(ring), content: content, trigger: trigger))
            }
            #if DEBUG
            // What iOS really holds, asked after the adds: it refuses them without permission.
            if !remove.isEmpty || !add.isEmpty {
                DispatchQueue.main.asyncAfter(deadline: .now() + 1) {
                    center.getPendingNotificationRequests { now in
                        let ours = now.filter { $0.identifier.hasPrefix(AlarmNotice.prefix) }
                        NSLog("HfAlarm: %d of %d ring(s) wait as notifications", ours.count, rings.count)
                    }
                }
            }
            #endif
          }
        }
    }

    func remove(key: String) {
        let id = AlarmNotice.prefix + key
        center.removePendingNotificationRequests(withIdentifiers: [id])
        center.removeDeliveredNotifications(withIdentifiers: [id])
    }

    func removeDelivered() {
        let center = center
        center.getDeliveredNotifications { shown in
            let ours = shown.map(\.request.identifier).filter { $0.hasPrefix(AlarmNotice.prefix) }
            guard !ours.isEmpty else { return }
            NSLog("HfAlarm: iOS showed %d alarm notification(s) while the app was not in front", ours.count)
            center.removeDeliveredNotifications(withIdentifiers: ours)
        }
    }

    func removeAll() {
        let center = center
        center.getPendingNotificationRequests { requests in
            center.removePendingNotificationRequests(
                withIdentifiers: requests.map(\.identifier).filter { $0.hasPrefix(AlarmNotice.prefix) })
        }
        center.getDeliveredNotifications { shown in
            center.removeDeliveredNotifications(
                withIdentifiers: shown.map(\.request.identifier).filter { $0.hasPrefix(AlarmNotice.prefix) })
        }
    }

    /// Runs `then` once iOS's answer is known. The question is asked once,
    /// and only when this screen has an alarm to ring: a screen with no
    /// alarms never needs the answer.
    private func allowed(asking: Bool, then: @escaping @Sendable () -> Void) {
        var quiet = Self.quiet
        var options: UNAuthorizationOptions = [.alert, .sound]
        #if DEBUG
        // `-hf.debug.provisionalNotifications YES`: iOS's no-question, delivered-quietly
        // permission, so a simulator nobody can tap in still holds the notifications.
        if UserDefaults.standard.bool(forKey: "hf.debug.provisionalNotifications") {
            quiet = false
            options.insert(.provisional)
        }
        #endif
        // Never on the main thread: `then` may write a sound's file.
        let later: @Sendable () -> Void = { DispatchQueue.global(qos: .utility).async(execute: then) }
        guard asking, !asked, !quiet else { return later() }
        asked = true
        let center = center
        center.getNotificationSettings { settings in
            guard settings.authorizationStatus == .notDetermined else { return later() }
            center.requestAuthorization(options: options) { _, _ in later() }
        }
    }

    /// The app's own tone as the notification's sound: iOS looks for it in
    /// the app's Library/Sounds. The default sound when it cannot be written.
    private func notificationSound() -> UNNotificationSound {
        let library = FileManager.default.urls(for: .libraryDirectory, in: .userDomainMask)[0]
        let folder = library.appendingPathComponent("Sounds", isDirectory: true)
        let file = folder.appendingPathComponent(AlarmNotice.soundName)
        if !soundWritten && !FileManager.default.fileExists(atPath: file.path) {
            try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
            try? AlarmTone.wav(seconds: AlarmNotice.soundSeconds).write(to: file, options: .atomic)
        }
        soundWritten = true
        guard FileManager.default.fileExists(atPath: file.path) else { return .default }
        return UNNotificationSound(named: UNNotificationSoundName(AlarmNotice.soundName))
    }
}
