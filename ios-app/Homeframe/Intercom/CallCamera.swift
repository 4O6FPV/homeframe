import AVFoundation
import CoreImage
import Foundation
import UIKit

/// The rules of a call's camera, as the Android tablet keeps them
/// (tv-app/tablet CallCamera.kt).
enum CallCameraPolicy {
    /// As the wall's page sends them (frontend runtime/intercom-video.js).
    static let pictureEveryMs: Int64 = 125
    static let jpegQuality: CGFloat = 0.6
    /// The server takes no bigger picture (intercom/calls.py MAX_PICTURE_BYTES).
    static let maxPictureBytes = 256 * 1024
    /// No wider than this, upright.
    static let maxWidth: CGFloat = 640
    /// The camera may be busy for a moment: a few tries, then sound only.
    static let openTriesMs: [Int64] = [0, 1_500, 3_000, 6_000]
    /// More pictures than this on their way: the link is slow, and one is skipped.
    static let maxInFlight = 3
}

/// What a call's view means for the camera, given what runs now
/// (CallCamera.kt `CallCameraPlan`). Pure, for the tests.
enum CallCameraPlan {
    enum Step: Equatable { case start, stop, ask, denied }

    /// This end's camera is to be shown in `call`: live (never while it
    /// rings, and the server never says `send` on a call that answered
    /// itself), the app's to send (`native`), and not turned off here.
    static func wanted(_ call: IntercomCall) -> Bool {
        guard let video = call.video else { return false }
        return call.state == "live" && call.mode != "walkie" && video.send && video.native && !video.off
    }

    /// `activeId`: the call the camera is held for now. `askedId`: the call
    /// the person was last asked for the camera in (once a call). `inFront`:
    /// the app is in front, so its page can say the camera is on (and iOS
    /// gives no camera to an app that is not).
    static func step(_ call: IntercomCall, activeId: String?, askedId: String?,
                     inFront: Bool, permitted: Bool) -> Step? {
        guard wanted(call), inFront else { return activeId == call.id ? .stop : nil }
        if activeId == call.id { return nil }
        if permitted { return .start }
        return askedId == call.id ? .denied : .ask
    }
}

/// What the page is told of the camera (frontend runtime/intercom-video.js):
/// a `homeframe-call-camera` event with `{call, state, picture}`, and the
/// last state in `window.__hfCallCamera`. Pure (CallCamera.kt `CallCameraPage`).
enum CallCameraPage {
    static let on = "on"
    static let off = "off"
    static let denied = "denied"

    private static func isId(_ text: String) -> Bool {
        (1...64).contains(text.unicodeScalars.count) && text.unicodeScalars.allSatisfy {
            ($0 >= "a" && $0 <= "z") || ($0 >= "A" && $0 <= "Z") || ($0 >= "0" && $0 <= "9") || $0 == "_" || $0 == "-"
        }
    }

    /// The kinds of device the page has its own words for ("this iPhone's
    /// camera"): frontend runtime/intercom-video.js `NATIVE_DEVICES`.
    static let devices = ["iphone", "ipad"]

    /// "iphone" or "ipad": this device, for the page's words.
    @MainActor static func thisDevice() -> String {
        UIDevice.current.userInterfaceIdiom == .pad ? "ipad" : "iphone"
    }

    /// The script, or nil for an id that is not one: nothing from the server
    /// goes into a script unchecked. `device` (one of `devices`) tells the page
    /// whose Settings to name when the camera was refused.
    static func script(call: String, state: String, jpeg: Data? = nil, device: String? = nil) -> String? {
        guard isId(call), [on, off, denied].contains(state) else { return nil }
        let picture = state == on && jpeg != nil
            ? ",picture:'data:image/jpeg;base64,\(jpeg!.base64EncodedString())'" : ""
        let kind = device.flatMap { devices.contains($0) ? ",device:'\($0)'" : nil } ?? ""
        return "(function(){var d={call:'\(call)',state:'\(state)'\(picture)\(kind)};"
            + "window.__hfCallCamera={call:d.call,state:d.state,device:d.device};"
            + "window.dispatchEvent(new CustomEvent('homeframe-call-camera',{detail:d}))})()"
    }
}

/// A camera frame as the call's picture. Pure.
enum CallFrame {
    /// Whether the next picture is due: the camera runs faster than the call sends.
    static func due(nowMs: Int64, lastMs: Int64?, everyMs: Int64 = CallCameraPolicy.pictureEveryMs) -> Bool {
        guard let lastMs else { return true }
        return nowMs - lastMs >= everyMs
    }

    /// The scale that makes a picture this wide no wider than the call's pictures.
    static func scale(width: CGFloat, maxWidth: CGFloat = CallCameraPolicy.maxWidth) -> CGFloat {
        width > maxWidth && width > 0 ? maxWidth / width : 1
    }

    /// How far the camera's picture is turned for the screen to be upright,
    /// in degrees (`AVCaptureConnection.videoRotationAngle`): the device held
    /// as the app is shown. Not mirrored: the other end sees the room as it is.
    static func rotation(_ orientation: UIInterfaceOrientation) -> CGFloat {
        switch orientation {
        case .portraitUpsideDown: return 270
        case .landscapeLeft: return 180
        case .landscapeRight: return 0
        default: return 90
        }
    }
}

/// Whether the app may use the camera.
enum CameraAccess: Equatable { case granted, denied, undetermined }

@MainActor
protocol CameraPermitting: AnyObject {
    var access: CameraAccess { get }
    /// Asks when nobody has answered yet; `done` with the answer.
    func ask(_ done: @escaping @MainActor (Bool) -> Void)
}

/// Where the call's pictures come from: the front camera (`FrontCameraCapture`),
/// or in a debug build a drawn test picture (`TestPictureCapture`), or the
/// tests' own. Pictures are JPEG, upright, no wider than 640, about eight a second.
@MainActor
protocol CallCapture: AnyObject {
    func open(onPicture: @escaping @Sendable (Data) -> Void, onFailed: @escaping @MainActor (String) -> Void)
    func close()
}

/// The call's picture socket, this end sending.
@MainActor
protocol PictureSocket: AnyObject {
    /// False when the picture was not sent (the link is behind).
    func send(_ jpeg: Data) -> Bool
    func close()
}

/// The front camera in a live intercom call, as the Android tablet does it
/// (CallCamera.kt, #242). The board draws the call and its WebView is given
/// no camera, so the app does this part, following the same `intercom`
/// directive the sound follows:
///
/// - The call's view says `video: {send, native, off}`: this end shows its
///   camera (the household turned that on for this screen, the call is live
///   and did not answer itself) and the person has not turned it off. Then,
///   and only with the app in front, `CallCameraPlan` says start.
/// - The picture socket first (`WS /api/intercom/video?call=…&send=1`); the
///   camera opens when the server has taken it and closes the moment it
///   ends, so the camera is never open without a live call behind it.
/// - About eight pictures a second, JPEG, upright, no wider than 640, not
///   mirrored. Every other one is also handed to the page, which shows it
///   mirrored as the person's own picture and says "Your camera is on".
/// - Without the camera permission the person is asked once a call, there
///   and then; refused, the page says the call is sound only and why.
///
/// Nothing is kept: a picture goes to the socket and the page, and is gone.
@MainActor
final class CallCamera {
    typealias Connect = (_ url: URL, _ token: String, _ opened: @escaping @MainActor () -> Void,
                         _ closed: @escaping @MainActor () -> Void) -> PictureSocket

    private let server: String
    private let token: String
    private let capture: CallCapture
    private let page: PageAsking
    private let permission: CameraPermitting
    private let connect: Connect
    private let inFront: () -> Bool
    private let sleep: (Int64) async -> Void
    /// "iphone" or "ipad" (`CallCameraPage.devices`): whose Settings the page names.
    private let device: String

    private var last: IntercomCall?
    private(set) var activeId: String?
    private var askedId: String?
    private var socket: PictureSocket?
    private var cameraOpen = false
    private var attempt = 0
    private var sent = 0
    private var retry: Task<Void, Never>?

    init(server: String, token: String, capture: CallCapture, page: PageAsking,
         permission: CameraPermitting, inFront: @escaping () -> Bool, connect: @escaping Connect,
         device: String? = nil,
         sleep: @escaping (Int64) async -> Void = { ms in
             try? await Task.sleep(nanoseconds: UInt64(max(ms, 0)) * 1_000_000)
         }) {
        self.server = server
        self.token = token
        self.capture = capture
        self.page = page
        self.permission = permission
        self.inFront = inFront
        self.connect = connect
        self.device = device ?? CallCameraPage.thisDevice()
        self.sleep = sleep
    }

    /// The camera is held for a call now.
    var holding: Bool { activeId != nil }

    /// The `call` of an `intercom` directive.
    func follow(_ call: IntercomCall) {
        // Another call's news (a second one ringing) is not this call's.
        if let activeId, call.id != activeId, !CallCameraPlan.wanted(call) { return }
        last = call
        apply()
    }

    /// Something the plan reads changed: the app came to the front or left it.
    func refresh() { apply() }

    private func apply() {
        guard let call = last else { return }
        let step = CallCameraPlan.step(call, activeId: activeId, askedId: askedId,
                                       inFront: inFront(), permitted: permission.access == .granted)
        switch step {
        case .start: start(call.id)
        case .stop: stop(tell: true)
        case .ask:
            askedId = call.id
            NSLog("HfCallCamera: asking for the camera")
            permission.ask { [weak self] _ in self?.refresh() }
        case .denied: tell(call.id, CallCameraPage.denied)
        case nil: break
        }
    }

    private func start(_ id: String) {
        stop(tell: false)
        guard let url = IntercomWire.video(server: server, call: id) else { return }
        activeId = id
        attempt = 0
        sent = 0
        var made: PictureSocket?
        made = connect(url, token, { [weak self] in
            guard let self, self.activeId == id, self.socket != nil else { return }
            self.openCamera(id)
        }, { [weak self] in
            // The server ended it, or the link is gone: no camera without it,
            // and not again for this view.
            guard let self, self.activeId == id, let current = self.socket, current === made else { return }
            if self.last?.id == id { self.last = nil }
            self.stop(tell: true)
        })
        socket = made
    }

    private func openCamera(_ id: String) {
        guard activeId == id, !cameraOpen else { return }
        cameraOpen = true
        capture.open(onPicture: { [weak self] jpeg in
            Task { @MainActor in self?.picture(id, jpeg) }
        }, onFailed: { [weak self] reason in
            self?.failed(id, reason)
        })
        NSLog("HfCallCamera: camera open for the call")
    }

    private func failed(_ id: String, _ reason: String) {
        guard activeId == id else { return }
        capture.close()
        cameraOpen = false
        attempt += 1
        let tries = CallCameraPolicy.openTriesMs
        guard attempt < tries.count else {
            // The call goes on, sound only.
            NSLog("HfCallCamera: the camera would not open (%@); sound only", reason)
            if last?.id == id { last = nil }
            return stop(tell: true)
        }
        let wait = tries[attempt] - tries[attempt - 1]
        retry = Task { [weak self, sleep] in
            await sleep(wait)
            guard !Task.isCancelled else { return }
            self?.openCamera(id)
        }
    }

    private func picture(_ id: String, _ jpeg: Data) {
        guard activeId == id, let socket, jpeg.count <= CallCameraPolicy.maxPictureBytes,
              jpeg.starts(with: [0xFF, 0xD8]) else { return }
        guard socket.send(jpeg) else { return }
        // The page says "Your camera is on" for as long as these keep coming.
        if sent % 2 == 0 { tell(id, CallCameraPage.on, jpeg) }
        sent += 1
    }

    /// The call ended, the screen is going away, or the camera is not wanted.
    func stop(tell: Bool) {
        guard let id = activeId else { return }
        activeId = nil
        retry?.cancel()
        retry = nil
        if cameraOpen { capture.close() }
        cameraOpen = false
        socket?.close()
        socket = nil
        if tell { self.tell(id, CallCameraPage.off) }
        NSLog("HfCallCamera: call camera closed")
    }

    /// The room's screen is going away: nothing more of any call.
    func stopAll() {
        last = nil
        stop(tell: false)
    }

    private func tell(_ id: String, _ state: String, _ jpeg: Data? = nil) {
        guard let script = CallCameraPage.script(call: id, state: state, jpeg: jpeg, device: device) else { return }
        Task { _ = await self.page.evaluate(script) }
    }
}

// MARK: the device's own

/// iOS's camera permission.
@MainActor
final class SystemCameraPermission: CameraPermitting {
    var access: CameraAccess {
        #if DEBUG
        if TestPictureCapture.wanted { return .granted }
        #endif
        switch AVCaptureDevice.authorizationStatus(for: .video) {
        case .authorized: return .granted
        case .notDetermined: return .undetermined
        default: return .denied
        }
    }

    func ask(_ done: @escaping @MainActor (Bool) -> Void) {
        guard access == .undetermined, !AlarmNotifications.quiet else {
            let ok = access == .granted
            Task { @MainActor in done(ok) }
            return
        }
        AVCaptureDevice.requestAccess(for: .video) { ok in Task { @MainActor in done(ok) } }
    }

    /// The device has a front camera (the report's `intercom_camera`).
    static var available: Bool {
        #if DEBUG
        if TestPictureCapture.wanted { return true }
        #endif
        return AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .front) != nil
    }
}

/// The picture socket over URLSession: binary frames up, the device's key in
/// `X-Panel-Token` as on every agent call.
@MainActor
final class URLSessionPictureSocket: NSObject, PictureSocket, URLSessionWebSocketDelegate {
    private var task: URLSessionWebSocketTask?
    private var session: URLSession?
    private var opened: (@MainActor () -> Void)?
    private var closed: (@MainActor () -> Void)?
    private var inFlight = 0

    init(url: URL, token: String, opened: @escaping @MainActor () -> Void, closed: @escaping @MainActor () -> Void) {
        self.opened = opened
        self.closed = closed
        super.init()
        let session = URLSession(configuration: .ephemeral, delegate: self, delegateQueue: .main)
        var request = URLRequest(url: url)
        request.setValue(token, forHTTPHeaderField: "X-Panel-Token")
        let task = session.webSocketTask(with: request)
        self.session = session
        self.task = task
        task.resume()
        // Nothing comes down this socket but its end.
        let watched = task
        Task { [weak self] in
            while (try? await watched.receive()) != nil {}
            self?.ended()
        }
    }

    func send(_ jpeg: Data) -> Bool {
        guard let task, inFlight < CallCameraPolicy.maxInFlight else { return false }
        inFlight += 1
        task.send(.data(jpeg)) { [weak self] error in
            Task { @MainActor in
                guard let self else { return }
                self.inFlight -= 1
                if error != nil { self.ended() }
            }
        }
        return true
    }

    func close() {
        opened = nil
        closed = nil
        task?.cancel(with: .normalClosure, reason: nil)
        task = nil
        session?.invalidateAndCancel()
        session = nil
    }

    private func ended() {
        let closed = self.closed
        self.closed = nil
        opened = nil
        closed?()
    }

    nonisolated func urlSession(_ session: URLSession, webSocketTask: URLSessionWebSocketTask,
                                didOpenWithProtocol protocol: String?) {
        MainActor.assumeIsolated {
            let opened = self.opened
            self.opened = nil
            opened?()
        }
    }

    nonisolated func urlSession(_ session: URLSession, webSocketTask: URLSessionWebSocketTask,
                                didCloseWith closeCode: URLSessionWebSocketTask.CloseCode, reason: Data?) {
        MainActor.assumeIsolated { self.ended() }
    }

    nonisolated func urlSession(_ session: URLSession, task: URLSessionTask, didCompleteWithError error: Error?) {
        MainActor.assumeIsolated { self.ended() }
    }
}

/// The front camera, about eight pictures a second, as JPEG: upright for
/// however the device is held, no wider than 640, not mirrored. Built for a
/// real iPhone or iPad; the simulator has no camera, so none of this has
/// run yet.
final class FrontCameraCapture: NSObject, CallCapture, AVCaptureVideoDataOutputSampleBufferDelegate,
    @unchecked Sendable {
    private let queue = DispatchQueue(label: "app.homeframe.callcamera")
    private let context = CIContext()
    private var session: AVCaptureSession?
    private var onPicture: (@Sendable (Data) -> Void)?
    private var lastMs: Int64?
    private var observers: [NSObjectProtocol] = []

    @MainActor
    func open(onPicture: @escaping @Sendable (Data) -> Void, onFailed: @escaping @MainActor (String) -> Void) {
        close()
        guard let device = AVCaptureDevice.default(.builtInWideAngleCamera, for: .video, position: .front),
              let input = try? AVCaptureDeviceInput(device: device) else {
            Task { @MainActor in onFailed("no front camera") }
            return
        }
        let session = AVCaptureSession()
        // The call's sound is the intercom's: the camera leaves the audio session alone.
        session.automaticallyConfiguresApplicationAudioSession = false
        if session.canSetSessionPreset(.vga640x480) { session.sessionPreset = .vga640x480 }
        let output = AVCaptureVideoDataOutput()
        output.alwaysDiscardsLateVideoFrames = true
        output.videoSettings = [kCVPixelBufferPixelFormatTypeKey as String: kCVPixelFormatType_32BGRA]
        output.setSampleBufferDelegate(self, queue: queue)
        guard session.canAddInput(input), session.canAddOutput(output) else {
            Task { @MainActor in onFailed("the camera is busy") }
            return
        }
        session.addInput(input)
        session.addOutput(output)
        if let connection = output.connection(with: .video) {
            connection.automaticallyAdjustsVideoMirroring = false
            connection.isVideoMirrored = false
            let scene = UIApplication.shared.connectedScenes.first as? UIWindowScene
            let angle = CallFrame.rotation(scene?.interfaceOrientation ?? .portrait)
            if #available(iOS 17.0, *) {
                if connection.isVideoRotationAngleSupported(angle) { connection.videoRotationAngle = angle }
            } else if connection.isVideoOrientationSupported {
                connection.videoOrientation = Self.orientation(angle)
            }
        }
        observers.append(NotificationCenter.default.addObserver(
            forName: .AVCaptureSessionRuntimeError, object: session, queue: .main) { note in
            let error = note.userInfo?[AVCaptureSessionErrorKey] as? NSError
            MainActor.assumeIsolated { onFailed("camera error \(error?.code ?? 0)") }
        })
        queue.sync {
            self.onPicture = onPicture
            self.lastMs = nil
        }
        self.session = session
        queue.async { session.startRunning() }
    }

    private static func orientation(_ angle: CGFloat) -> AVCaptureVideoOrientation {
        switch angle {
        case 270: return .portraitUpsideDown
        case 180: return .landscapeLeft
        case 0: return .landscapeRight
        default: return .portrait
        }
    }

    @MainActor
    func close() {
        observers.forEach(NotificationCenter.default.removeObserver)
        observers = []
        guard let session else { return }
        self.session = nil
        queue.async {
            self.onPicture = nil
            session.stopRunning()
        }
    }

    func captureOutput(_ output: AVCaptureOutput, didOutput sampleBuffer: CMSampleBuffer,
                       from connection: AVCaptureConnection) {
        let now = Int64(DispatchTime.now().uptimeNanoseconds / 1_000_000)
        guard let onPicture, CallFrame.due(nowMs: now, lastMs: lastMs),
              let pixels = CMSampleBufferGetImageBuffer(sampleBuffer) else { return }
        var image = CIImage(cvPixelBuffer: pixels)
        let scale = CallFrame.scale(width: image.extent.width)
        if scale < 1 { image = image.transformed(by: CGAffineTransform(scaleX: scale, y: scale)) }
        guard let space = CGColorSpace(name: CGColorSpace.sRGB),
              let jpeg = context.jpegRepresentation(
                of: image, colorSpace: space,
                options: [CIImageRepresentationOption(rawValue: kCGImageDestinationLossyCompressionQuality as String):
                            CallCameraPolicy.jpegQuality]) else { return }
        lastMs = now
        onPicture(jpeg)
    }
}

#if DEBUG
/// Debug builds only, with the launch argument `-hf.debug.fakeCamera YES`: a
/// drawn test picture (the time and a moving bar) in place of the front
/// camera, for the simulator, which has none. Nothing of this is in a
/// release build.
@MainActor
final class TestPictureCapture: CallCapture {
    static var wanted: Bool { UserDefaults.standard.bool(forKey: "hf.debug.fakeCamera") }
    private var timer: Timer?
    private var frame = 0

    func open(onPicture: @escaping @Sendable (Data) -> Void, onFailed: @escaping @MainActor (String) -> Void) {
        close()
        frame = 0
        let timer = Timer(timeInterval: Double(CallCameraPolicy.pictureEveryMs) / 1000, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated {
                guard let self, let jpeg = Self.picture(self.frame) else { return }
                self.frame += 1
                onPicture(jpeg)
            }
        }
        RunLoop.main.add(timer, forMode: .common)
        self.timer = timer
    }

    func close() {
        timer?.invalidate()
        timer = nil
    }

    static func picture(_ frame: Int) -> Data? {
        let size = CGSize(width: 480, height: 360)
        let format = UIGraphicsImageRendererFormat()
        format.scale = 1
        let image = UIGraphicsImageRenderer(size: size, format: format).image { context in
            UIColor(red: 0.12, green: 0.2, blue: 0.3, alpha: 1).setFill()
            context.fill(CGRect(origin: .zero, size: size))
            UIColor.systemTeal.setFill()
            let x = CGFloat(frame * 8 % Int(size.width))
            context.fill(CGRect(x: x, y: 0, width: 40, height: size.height))
            let words = "Test picture \(frame)" as NSString
            words.draw(at: CGPoint(x: 24, y: 24), withAttributes: [
                .font: UIFont.boldSystemFont(ofSize: 32), .foregroundColor: UIColor.white,
            ])
        }
        return image.jpegData(compressionQuality: CallCameraPolicy.jpegQuality)
    }
}
#endif
