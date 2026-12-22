import Foundation

/// A YouTube or YouTube Music link shared from another app (the YouTube apps share
/// words with the link in them): the share extension (HomeframeShare) opens the
/// server's "Send to a screen" page (`/send`, backend api/send.py) with it, which
/// plays it on a screen or the speakers. The server reads the link itself
/// (media/youtube_links.py); this only tells one from other shared words. As the
/// Android app's `YouTubeShare` (tv-app/tablet QuickLogic.kt).
enum YouTubeShare {
    private static let pattern = try? NSRegularExpression(
        pattern: #"(?:https?://)?(?:(?:www|m|music)\.)?(?:youtube(?:-nocookie)?\.com|youtu\.be)/[^\s<>"']*"#,
        options: [.caseInsensitive])

    /// The first YouTube link in the shared words, or nil.
    static func link(in text: String?) -> String? {
        guard let text = text.map({ String($0.prefix(2000)) }), let pattern,
              let match = pattern.firstMatch(in: text, range: NSRange(text.startIndex..., in: text)),
              let range = Range(match.range, in: text) else { return nil }
        var found = String(text[range])
        while let last = found.last, ".,;:!?)".contains(last) { found.removeLast() }
        return found
    }

    /// `<server>/send?text=…&token=…`: the page, with the shared words and the app's key
    /// (the server moves the key into a cookie and gives the address back without it).
    static func sendURL(server: String, text: String, token: String) -> URL? {
        var base = server
        while base.hasSuffix("/") { base.removeLast() }
        guard var parts = URLComponents(string: base + "/send") else { return nil }
        parts.queryItems = [URLQueryItem(name: "text", value: String(text.prefix(2000))),
                            URLQueryItem(name: "token", value: token)]
        // `+` is a space to the server's query reader: spelled out, as the browser does.
        parts.percentEncodedQuery = parts.percentEncodedQuery?.replacingOccurrences(of: "+", with: "%2B")
        return parts.url
    }
}
