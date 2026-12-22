import XCTest
@testable import Homeframe

/// A shared YouTube link goes to the server's "Send to a screen" page (Shared/YouTubeShare.swift).
final class YouTubeShareTests: XCTestCase {
    func testAYouTubeLinkInSharedWordsIsFound() {
        XCTAssertEqual(YouTubeShare.link(in: "Look! https://youtu.be/dQw4w9WgXcQ?si=x."), "https://youtu.be/dQw4w9WgXcQ?si=x")
        XCTAssertEqual(YouTubeShare.link(in: "https://music.youtube.com/playlist?list=PLx"), "https://music.youtube.com/playlist?list=PLx")
        XCTAssertEqual(YouTubeShare.link(in: "www.youtube.com/shorts/dQw4w9WgXcQ"), "www.youtube.com/shorts/dQw4w9WgXcQ")
    }

    func testOtherWordsAreNotALink() {
        XCTAssertNil(YouTubeShare.link(in: "https://example.com/watch?v=dQw4w9WgXcQ"))
        XCTAssertNil(YouTubeShare.link(in: "school flyer: pick up at 3"))
        XCTAssertNil(YouTubeShare.link(in: nil))
    }

    func testTheSendPageCarriesTheWordsAndTheKey() throws {
        let url = try XCTUnwrap(YouTubeShare.sendURL(server: "http://homeframe.test:8080/", text: "Look https://youtu.be/x?a=1&b=2+3", token: "k+y"))
        let parts = try XCTUnwrap(URLComponents(url: url, resolvingAgainstBaseURL: false))
        XCTAssertEqual(parts.path, "/send")
        XCTAssertEqual(parts.queryItems?.first { $0.name == "text" }?.value, "Look https://youtu.be/x?a=1&b=2+3")
        XCTAssertEqual(parts.queryItems?.first { $0.name == "token" }?.value, "k+y")
        XCTAssertFalse(url.absoluteString.contains("+"))
    }
}
