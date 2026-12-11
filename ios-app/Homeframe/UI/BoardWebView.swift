import SwiftUI
import WebKit

/// The board, full screen: a web view with nothing of a browser around it.
struct BoardWebView: UIViewRepresentable {
    let url: URL?
    /// Counts up to ask for the same page again.
    let reloads: Int
    let onLoaded: () -> Void
    let onFailed: () -> Void
    /// A finger went down at this point (from the top left); the page still gets the touch.
    let onTouch: (CGPoint) -> Void

    func makeCoordinator() -> Coordinator { Coordinator(self) }

    func makeUIView(context: Context) -> WKWebView {
        let config = WKWebViewConfiguration()
        config.allowsInlineMediaPlayback = true
        // The board chimes and plays clips by itself: nobody taps a wall to allow it.
        config.mediaTypesRequiringUserActionForPlayback = []
        // The board's own layout, as a tablet's browser gets it, not a phone page.
        config.defaultWebpagePreferences.preferredContentMode = .mobile
        let view = WKWebView(frame: .zero, configuration: config)
        view.navigationDelegate = context.coordinator
        view.isOpaque = false
        view.backgroundColor = .black
        view.scrollView.backgroundColor = .black
        view.scrollView.contentInsetAdjustmentBehavior = .never
        view.scrollView.bounces = false
        view.allowsBackForwardNavigationGestures = false
        view.allowsLinkPreview = false
        let touches = TouchObserver(target: context.coordinator, action: #selector(Coordinator.touched(_:)))
        touches.delegate = context.coordinator
        view.addGestureRecognizer(touches)
        return view
    }

    func updateUIView(_ view: WKWebView, context: Context) {
        context.coordinator.parent = self
        let wanted = Coordinator.Load(url: url, reloads: reloads)
        guard wanted != context.coordinator.shown, let url else { return }
        context.coordinator.shown = wanted
        view.load(URLRequest(url: url, cachePolicy: .reloadRevalidatingCacheData))
    }

    final class Coordinator: NSObject, WKNavigationDelegate, UIGestureRecognizerDelegate {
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
            // iPadOS took the page's process (memory): start it again.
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
