import Foundation

/// The microphone and the speaker of a call; the app's is `IntercomAudio`.
@MainActor
protocol IntercomSound: AnyObject {
    /// The speaker on and the microphone open: each 20 ms frame goes to `onFrame`
    /// (off the main thread). False when the microphone would not open: listening only.
    @discardableResult
    func startLive(onFrame: @escaping @Sendable (Data) -> Void) -> Bool
    /// The other end's frame, out of the speaker.
    func play(_ pcm: Data)
    /// The microphone into memory, for a message.
    func startRecording()
    /// What was recorded (16 kHz mono PCM16), and the microphone closed.
    func stopRecording() -> Data
    func stop()
    func speak(_ text: String)
}

/// One call's audio socket.
protocol IntercomSocket: AnyObject, Sendable {
    func send(_ frame: Data)
    func close()
}

/// The app's side of an intercom call, as a room's screen (tv-app/tablet
/// Intercom.kt). The board draws the call; this does the sound, following the
/// same `intercom` directive the page gets:
///
/// - **live**: the microphone up `WS /api/intercom/ws?call=…` in 20 ms frames
///   of 16 kHz PCM16, and the other end's frames out of the speaker.
/// - **recording** (a message to a room's speaker): the microphone into
///   memory, up to 20 s; **sending**: that, as a WAV, to `POST …/calls/{id}/clip`.
/// - **ended** with a reply: the reply spoken, once.
///
/// Nothing is kept: frames go to the socket, a message to the server and is gone.
@MainActor
final class IntercomEngine {
    typealias Connect = (_ url: URL, _ token: String, _ onFrame: @escaping @MainActor (Data) -> Void)
        -> IntercomSocket

    private let server: String
    private let token: String
    private let sound: IntercomSound
    private let transport: Transport
    private let connect: Connect
    private(set) var liveId: String?
    private(set) var recordingId: String?
    private var socket: IntercomSocket?
    private var spokenFor: String?

    init(server: String, token: String, sound: IntercomSound, transport: Transport,
         connect: @escaping Connect) {
        self.server = server
        self.token = token
        self.sound = sound
        self.transport = transport
        self.connect = connect
    }

    /// A call or a message has the microphone now.
    var busy: Bool { liveId != nil || recordingId != nil }

    /// The `call` of an `intercom` directive.
    func follow(_ call: IntercomCall) {
        guard let step = IntercomPlan.step(call, liveId: liveId, recordingId: recordingId) else { return }
        switch step {
        case .startLive:
            startLive(call.id)
        case .startRecording:
            stopAll()
            recordingId = call.id
            sound.startRecording()
        case .sendRecording:
            sendRecording(call.id)
        case .stop:
            stopAll()
            if let reply = IntercomPlan.replyToSpeak(call, spokenFor: spokenFor) {
                spokenFor = call.id
                sound.speak(reply)
            }
        }
    }

    private func startLive(_ id: String) {
        stopAll()
        guard let url = IntercomWire.socket(server: server, call: id) else { return }
        liveId = id
        let socket = connect(url, token) { [weak self] frame in
            guard let self, self.liveId == id else { return }
            self.sound.play(frame)
        }
        self.socket = socket
        let microphone = sound.startLive { [weak socket] frame in socket?.send(frame) }
        NSLog("HfIntercom: call audio open%@", microphone ? "" : "; the microphone would not open, listening only")
    }

    private func sendRecording(_ id: String) {
        recordingId = nil
        let pcm = sound.stopRecording()
        guard let url = IntercomWire.clip(server: server, call: id) else { return }
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("audio/wav", forHTTPHeaderField: "Content-Type")
        request.setValue(token, forHTTPHeaderField: "X-Panel-Token")
        request.httpBody = Wav.of(pcm: Data(pcm.prefix(IntercomWire.maxMessageBytes)), rate: IntercomWire.rate)
        let transport = transport
        Task {
            let answer = try? await transport.send(request)
            NSLog("HfIntercom: message sent (%@)", answer.map { String($0.1.statusCode) } ?? "no answer")
        }
    }

    /// The room's screen is going away, or the call ended.
    func stopAll() {
        let held = busy
        liveId = nil
        recordingId = nil
        socket?.close()
        socket = nil
        if held {
            sound.stop()
            NSLog("HfIntercom: call audio closed")
        }
    }
}

/// The call's socket over URLSession: binary frames both ways, the device's
/// key in `X-Panel-Token` as on every agent call.
final class URLSessionIntercomSocket: IntercomSocket, @unchecked Sendable {
    private let task: URLSessionWebSocketTask
    private let session: URLSession

    init(url: URL, token: String, onFrame: @escaping @MainActor (Data) -> Void) {
        session = URLSession(configuration: .ephemeral)
        var request = URLRequest(url: url)
        request.setValue(token, forHTTPHeaderField: "X-Panel-Token")
        task = session.webSocketTask(with: request)
        task.resume()
        let task = task
        Task {
            while let message = try? await task.receive() {
                if case .data(let frame) = message { await onFrame(frame) }
            }
        }
    }

    func send(_ frame: Data) {
        task.send(.data(frame)) { _ in }
    }

    func close() {
        task.cancel(with: .normalClosure, reason: nil)
        session.invalidateAndCancel()
    }
}
