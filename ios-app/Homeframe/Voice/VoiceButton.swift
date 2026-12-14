import SwiftUI

/// The microphone button of a room's screen that is a voice satellite: in
/// the bottom corner on the trailing side, over the board. A tap starts a
/// run ("go ahead", then speak); a tap during one ends it; a tap while a
/// timer rings stops the ringing. The board's own edge light and pill show
/// what the assistant hears and says (frontend runtime/voice-indicator.js).
struct VoiceButton: View {
    @ObservedObject var voice: VoiceSatellite

    var body: some View {
        if voice.offered {
            VStack(alignment: .trailing, spacing: 8) {
                Spacer(minLength: 0)
                if let hint = voice.hint {
                    Text(Self.words(hint))
                        .font(.footnote.weight(.semibold))
                        .foregroundColor(.white)
                        .multilineTextAlignment(.trailing)
                        .padding(.horizontal, 12)
                        .padding(.vertical, 8)
                        .background(RoundedRectangle(cornerRadius: 12).fill(Color.black.opacity(0.8)))
                        .frame(maxWidth: 280, alignment: .trailing)
                        .transition(.opacity)
                }
                Button(action: { voice.talk() }) {
                    Image(systemName: symbol)
                        .font(.system(size: 22, weight: .semibold))
                        .foregroundColor(.white)
                        .frame(width: 56, height: 56)
                        .background(Circle().fill(fill))
                        .overlay(Circle().stroke(Color.white.opacity(active ? 0.9 : 0.25), lineWidth: active ? 2 : 1))
                        // Quiet at rest: it sits over the board all day.
                        .opacity(active ? 1 : (voice.connected ? 0.55 : 0.3))
                }
                .buttonStyle(.plain)
                .accessibilityLabel(label)
            }
            .frame(maxWidth: .infinity, maxHeight: .infinity, alignment: .bottomTrailing)
            .padding(16)
            .animation(.easeInOut(duration: 0.2), value: voice.state)
            .animation(.easeInOut(duration: 0.2), value: voice.hint)
        }
    }

    private var active: Bool { voice.state != .idle || voice.ringing }

    private var symbol: String {
        if voice.ringing { return "bell.slash.fill" }
        switch voice.state {
        case .idle, .error: return voice.connected ? "mic.fill" : "mic.slash.fill"
        case .listening: return "waveform"
        case .thinking, .replying: return "stop.fill"
        }
    }

    private var fill: Color {
        if voice.ringing { return Color(red: 0.80, green: 0.45, blue: 0.10) }
        switch voice.state {
        case .listening: return Color(red: 0.10, green: 0.45, blue: 0.85)
        case .thinking, .replying: return Color(red: 0.25, green: 0.30, blue: 0.40)
        case .idle, .error: return Color.black.opacity(0.6)
        }
    }

    private var label: String {
        if voice.ringing { return L10n.voiceStopTimer }
        return voice.state == .idle || voice.state == .error ? L10n.voiceTalk : L10n.voiceStop
    }

    static func words(_ hint: VoiceHint) -> String {
        switch hint {
        case .notConnected: return L10n.voiceHintNotConnected
        case .noMicrophone: return L10n.voiceHintNoMicrophone
        case .busy: return L10n.voiceHintBusy
        case .muted: return L10n.voiceHintMuted
        }
    }
}

#if DEBUG
/// Debug builds only: the simulator's tools cannot tap a button, so the
/// microphone button is also pressed with a Darwin notification:
///
///     xcrun simctl spawn booted notifyutil -p app.homeframe.debug.voice.talk
///
/// Nothing of this is in a release build.
@MainActor
enum VoiceDebugHooks {
    private static weak var voice: VoiceSatellite?
    private static var listening = false

    static func attach(_ satellite: VoiceSatellite) {
        voice = satellite
        guard !listening else { return }
        listening = true
        CFNotificationCenterAddObserver(CFNotificationCenterGetDarwinNotifyCenter(), nil, { _, _, _, _, _ in
            Task { @MainActor in VoiceDebugHooks.voice?.talk() }
        }, "app.homeframe.debug.voice.talk" as CFString, nil, .deliverImmediately)
    }
}
#endif
