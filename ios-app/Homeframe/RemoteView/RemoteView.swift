import Foundation

/// The glass as a picture; the app's is the board's own window (`PageBridge`).
@MainActor
protocol GlassCapturing: AnyObject {
    /// A JPEG of what the board's part of the screen shows now, at one pixel
    /// per point (so a place in the picture is the same place in the page);
    /// nil when there is nothing to take.
    func jpeg(quality: Double) -> Data?
}

/// The rules of the admin's remote view, pure, for the tests.
enum RemoteViewPolicy {
    /// The notice stays this long after the last look or tap.
    static let shownMs: Int64 = 10_000
    /// The notice is on the glass this long before the picture is taken: the
    /// person in the room sees it first, and it is in the picture too.
    static let noticeMs: Int64 = 400
    /// The server takes no more (backend api/agent.py MAX_SCREENSHOT_BYTES).
    static let maxBytes = 4 * 1024 * 1024
    /// Tried in order until one fits; the first is the Android app's.
    static let qualities: [Double] = [0.7, 0.5, 0.3]
    /// A page is never this many CSS pixels: a tap beyond is not a place.
    static let farthest = 20_000.0

    static func mayTap(x: Double, y: Double) -> Bool {
        x.isFinite && y.isFinite && x >= 0 && y >= 0 && x <= farthest && y <= farthest
    }

    /// The first JPEG that the server will take.
    @MainActor
    static func fitting(_ glass: GlassCapturing) -> Data? {
        for quality in qualities {
            guard let jpeg = glass.jpeg(quality: quality) else { return nil }
            if jpeg.count <= maxBytes { return jpeg }
        }
        return nil
    }

    /// A tap at (x, y) in CSS pixels, done inside the page: iOS lets no app
    /// put a real touch on the glass, so the element there gets the events a
    /// finger would cause, in a finger's order. They are synthetic
    /// (`isTrusted` is false) and stay in the page's own document: a frame
    /// from another site under the point gets nothing. True when there was
    /// an element to press.
    static func tapScript(x: Double, y: Double) -> String {
        let px = String(format: "%.2f", x)
        let py = String(format: "%.2f", y)
        return """
        (function(x,y){var e=document.elementFromPoint(x,y);if(!e)return false;\
        var o={bubbles:true,cancelable:true,composed:true,view:window,clientX:x,clientY:y,\
        screenX:x,screenY:y,button:0,buttons:1,pointerId:1,pointerType:'touch',isPrimary:true};\
        var f=function(K,n,b){try{var p=Object.assign({},o);p.buttons=b;e.dispatchEvent(new K(n,p));}catch(_){}};\
        if(window.PointerEvent)f(PointerEvent,'pointerdown',1);\
        f(MouseEvent,'mousedown',1);\
        if(window.PointerEvent)f(PointerEvent,'pointerup',0);\
        f(MouseEvent,'mouseup',0);\
        if(typeof e.focus==='function'){try{e.focus({preventScroll:true});}catch(_){}}\
        f(MouseEvent,'click',0);return true;})(\(px),\(py))
        """
    }
}

/// The admin's remote view of a room's screen, as the Android app has it
/// (tv-app/tablet Panel.kt `capture` and `tap`): the `screenshot` directive
/// answered with a JPEG to `POST /api/agent/screenshot`, and `remote_tap`
/// pressed in the page. Who may ask is the server's rule and is not changed
/// here: an admin, each look and each tap written to the house's audit log.
///
/// What iOS allows is narrower than Android, and the app adds one thing
/// Android does not have:
///
/// - **Only the app's own picture.** The board's part of the app's window,
///   with whatever the app draws over it. Never another app, never the Home
///   Screen: with the app not in front nothing is taken or sent.
/// - **A tap is the page's**, not the device's (`RemoteViewPolicy.tapScript`):
///   it presses the board, never the app's own controls, and a dark or
///   ringing screen is only woken by it, as a finger would.
/// - **A notice on the glass** (`watched`): whoever is in the room sees that
///   the screen is being looked at, before the picture is taken and for ten
///   seconds after the last look or tap.
///
/// Someone's own app has none of this: `RoomModel` gives it no features and
/// no directive socket.
@MainActor
final class RemoteView: ObservableObject {
    /// An admin is looking at this screen, or was a moment ago: the notice is up.
    @Published private(set) var watched = false

    private let glass: GlassCapturing
    private let page: PageAsking
    private let upload: (Data) async -> Int?
    private let inFront: () -> Bool
    private let sleep: (Int64) async -> Void
    private var hide: Task<Void, Never>?
    /// The glass wakes for a tap, as for a finger.
    var onWake: () -> Void = {}
    /// Something of the app's own covers the board (black for "off", an alarm
    /// ringing): a tap wakes and presses nothing under it.
    var covered: () -> Bool = { false }

    init(glass: GlassCapturing, page: PageAsking, upload: @escaping (Data) async -> Int?,
         inFront: @escaping () -> Bool = { true },
         sleep: @escaping (Int64) async -> Void = { ms in
             try? await Task.sleep(nanoseconds: UInt64(max(ms, 0)) * 1_000_000)
         }) {
        self.glass = glass
        self.page = page
        self.upload = upload
        self.inFront = inFront
        self.sleep = sleep
    }

    /// The `screenshot` directive.
    func look() async {
        guard inFront() else {
            NSLog("HfRemote: asked for the screen while the app is not in front; nothing sent")
            return
        }
        notice()
        await sleep(RemoteViewPolicy.noticeMs)
        guard inFront(), let jpeg = RemoteViewPolicy.fitting(glass) else {
            NSLog("HfRemote: no picture of the screen to send")
            return
        }
        let code = await upload(jpeg)
        NSLog("HfRemote: screen sent (%d bytes): %@", jpeg.count, code.map(String.init) ?? "no answer")
        notice()
    }

    /// The `remote_tap` directive.
    func tap(x: Double, y: Double) async {
        guard inFront(), RemoteViewPolicy.mayTap(x: x, y: y) else { return }
        notice()
        let wasCovered = covered()
        onWake()
        if wasCovered {
            NSLog("HfRemote: a tap woke the screen; nothing was pressed under its cover")
            return
        }
        let pressed = await page.evaluate(RemoteViewPolicy.tapScript(x: x, y: y)) as? Bool ?? false
        NSLog("HfRemote: tap %@", pressed ? "pressed the page" : "found nothing to press")
    }

    /// The room's screen is going away.
    func stop() {
        hide?.cancel()
        watched = false
    }

    private func notice() {
        watched = true
        hide?.cancel()
        hide = Task { [weak self, sleep] in
            await sleep(RemoteViewPolicy.shownMs)
            if Task.isCancelled { return }
            self?.watched = false
        }
    }
}

/// `POST /api/agent/screenshot`: the JPEG itself as the body, the device's
/// key in `X-Panel-Token` (tv-app/tablet AgentClient.kt `uploadScreenshot`).
struct RemoteViewClient {
    let base: String
    let token: String
    let transport: Transport

    func upload(_ jpeg: Data) async -> Int? {
        guard let url = URL(string: base + "/api/agent/screenshot") else { return nil }
        var request = URLRequest(url: url)
        request.httpMethod = "POST"
        request.setValue("image/jpeg", forHTTPHeaderField: "Content-Type")
        request.setValue(token, forHTTPHeaderField: "X-Panel-Token")
        request.httpBody = jpeg
        return (try? await transport.send(request))?.1.statusCode
    }
}
