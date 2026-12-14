import XCTest
@testable import Homeframe

@MainActor
final class FakeCapture: CallCapture {
    var opens = 0
    var closes = 0
    var onPicture: (@Sendable (Data) -> Void)?
    var onFailed: (@MainActor (String) -> Void)?
    var isOpen: Bool { opens > closes }

    func open(onPicture: @escaping @Sendable (Data) -> Void, onFailed: @escaping @MainActor (String) -> Void) {
        opens += 1
        self.onPicture = onPicture
        self.onFailed = onFailed
    }
    func close() { closes += 1 }
}

@MainActor
final class FakePictureSocket: PictureSocket {
    let url: URL
    let token: String
    let opened: @MainActor () -> Void
    let closed: @MainActor () -> Void
    var sent: [Data] = []
    var closes = 0
    var behind = false

    init(url: URL, token: String, opened: @escaping @MainActor () -> Void, closed: @escaping @MainActor () -> Void) {
        self.url = url
        self.token = token
        self.opened = opened
        self.closed = closed
    }

    func send(_ jpeg: Data) -> Bool {
        guard !behind else { return false }
        sent.append(jpeg)
        return true
    }
    func close() { closes += 1 }
}

@MainActor
final class FakeCameraPermission: CameraPermitting {
    var access = CameraAccess.undetermined
    var answer = true
    var asks = 0

    func ask(_ done: @escaping @MainActor (Bool) -> Void) {
        asks += 1
        access = answer ? .granted : .denied
        done(answer)
    }
}

/// The plan, the page's word and the picture rules (Intercom/CallCamera.swift),
/// as the tablet's (CallCameraTest.kt).
final class CallCameraPlanTests: XCTestCase {
    private func call(_ state: String = "live", mode: String = "live", send: Bool = true, native: Bool = true,
                      off: Bool = false, id: String = "c1") -> IntercomCall {
        IntercomCall(id: id, state: state, role: "caller", mode: mode,
                     video: CallVideo(send: send, native: native, off: off))
    }

    func testTheViewIsRead() {
        let view = IntercomCall.from([
            "id": "c1", "state": "live", "role": "callee", "mode": "live", "audio": "native",
            "video": ["send": true, "receive": true, "upside_down": false, "native": true, "off": false],
        ])
        XCTAssertEqual(view?.video, CallVideo(send: true, native: true, off: false))
        XCTAssertNil(IntercomCall.from(["id": "c1", "state": "ringing"])?.video)
        XCTAssertEqual(IntercomCall.from(["id": "c1", "state": "live", "video": ["send": 1]])?.video?.send, false)
    }

    func testOnlyALiveCallTheAppSendsAndNobodyTurnedOff() {
        XCTAssertTrue(CallCameraPlan.wanted(call()))
        XCTAssertFalse(CallCameraPlan.wanted(call("ringing")))
        XCTAssertFalse(CallCameraPlan.wanted(call(mode: "walkie")))
        XCTAssertFalse(CallCameraPlan.wanted(call(send: false)))
        XCTAssertFalse(CallCameraPlan.wanted(call(native: false)), "a page with its own camera")
        XCTAssertFalse(CallCameraPlan.wanted(call(off: true)))
        XCTAssertFalse(CallCameraPlan.wanted(IntercomCall(id: "c1", state: "live")))
    }

    func testTheSteps() {
        typealias Step = CallCameraPlan.Step
        func step(_ c: IntercomCall, active: String? = nil, asked: String? = nil, front: Bool = true,
                  permitted: Bool = true) -> Step? {
            CallCameraPlan.step(c, activeId: active, askedId: asked, inFront: front, permitted: permitted)
        }
        XCTAssertEqual(step(call()), .start)
        XCTAssertNil(step(call(), active: "c1"), "already sending")
        XCTAssertEqual(step(call(), front: false), nil, "never from behind another app")
        XCTAssertEqual(step(call(), active: "c1", front: false), .stop)
        XCTAssertEqual(step(call(off: true), active: "c1"), .stop)
        XCTAssertEqual(step(call("ended"), active: "c1"), .stop)
        XCTAssertNil(step(call("ended")))
        XCTAssertEqual(step(call(), permitted: false), .ask)
        XCTAssertEqual(step(call(), asked: "c1", permitted: false), .denied, "asked once a call")
        XCTAssertEqual(step(call(id: "c2"), asked: "c1", permitted: false), .ask)
    }

    func testThePageIsToldSafely() throws {
        let on = try XCTUnwrap(CallCameraPage.script(call: "c_1-x", state: "on", jpeg: Data([0xFF, 0xD8, 0x01])))
        XCTAssertTrue(on.contains("homeframe-call-camera"))
        XCTAssertTrue(on.contains("picture:'data:image/jpeg;base64,/9gB'"))
        XCTAssertTrue(on.contains("window.__hfCallCamera={call:d.call,state:d.state,device:d.device}"))
        // Whose Settings the page names when the camera is refused (#267): only a known kind.
        let ipad = try XCTUnwrap(CallCameraPage.script(call: "c1", state: "denied", device: "ipad"))
        XCTAssertTrue(ipad.contains("device:'ipad'"))
        XCTAssertFalse(try XCTUnwrap(CallCameraPage.script(call: "c1", state: "denied", device: "x');(")).contains("device:'"))
        XCTAssertFalse(try XCTUnwrap(CallCameraPage.script(call: "c1", state: "off", jpeg: Data([1]))).contains("picture"))
        XCTAssertNil(CallCameraPage.script(call: "c1');alert(1);('", state: "on"))
        XCTAssertNil(CallCameraPage.script(call: "c1", state: "maybe"))
        XCTAssertNil(CallCameraPage.script(call: String(repeating: "a", count: 65), state: "on"))
    }

    func testPicturesAreEveryEighthOfASecondUprightAndSmall() {
        XCTAssertTrue(CallFrame.due(nowMs: 1_000, lastMs: nil))
        XCTAssertFalse(CallFrame.due(nowMs: 1_100, lastMs: 1_000))
        XCTAssertTrue(CallFrame.due(nowMs: 1_125, lastMs: 1_000))
        XCTAssertEqual(CallFrame.scale(width: 1920), 640.0 / 1920.0, accuracy: 0.0001)
        XCTAssertEqual(CallFrame.scale(width: 480), 1)
        XCTAssertEqual(CallFrame.rotation(.portrait), 90)
        XCTAssertEqual(CallFrame.rotation(.landscapeRight), 0)
        XCTAssertEqual(CallFrame.rotation(.landscapeLeft), 180)
        XCTAssertEqual(CallFrame.rotation(.portraitUpsideDown), 270)
        XCTAssertEqual(IntercomWire.video(server: "http://hf.local:8080", call: "c 1")?.absoluteString,
                       "ws://hf.local:8080/api/intercom/video?call=c%201&send=1")
    }

    func testTheReportSaysWhetherThereIsACamera() {
        let report = DeviceReport(screenState: "on", brightness: 50, appVersion: "0.3.0", touched: false,
                                  appForeground: true, intercom: true, intercomCamera: false)
        XCTAssertEqual(report.json["intercom_camera"] as? Bool, false)
        let personal = DeviceReport(screenState: "on", brightness: 50, appVersion: "0.3.0", touched: false,
                                    appForeground: true)
        XCTAssertNil(personal.json["intercom_camera"])
    }
}

/// The camera following a call, with a fake capture source in place of the
/// front camera (the simulator has none) and a fake picture socket.
@MainActor
final class CallCameraTests: XCTestCase {
    private var capture: FakeCapture!
    private var page: FakePage!
    private var permission: FakeCameraPermission!
    private var sockets: [FakePictureSocket] = []
    private var front = true
    /// The waits that are over; a wait not named here lasts until cancelled.
    private var passed: Set<Int64> = []

    override func setUp() async throws {
        capture = FakeCapture()
        page = FakePage()
        permission = FakeCameraPermission()
        permission.access = .granted
        sockets = []
        front = true
        passed = []
    }

    private func camera() -> CallCamera {
        CallCamera(
            server: "http://hf.local:8080", token: "key", capture: capture, page: page, permission: permission,
            inFront: { [unowned self] in self.front },
            connect: { [unowned self] url, token, opened, closed in
                let socket = FakePictureSocket(url: url, token: token, opened: opened, closed: closed)
                self.sockets.append(socket)
                return socket
            },
            device: "iphone",
            sleep: { [unowned self] ms in
                while !self.passed.contains(ms), !Task.isCancelled { try? await Task.sleep(nanoseconds: 2_000_000) }
            })
    }

    private func live(_ id: String = "c1", off: Bool = false, state: String = "live") -> IntercomCall {
        IntercomCall(id: id, state: state, role: "callee", mode: "live",
                     video: CallVideo(send: true, native: true, off: off))
    }

    private var jpeg: Data { Data([0xFF, 0xD8, 0xFF, 0xE0, 1, 2, 3]) }

    /// Let the tasks the camera started run.
    private func settle() async {
        for _ in 0..<20 { await Task.yield() }
    }

    private func pageSaid(_ state: String) -> Int {
        page.scripts.filter { $0.contains("state:'\(state)'") }.count
    }

    func testTheSocketFirstThenTheCameraThenPictures() async throws {
        let cam = camera()
        cam.follow(IntercomCall(id: "c1", state: "ringing", role: "callee", mode: "live"))
        XCTAssertTrue(sockets.isEmpty, "never while it rings")
        cam.follow(live())
        let socket = try XCTUnwrap(sockets.first)
        XCTAssertEqual(socket.url.absoluteString, "ws://hf.local:8080/api/intercom/video?call=c1&send=1")
        XCTAssertEqual(socket.token, "key")
        XCTAssertEqual(capture.opens, 0, "not before the server has the socket")
        socket.opened()
        XCTAssertEqual(capture.opens, 1)
        // Pictures go up; every other one is shown on the page as the person's own.
        for _ in 0..<4 { capture.onPicture?(jpeg) }
        await settle()
        XCTAssertEqual(socket.sent.count, 4)
        XCTAssertEqual(pageSaid("on"), 2)
        XCTAssertTrue(page.scripts.first?.contains("data:image/jpeg;base64,") == true)
        // Not a JPEG, or too big: not sent.
        capture.onPicture?(Data([1, 2, 3]))
        capture.onPicture?(Data([0xFF, 0xD8]) + Data(count: CallCameraPolicy.maxPictureBytes))
        await settle()
        XCTAssertEqual(socket.sent.count, 4)
        // The same view again changes nothing; the call's end closes all of it.
        cam.follow(live())
        XCTAssertEqual(sockets.count, 1)
        cam.follow(live(state: "ended"))
        await settle()
        XCTAssertEqual(capture.closes, 1)
        XCTAssertEqual(socket.closes, 1)
        XCTAssertEqual(pageSaid("off"), 1)
        XCTAssertFalse(cam.holding)
        // A picture from before the end goes nowhere.
        capture.onPicture?(jpeg)
        await settle()
        XCTAssertEqual(socket.sent.count, 4)
    }

    func testTheServerEndingTheSocketEndsTheCameraForThatView() throws {
        let cam = camera()
        cam.follow(live())
        let socket = try XCTUnwrap(sockets.first)
        socket.opened()
        socket.closed()
        XCTAssertEqual(capture.closes, 1)
        XCTAssertFalse(cam.holding)
        // Not again for the same view (the app coming to the front again, say).
        cam.refresh()
        XCTAssertEqual(sockets.count, 1)
    }

    func testStopCameraOnThePageAndBackOn() async throws {
        let cam = camera()
        cam.follow(live())
        sockets[0].opened()
        cam.follow(live(off: true))
        await settle()
        XCTAssertFalse(capture.isOpen)
        XCTAssertEqual(pageSaid("off"), 1)
        cam.follow(live())
        XCTAssertEqual(sockets.count, 2)
        sockets[1].opened()
        XCTAssertTrue(capture.isOpen)
    }

    func testOnlyWithTheAppInFront() throws {
        front = false
        let cam = camera()
        cam.follow(live())
        XCTAssertTrue(sockets.isEmpty)
        front = true
        cam.refresh()
        sockets[0].opened()
        XCTAssertTrue(capture.isOpen)
        front = false
        cam.refresh()
        XCTAssertFalse(capture.isOpen)
        XCTAssertEqual(sockets[0].closes, 1)
    }

    func testThePermissionIsAskedOnceACallAndARefusalSaidOnThePage() async {
        permission.access = .undetermined
        permission.answer = false
        let cam = camera()
        cam.follow(live())
        await settle()
        XCTAssertEqual(permission.asks, 1)
        XCTAssertTrue(sockets.isEmpty)
        XCTAssertEqual(pageSaid("denied"), 1)
        XCTAssertTrue(page.scripts.contains { $0.contains("state:'denied'") && $0.contains("device:'iphone'") },
                      "the page is told whose camera it was, for its words")
        // The next directive of the same call asks nothing more.
        cam.follow(live())
        XCTAssertEqual(permission.asks, 1)
        // Allowed when asked: the camera opens there and then.
        permission.access = .undetermined
        permission.answer = true
        cam.follow(live("c2"))
        XCTAssertEqual(permission.asks, 2)
        XCTAssertEqual(sockets.count, 1)
    }

    func testACameraThatWillNotOpenIsTriedAFewTimesThenSoundOnly() async throws {
        let cam = camera()
        cam.follow(live())
        sockets[0].opened()
        for (attempt, wait) in zip(1..., [1_500, 1_500, 3_000] as [Int64]) {
            capture.onFailed?("busy")
            XCTAssertFalse(capture.isOpen)
            passed.insert(wait)
            for _ in 0..<100 where capture.opens <= attempt { try await Task.sleep(nanoseconds: 2_000_000) }
            XCTAssertEqual(capture.opens, attempt + 1)
        }
        capture.onFailed?("busy")
        await settle()
        XCTAssertFalse(cam.holding, "the call goes on, sound only")
        XCTAssertEqual(pageSaid("off"), 1)
    }

    func testASecondCallRingingIsNotThisCallsNews() async {
        let cam = camera()
        cam.follow(live())
        sockets[0].opened()
        cam.follow(IntercomCall(id: "c2", state: "ringing", role: "callee", mode: "live"))
        XCTAssertTrue(capture.isOpen)
        cam.stopAll()
        await settle()
        XCTAssertFalse(capture.isOpen)
        XCTAssertEqual(pageSaid("off"), 0, "the screen going away tells no page")
    }

    func testABackedUpLinkSkipsAPicture() async {
        let cam = camera()
        cam.follow(live())
        sockets[0].opened()
        sockets[0].behind = true
        capture.onPicture?(jpeg)
        await settle()
        XCTAssertTrue(sockets[0].sent.isEmpty)
        XCTAssertEqual(pageSaid("on"), 0)
        _ = cam
    }
}
