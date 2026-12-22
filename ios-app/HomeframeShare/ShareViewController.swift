import UIKit
import UniformTypeIdentifiers
import WebKit

/// Share to Homeframe: a YouTube or YouTube Music link from any app's share sheet,
/// played on a wall screen or the house's speakers. The sheet is the server's own
/// "Send to a screen" page (`/send`, backend api/send.py), opened with the app's key
/// from the shared keychain (Shared/SharedStore.swift `SharedCredentials`), so the
/// screens, the rooms, the music that is playing and every refusal (a Kid's hours, a
/// guest's "queue only") are the server's, as in Safari and in the Android app.
///
/// The key is shared through the keychain access group, which needs a signed build:
/// an unsigned simulator build reads it from the app group instead. Without either
/// (not paired, a room's screen) the sheet says to open Homeframe first.
final class ShareViewController: UIViewController, WKNavigationDelegate {
    private var web: WKWebView?
    private let note = UILabel()

    override func viewDidLoad() {
        super.viewDidLoad()
        view.backgroundColor = UIColor(red: 0.04, green: 0.06, blue: 0.08, alpha: 1)
        note.textColor = .white
        note.numberOfLines = 0
        note.textAlignment = .center
        note.font = .preferredFont(forTextStyle: .body)
        note.adjustsFontForContentSizeCategory = true
        note.translatesAutoresizingMaskIntoConstraints = false
        view.addSubview(note)
        NSLayoutConstraint.activate([
            note.centerYAnchor.constraint(equalTo: view.centerYAnchor),
            note.leadingAnchor.constraint(equalTo: view.layoutMarginsGuide.leadingAnchor),
            note.trailingAnchor.constraint(equalTo: view.layoutMarginsGuide.trailingAnchor),
        ])
        navigationItem.title = ShareWords.title
        navigationItem.leftBarButtonItem = UIBarButtonItem(barButtonSystemItem: .done, target: self, action: #selector(done))
        Task { await open(await sharedText()) }
    }

    @objc private func done() { extensionContext?.completeRequest(returningItems: nil) }

    /// The shared words: a URL where one came, else the text.
    private func sharedText() async -> String {
        let providers = (extensionContext?.inputItems as? [NSExtensionItem] ?? []).flatMap { $0.attachments ?? [] }
        for provider in providers where provider.hasItemConformingToTypeIdentifier(UTType.url.identifier) {
            if let url = try? await provider.loadItem(forTypeIdentifier: UTType.url.identifier) as? URL { return url.absoluteString }
        }
        for provider in providers where provider.hasItemConformingToTypeIdentifier(UTType.plainText.identifier) {
            if let text = try? await provider.loadItem(forTypeIdentifier: UTType.plainText.identifier) as? String { return text }
        }
        return ""
    }

    @MainActor private func open(_ text: String) {
        let link = SharedFiles.group.link
        guard YouTubeShare.link(in: text) != nil else { note.text = ShareWords.notALink; return }
        guard link.personal, let server = link.bases.first, let token = SharedCredentials.token(),
              let url = YouTubeShare.sendURL(server: server, text: text, token: token) else {
            note.text = ShareWords.openTheApp; return
        }
        let config = WKWebViewConfiguration()
        config.websiteDataStore = .nonPersistent()
        let w = WKWebView(frame: view.bounds, configuration: config)
        w.autoresizingMask = [.flexibleWidth, .flexibleHeight]
        w.isOpaque = false
        w.backgroundColor = view.backgroundColor
        w.navigationDelegate = self
        view.addSubview(w)
        web = w
        w.load(URLRequest(url: url))
    }

    /// The server's own pages stay here; any other link is not followed from a share.
    func webView(_ webView: WKWebView, decidePolicyFor action: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let bases = SharedFiles.group.link.bases.compactMap { URL(string: $0)?.host }
        let host = action.request.url?.host
        decisionHandler(host != nil && bases.contains(host!) ? .allow : .cancel)
    }
}

/// The extension's principal class (Config/ShareInfo.plist): the sheet in a navigation
/// bar, for its title and Done.
@objc(ShareNavigation)
final class ShareNavigation: UINavigationController {
    override func viewDidLoad() {
        super.viewDidLoad()
        setViewControllers([ShareViewController()], animated: false)
    }
}

/// The sheet's few words of its own (the page says the rest).
enum ShareWords {
    static let title = NSLocalizedString("share.title", value: "Send to a screen", comment: "The share sheet's title")
    static let notALink = NSLocalizedString("share.notALink", value: "Share a YouTube or YouTube Music link to play it on a screen or your speakers.", comment: "Shared something that is not a YouTube link")
    static let openTheApp = NSLocalizedString("share.openTheApp", value: "Open Homeframe on this phone and set it up as your own app first.", comment: "The app is not paired as someone's own")
}
