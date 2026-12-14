import Foundation

/// This end's view of one intercom call, as the `intercom` directive carries
/// it (backend intercom/calls.py `view`; docs/INTERCOM.md, "Wire"). The board
/// draws the call from the same view; the app does the sound.
struct IntercomCall: Equatable {
    var id: String
    /// `ringing`, `live`, `recording`, `sending`, `waiting`, `ended`.
    var state: String
    /// `caller` or `callee`.
    var role = ""
    /// `live`, `walkie` (a spoken message to a room's speaker) or `doorbell`.
    var mode = ""
    /// Who does this end's sound: `native` (the app) or `browser` (its page).
    var audio = "native"
    /// Once ended: why.
    var reason: String?
    /// The other room's answer to a message, as text, to be spoken here.
    var reply: String?
    /// This end's camera in the call (`video`, #242): nil with none.
    var video: CallVideo?

    static func from(_ o: [String: Any]) -> IntercomCall? {
        guard let id = o["id"] as? String, !id.isEmpty, id.count <= 128,
              let state = o["state"] as? String else { return nil }
        let reply = (o["reply"] as? String)?.trimmingCharacters(in: .whitespacesAndNewlines)
        return IntercomCall(
            id: id, state: state, role: o["role"] as? String ?? "", mode: o["mode"] as? String ?? "",
            audio: o["audio"] as? String ?? "native", reason: o["reason"] as? String,
            reply: (reply ?? "").isEmpty ? nil : String(reply!.prefix(500)),
            video: (o["video"] as? [String: Any]).map(CallVideo.from))
    }
}

/// `video` in a call's view (backend intercom/calls.py `view`): whether this
/// end shows its camera (`send`), whether the app does it (`native`: a
/// tablet's or an iPhone's, whose page is given no camera), and whether the
/// person here turned it off in this call (`off`).
struct CallVideo: Equatable {
    var send = false
    var native = false
    var off = false

    static func from(_ o: [String: Any]) -> CallVideo {
        CallVideo(send: Wire.bool(o["send"]) ?? false, native: Wire.bool(o["native"]) ?? false,
                  off: Wire.bool(o["off"]) ?? false)
    }
}

/// What a directive means for the sound, given what runs now (Intercom.kt
/// `IntercomPlan`). Pure, for the tests.
enum IntercomPlan {
    enum Step: Equatable { case startLive, startRecording, sendRecording, stop }

    static func step(_ call: IntercomCall, liveId: String?, recordingId: String?) -> Step? {
        let caller = call.role == "caller"
        let walkie = call.mode == "walkie"
        // The server says who does the sound. Where it is the page (never an
        // app today), the app opens no microphone beside the page's.
        let ours = call.audio != "browser"
        switch call.state {
        case "live" where !walkie && ours:
            return liveId == call.id ? nil : .startLive
        case "recording" where walkie && caller && ours:
            return recordingId == call.id ? nil : .startRecording
        case "sending" where walkie && caller && ours:
            return recordingId == call.id ? .sendRecording : nil
        case "ended":
            return .stop
        default:
            // Ringing, waiting for a reply: nothing to do with the sound.
            return nil
        }
    }

    /// The reply to speak when a call ends: the caller's, once a call.
    static func replyToSpeak(_ call: IntercomCall, spokenFor: String?) -> String? {
        guard call.state == "ended", call.role == "caller", spokenFor != call.id else { return nil }
        return call.reply
    }
}

/// The call's sound on the wire: 16 kHz mono PCM16 in frames of 20 ms.
enum IntercomWire {
    static let rate = 16_000
    /// 20 ms of 16 kHz mono PCM16.
    static let frameBytes = rate / 50 * 2
    /// A message is at most 20 seconds.
    static let maxMessageBytes = rate * 2 * 20

    private static func encoded(_ id: String) -> String {
        var allowed = CharacterSet.alphanumerics
        allowed.insert(charactersIn: "-._~")
        return id.addingPercentEncoding(withAllowedCharacters: allowed) ?? ""
    }

    /// One call's audio socket (`WS /api/intercom/ws?call=<id>`).
    static func socket(server: String, call: String) -> URL? {
        let agent = Urls.websocket(server: server)
        guard agent.hasSuffix("/api/agent/ws") else { return nil }
        return URL(string: agent.dropLast("/api/agent/ws".count) + "/api/intercom/ws?call=" + encoded(call))
    }

    /// The call's picture socket, this end sending only (`WS /api/intercom/video?call=<id>&send=1`).
    static func video(server: String, call: String) -> URL? {
        let agent = Urls.websocket(server: server)
        guard agent.hasSuffix("/api/agent/ws") else { return nil }
        return URL(string: agent.dropLast("/api/agent/ws".count) + "/api/intercom/video?call=" + encoded(call) + "&send=1")
    }

    /// Where a message goes as a WAV (`POST /api/intercom/calls/<id>/clip`).
    static func clip(server: String, call: String) -> URL? {
        var base = server
        while base.hasSuffix("/") { base.removeLast() }
        return URL(string: "\(base)/api/intercom/calls/\(encoded(call))/clip")
    }
}

/// Cuts a stream of PCM into the wire's frames; what does not fill a frame
/// waits for the next push.
struct PcmFramer {
    var frameBytes = IntercomWire.frameBytes
    private var rest = Data()

    mutating func push(_ pcm: Data) -> [Data] {
        rest.append(pcm)
        var frames: [Data] = []
        while rest.count >= frameBytes {
            frames.append(Data(rest.prefix(frameBytes)))
            rest = Data(rest.dropFirst(frameBytes))
        }
        return frames
    }
}
