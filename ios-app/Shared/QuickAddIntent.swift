import Foundation
#if os(iOS)
import AppIntents
#endif

/// The app's own links a widget or control opens.
enum PersonalLinks {
    static let quick = URL(string: "homeframe://quick")!
}

#if os(iOS)
/// Where a link the app opens itself goes: the app sets `opener` at launch;
/// a link that comes earlier waits for it.
@MainActor
enum AppLinks {
    static var opener: ((URL) -> Void)? {
        didSet { if let url = waiting, let opener { waiting = nil; opener(url) } }
    }
    private static var waiting: URL?

    static func open(_ url: URL) {
        if let opener { opener(url) } else { waiting = url }
    }
}

/// What the Quick add control runs. iOS looks a control's intent up in the
/// app and runs it there, so this one is built into both the app and the
/// widgets. In the iOS 26.2 simulator neither a bare `OpenURLIntent` in the
/// control nor one returned from here opened the link, so the app opens
/// `homeframe://quick` itself.
@available(iOS 18.0, *)
struct OpenQuickAddIntent: AppIntent {
    static let title: LocalizedStringResource = "intent.openQuick"
    static let isDiscoverable = false
    static let openAppWhenRun = true

    @MainActor
    func perform() async throws -> some IntentResult {
        AppLinks.open(PersonalLinks.quick)
        return .result()
    }
}
#endif
