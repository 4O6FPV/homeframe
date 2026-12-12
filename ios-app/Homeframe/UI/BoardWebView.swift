import SwiftUI
import WebKit

/// The board, full screen: a web view with nothing of a browser around it.
struct BoardWebView: UIViewRepresentable {
    let url: URL?
    /// Counts up to ask for the same page again.
    let reloads: Int
    var use: Use = .room
    /// The server's own addresses: what stays in the app, and who may ask for its settings.
    var servers: [String] = []
    let onLoaded: () -> Void
    let onFailed: () -> Void
    /// A finger went down at this point (from the top left); the page still gets the touch.
    let onTouch: (CGPoint) -> Void
    /// The personal board's menu asked for the app's settings.
    var onSettings: () -> Void = {}
    /// A room's screen: how its alarms ask the page what it is ringing.
    var page: PageBridge?

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeUIView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.allowsInlineMediaPlayback = true
        // The board chimes and plays clips by itself: nobody taps a wall to allow it.
        config.mediaTypesRequiringUserActionForPlayback = []
        // The board lays itself out for the glass it gets (a phone's is a phone's):
        // never the desktop page an iPad's Safari would ask for.
        config.defaultWebpagePreferences.preferredContentMode = .mobile
        if use == .personal {
            // Someone's own app: its board may ask for the app's Settings screen
            // (frontend core/app-bridge.js). A room's screen has no such object.
            config.userContentController.addUserScript(WKUserScript(
                source: AppBridge.script, injectionTime: .atDocumentStart, forMainFrameOnly: true))
            config.userContentController.add(
                WeakMessageHandler(context.coordinator), name: AppBridge.handler)
        }
        let view = WKWebView(frame: .zero, configuration: config)
        view.navigationDelegate = context.coordinator
        view.isOpaque = false
        view.backgroundColor = .black
        view.scrollView.backgroundColor = .black
        view.scrollView.contentInsetAdjustmentBehavior = .never
        view.scrollView.bounces = false
        // A room's screen is not a browser; someone's own app goes back with a swipe.
        view.allowsBackForwardNavigationGestures = use == .personal
        view.allowsLinkPreview = false
        let touches = TouchObserver(target: context.coordinator, action: #selector(Coordinator.touched(_:)))
        touches.delegate = context.coordinator
        view.addGestureRecognizer(touches)
        page?.attach(view)
        return view
    }

    func updateUIView(_ view: WKWebView, context: Context) {
        context.coordinator.parent = self
        let wanted = Coordinator.Load(url: url, reloads: reloads)
        guard wanted != context.coordinator.shown, let url else { return }
        context.coordinator.shown = wanted
        view.load(URLRequest(url: url, cachePolicy: .reloadRevalidatingCacheData))
    }

    final class Coordinator: NSObject, WKNavigationDelegate, UIGestureRecognizerDelegate,
                             WKScriptMessageHandler {
        struct Load: Equatable {
            var url: URL?
            var reloads: Int
        }

        var parent: BoardWebView
        var shown: Load?

        init(_ parent: BoardWebView) { self.parent = parent }

        @objc func touched(_ recognizer: TouchObserver) {
            // Once per finger: the action is sent again as the touch ends.
            guard recognizer.state == .began, let point = recognizer.began else { return }
            parent.onTouch(point)
        }

        func gestureRecognizer(
            _ recognizer: UIGestureRecognizer,
            shouldRecognizeSimultaneouslyWith other: UIGestureRecognizer
        ) -> Bool { true }

        func userContentController(_ controller: WKUserContentController,
                                   didReceive message: WKScriptMessage) {
            // Only the server's own page, in the main frame, and only as someone's own app.
            guard message.name == AppBridge.handler, message.frameInfo.isMainFrame,
                  AppBridge.maySettings(use: parent.use, page: message.webView?.url?.absoluteString,
                                        servers: parent.servers) else { return }
            parent.onSettings()
        }

        func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                     decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
            // Someone's own app: a link out of the house opens in the phone's
            // browser. A room's screen never leaves by a tap; its pages are the server's.
            guard parent.use == .personal, action.targetFrame?.isMainFrame != false,
                  let url = action.request.url,
                  !LinkPolicy.staysInApp(url: url.absoluteString, servers: parent.servers,
                                         tapped: action.navigationType == .linkActivated)
            else { return decisionHandler(.allow) }
            decisionHandler(.cancel)
            UIApplication.shared.open(url)
        }

        func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
            parent.onLoaded()
        }

        func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!,
                     withError error: Error) {
            if (error as NSError).code != NSURLErrorCancelled { parent.onFailed() }
        }

        func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
            if (error as NSError).code != NSURLErrorCancelled { parent.onFailed() }
        }

        func webView(_ webView: WKWebView, decidePolicyFor response: WKNavigationResponse,
                     decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
            // A proxy's 502 while the server restarts is a page too, as far as
            // WebKit is concerned: the waiting face, not an error on a wall.
            if response.isForMainFrame, let http = response.response as? HTTPURLResponse,
               http.statusCode >= 500 {
                decisionHandler(.cancel)
                parent.onFailed()
                return
            }
            decisionHandler(.allow)
        }

        func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
            // iOS took the page's process (memory): start it again.
            shown = nil
            parent.onFailed()
        }
    }
}

/// Sees where each finger goes down and takes nothing: the page's own taps,
/// scrolls and long presses all still happen.
final class TouchObserver: UIGestureRecognizer {
    private(set) var began: CGPoint?

    override init(target: Any?, action: Selector?) {
        super.init(target: target, action: action)
        cancelsTouchesInView = false
        delaysTouchesBegan = false
        delaysTouchesEnded = false
    }

    override func touchesBegan(_ touches: Set<UITouch>, with event: UIEvent) {
        began = touches.first?.location(in: view)
        state = .began
    }

    override func touchesEnded(_ touches: Set<UITouch>, with event: UIEvent) { state = .ended }
    override func touchesCancelled(_ touches: Set<UITouch>, with event: UIEvent) { state = .cancelled }
    override func canPrevent(_ other: UIGestureRecognizer) -> Bool { false }
    override func canBePrevented(by other: UIGestureRecognizer) -> Bool { false }
}

/// The content controller keeps its handler alive; this keeps the coordinator from being kept with it.
final class WeakMessageHandler: NSObject, WKScriptMessageHandler {
    private weak var target: WKScriptMessageHandler?
    init(_ target: WKScriptMessageHandler) { self.target = target }

    func userContentController(_ controller: WKUserContentController,
                               didReceive message: WKScriptMessage) {
        target?.userContentController(controller, didReceive: message)
    }
}
