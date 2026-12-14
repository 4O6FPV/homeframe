import Foundation

/// What plays what Home Assistant sends the media player; the app's is a
/// `VoicePlayer` of its own (VoiceAudio.swift), the tests' records.
@MainActor
protocol MediaSpeaker: AnyObject {
    /// Play this address; `done` once, true when it played to its end.
    func play(_ url: String, done: @escaping @MainActor (Bool) -> Void)
    func pause(_ on: Bool)
    /// Stop it; its `done` is not called.
    func stop()
    /// 0...1: the media player's volume, under the device's own.
    var gain: Float { get set }
}

/// The screen as a media player for Home Assistant: the voice satellite's
/// `media_player` entity, as the Android tablet's (tv-app/tablet
/// voice/Entities.kt `MediaPlayerEntity`): play an address, pause, resume,
/// stop, volume and mute.
///
/// One thing is different on an iPhone or iPad, and plainly so: **its volume
/// is the app's own**, a share of the device's volume. An app cannot read or
/// set the device's volume (only the person's buttons can), so Home
/// Assistant's slider and mute move this app's sound, and the device's own
/// volume stays where its buttons left it. The tablet's slider is the
/// tablet's media stream itself.
///
/// The level applies to what Home Assistant plays here and to the
/// assistant's replies and announcements (`onGain`): the same sounds the
/// tablet's media stream carries. The app's alarms, a call and the sleep
/// sound keep their own levels.
@MainActor
final class VoiceMediaPlayer {
    /// The entity, as the tablet has it.
    static let key: UInt32 = 0
    static let objectId = "media_player"
    static let name = "Media Player"
    /// Volume up and down move by this much.
    static let step: Float = 0.1
    /// Under a voice run (listening, thinking, replying): this much of the level
    /// (SpeakerFocus.kt `DUCKED`).
    static let ducked: Float = 0.2

    private let speaker: MediaSpeaker
    private let defaults: UserDefaults
    /// What goes to Home Assistant; set by the satellite.
    var send: (EspMessage) -> Void = { _ in }
    /// The level now (0...1, the mute and the volume, not the duck): for
    /// the replies and announcements, which play through the satellite's own player.
    var onGain: (Float) -> Void = { _ in }
    /// A call or the app's own alarm ring has the sound: nothing starts.
    var blocked: () -> Bool = { false }
    /// Home Assistant asked for its states: every change is sent from then.
    private(set) var subscribed = false

    private(set) var state = EspMediaState.idle
    private var playId = 0
    private var ducking = false

    init(speaker: MediaSpeaker, defaults: UserDefaults = .standard) {
        self.speaker = speaker
        self.defaults = defaults
    }

    /// 0...1, kept across restarts (a fresh install plays at full, under the device's volume).
    private(set) var volume: Float {
        get { defaults.object(forKey: "hf.media.volume") == nil ? 1 : min(max(defaults.float(forKey: "hf.media.volume"), 0), 1) }
        set { defaults.set(min(max(newValue, 0), 1), forKey: "hf.media.volume") }
    }

    private(set) var muted: Bool {
        get { defaults.bool(forKey: "hf.media.muted") }
        set { defaults.set(newValue, forKey: "hf.media.muted") }
    }

    /// The level Home Assistant set: the volume, or nothing when muted.
    var level: Float { muted ? 0 : volume }

    /// Playing or announcing (paused is not).
    var sounding: Bool { state == EspMediaState.playing || state == EspMediaState.announcing }

    var entity: EspMessage {
        .listEntitiesMediaPlayer(key: Self.key, objectId: Self.objectId, name: Self.name, supportsPause: true)
    }

    var stateMessage: EspMessage {
        .mediaPlayerState(key: Self.key, state: state, volume: volume, muted: muted)
    }

    /// Home Assistant subscribed to states (true) or went away (false).
    func subscribe(_ on: Bool) {
        subscribed = on
        if on { send(stateMessage) }
    }

    func handle(_ request: EspMediaCommandRequest) {
        guard request.key == Self.key else { return }
        if let url = request.url {
            play(url, announcement: request.announcement)
        } else if let command = request.command {
            switch command {
            case EspMediaCommand.play: resume()
            case EspMediaCommand.pause: pause()
            case EspMediaCommand.toggle: state == EspMediaState.paused ? resume() : pause()
            case EspMediaCommand.stop: stop()
            case EspMediaCommand.mute: setMuted(true)
            case EspMediaCommand.unmute: setMuted(false)
            case EspMediaCommand.volumeUp: setVolume(volume + Self.step)
            case EspMediaCommand.volumeDown: setVolume(volume - Self.step)
            default: break
            }
        } else if let volume = request.volume {
            setVolume(volume)
        }
    }

    private func play(_ url: String, announcement: Bool) {
        speaker.stop()
        playId += 1
        guard !blocked() else {
            NSLog("HfMedia: a call or an alarm has the sound; not played")
            return set(EspMediaState.idle)
        }
        let id = playId
        applyGain()
        set(announcement ? EspMediaState.announcing : EspMediaState.playing)
        speaker.play(url) { [weak self] played in
            guard let self, self.playId == id else { return }
            if !played { NSLog("HfMedia: it would not play") }
            self.set(EspMediaState.idle)
        }
    }

    private func pause() {
        guard sounding else { return }
        speaker.pause(true)
        set(EspMediaState.paused)
    }

    private func resume() {
        guard state == EspMediaState.paused, !blocked() else { return }
        speaker.pause(false)
        set(EspMediaState.playing)
    }

    /// Stopped: by Home Assistant, a call, the app's alarm, or the satellite going.
    func stop() {
        guard state != EspMediaState.idle else { return }
        playId += 1
        speaker.stop()
        set(EspMediaState.idle)
    }

    private func setVolume(_ value: Float) {
        let next = min(max((value * 100).rounded() / 100, 0), 1)
        volume = next
        applyGain()
        sendState()
    }

    private func setMuted(_ on: Bool) {
        muted = on
        applyGain()
        sendState()
    }

    /// A voice run is on (listening, thinking, replying): what plays here dips.
    func duck(_ on: Bool) {
        guard on != ducking else { return }
        ducking = on
        applyGain()
    }

    private func applyGain() {
        speaker.gain = level * (ducking ? Self.ducked : 1)
        onGain(level)
    }

    private func set(_ next: UInt32) {
        guard next != state else { return }
        state = next
        sendState()
    }

    private func sendState() {
        if subscribed { send(stateMessage) }
    }
}
