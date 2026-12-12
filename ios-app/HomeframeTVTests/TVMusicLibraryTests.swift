import XCTest
@testable import HomeframeTV

final class MusicLibraryTests: XCTestCase {
    /// Six songs, the third playing; the window starts 10 into a queue of 40.
    static let session = """
    {"active": true, "volume": 30, "now": 1000,
     "rooms": [{"id": "den", "name": "Den", "in": true, "available": true, "tv": "den-tv"}],
     "now_playing": {"state": "playing", "title": "C"},
     "queue": {"index": 2, "offset": 10, "total": 40,
               "items": [{"id": "a", "uri": "library://track/a", "title": "A"}, {"id": "b", "title": "B"},
                         {"id": "c", "title": "C"}, {"id": "d", "title": "D"},
                         {"id": "e", "title": "E"}, {"id": "f", "title": "F"}]}}
    """

    static let found = """
    {"ok": true, "response": {
       "artists": [{"media_type": "artist", "uri": "library://artist/1", "name": "Miles Davis", "image": "https://covers.example/miles.jpg"}],
       "albums": [{"media_type": "album", "uri": "library://album/7", "name": "Kind of Blue",
                   "artists": [{"name": "Miles Davis"}], "image": "/api/media/cover?url=x"}],
       "tracks": [{"media_type": "track", "uri": "library://track/1", "name": "So What",
                   "artists": [{"name": "Miles Davis"}, {"name": "Bill Evans"}], "album": {"name": "Kind of Blue"}},
                  {"media_type": "track", "uri": "library://track/1", "name": "So What (again)"},
                  {"name": "No address"}],
       "playlists": [{"media_type": "playlist", "uri": "library://playlist/3", "name": "Sunday", "owner": "Sam"}],
       "radio": [], "podcasts": [{"uri": "x", "name": "Not shown"}]}}
    """

    private var session: MusicSession { MusicSession(json(Self.session))! }
    private var full: TVAccess { TVAccess(json(#"{"music": "full"}"#)) }
    private var guest: TVAccess { TVAccess(json(#"{"music": "queue", "play_next": false}"#)) }
    private let song = MusicItem(type: "track", uri: "library://track/1", name: "So What")
    private let album = MusicItem(type: "album", uri: "library://album/7", name: "Kind of Blue")
    private let list = MusicItem(type: "playlist", uri: "library://playlist/3", name: "Sunday")

    func testTheQueuesWindowIsRead() {
        XCTAssertEqual(session.queue.map(\.id), ["a", "b", "c", "d", "e", "f"])
        XCTAssertEqual(session.queue[0].uri, "library://track/a")
        XCTAssertEqual(session.queueOffset, 10)
        XCTAssertEqual(session.queueTotal, 40)
        XCTAssertEqual(MusicLibrary.queuePosition(session)?.place, 13)
        XCTAssertEqual(MusicLibrary.queuePosition(session)?.total, 40)
        XCTAssertEqual(MusicLibrary.queueStart(session), "d", "the queue opens on the next song")
        // An older server names no window: the list is the whole queue.
        let plain = MusicSession(json(MusicLogicTests.session))!
        XCTAssertEqual(plain.queueTotal, 3)
        XCTAssertEqual(plain.queueOffset, 0)
        XCTAssertNil(MusicLibrary.queuePosition(MusicSession()))
        XCTAssertNil(MusicLibrary.queueStart(MusicSession()))
    }

    func testWhatASongInTheQueueOffers() {
        XCTAssertEqual(MusicLibrary.queueActions(session, index: 2, access: full), [], "the song playing: nothing")
        XCTAssertEqual(MusicLibrary.queueActions(session, index: 3, access: full), [.play, .down, .remove],
                       "already next, and above it is the song playing")
        XCTAssertEqual(MusicLibrary.queueActions(session, index: 4, access: full), [.play, .next, .up, .down, .remove])
        XCTAssertEqual(MusicLibrary.queueActions(session, index: 5, access: full), [.play, .next, .up, .remove])
        XCTAssertEqual(MusicLibrary.queueActions(session, index: 0, access: full), [.play, .next, .down, .remove])
        XCTAssertEqual(MusicLibrary.queueActions(session, index: 4, access: guest), [], "a guest's TV only looks")
        XCTAssertEqual(MusicLibrary.queueActions(session, index: 9, access: full), [])
    }

    func testWhatTheQueueSends() {
        XCTAssertEqual(MusicLibrary.moveTarget(session, index: 4, action: .up), 3)
        XCTAssertEqual(MusicLibrary.moveTarget(session, index: 4, action: .down), 5)
        XCTAssertEqual(MusicLibrary.moveTarget(session, index: 5, action: .next), 3, "after the song playing")
        XCTAssertEqual(MusicLibrary.moveTarget(session, index: 0, action: .next), 2, "from before it: its place")
        XCTAssertNil(MusicLibrary.moveTarget(session, index: 5, action: .down))
        XCTAssertNil(MusicLibrary.moveTarget(session, index: 0, action: .up))
        XCTAssertNil(MusicLibrary.moveTarget(session, index: 3, action: .next), "it is next already")
        XCTAssertNil(MusicLibrary.moveTarget(session, index: 3, action: .play))

        let play = J(MusicLibrary.queueBody(session, index: 4, action: .play))
        XCTAssertEqual(play["action"].str, "play_index")
        XCTAssertEqual(play["item_id"].str, "e")
        let move = J(MusicLibrary.queueBody(session, index: 5, action: .next))
        XCTAssertEqual(move["action"].str, "move")
        XCTAssertEqual(move["item_id"].str, "f")
        XCTAssertEqual(move["to"].int, 3)
        XCTAssertEqual(J(MusicLibrary.queueBody(session, index: 1, action: .remove))["action"].str, "remove")
        XCTAssertNil(MusicLibrary.queueBody(session, index: 5, action: .down))
        XCTAssertNil(MusicLibrary.queueBody(session, index: 12, action: .play))
        XCTAssertEqual(J(MusicLibrary.clearBody)["action"].str, "clear")
        XCTAssertFalse(J(MusicLibrary.clearBody)["item_id"].exists)
    }

    func testASearchIsAskedThroughTheServer() {
        let asked = J(MusicLibrary.searchMessage(entry: "entry1", query: "  miles davis \n"))
        XCTAssertEqual(asked["type"].str, "ha_call")
        XCTAssertEqual(asked["domain"].str, "music_assistant")
        XCTAssertEqual(asked["service"].str, "search")
        XCTAssertEqual(asked["return_response"].bool, true)
        XCTAssertEqual(asked["service_data"]["config_entry_id"].str, "entry1")
        XCTAssertEqual(asked["service_data"]["name"].str, "miles davis")
        XCTAssertEqual(asked["service_data"]["limit"].int, 12)
        XCTAssertNil(MusicLibrary.searchMessage(entry: "", query: "miles"), "no Music Assistant: nothing to ask")
        XCTAssertNil(MusicLibrary.searchMessage(entry: "entry1", query: "   "))
    }

    func testASearchsAnswerIsReadInItsOrder() {
        let groups = MusicLibrary.groups(json(Self.found))!
        XCTAssertEqual(groups.map(\.id), ["playlists", "artists", "albums", "tracks"], "an empty row is left out")
        XCTAssertEqual(groups[3].items.map(\.name), ["So What"], "once each, and nothing without an address")
        XCTAssertEqual(groups[3].items[0].subtitle, "Miles Davis, Bill Evans · Kind of Blue")
        XCTAssertEqual(groups[3].items[0].type, "track")
        XCTAssertEqual(groups[0].items[0].subtitle, "Sam")
        XCTAssertEqual(groups[2].items[0].image, "/api/media/cover?url=x")
        XCTAssertEqual(MusicLibrary.groups(json(#"{"ok": true, "response": {}}"#)), [])
        XCTAssertNil(MusicLibrary.groups(json(#"{"ok": false, "error": "not this TV's"}"#)))
        XCTAssertNil(MusicLibrary.groups(nil))
    }

    func testCoversAreTheServersOrTheirOwnAddress() {
        XCTAssertEqual(MusicLibrary.coverURL(hub: "http://192.0.2.7:8520/", image: "/api/media/cover?url=x")?.absoluteString,
                       "http://192.0.2.7:8520/api/media/cover?url=x")
        XCTAssertEqual(MusicLibrary.coverURL(hub: "http://192.0.2.7:8520", image: "https://covers.example/a.jpg")?.absoluteString,
                       "https://covers.example/a.jpg")
        XCTAssertNil(MusicLibrary.coverURL(hub: "http://192.0.2.7:8520", image: nil))
        XCTAssertNil(MusicLibrary.coverURL(hub: "http://192.0.2.7:8520", image: " "))
    }

    func testWhatAResultOffers() {
        // Music mode on: into its one queue.
        XCTAssertEqual(MusicLibrary.picks(list, session: session, access: full, speaker: "media_player.den"),
                       [.session("play"), .session("next"), .session("add")])
        // Off: on this room's speaker; a playlist only plays.
        XCTAssertEqual(MusicLibrary.picks(list, session: nil, access: full, speaker: "media_player.den"),
                       [.speaker("media_player.den", enqueue: "replace")])
        XCTAssertEqual(MusicLibrary.picks(album, session: MusicSession(), access: full, speaker: "media_player.den"),
                       [.speaker("media_player.den", enqueue: "replace"), .speaker("media_player.den", enqueue: "next"),
                        .speaker("media_player.den", enqueue: "add")])
        XCTAssertEqual(MusicLibrary.picks(song, session: nil, access: full, speaker: ""), [])
        XCTAssertEqual(MusicLibrary.whyNot(song, session: nil, access: full), .noSpeaker)
    }

    func testAGuestsTVAddsSongsOnly() {
        XCTAssertEqual(MusicLibrary.picks(song, session: session, access: guest, speaker: "media_player.den"),
                       [.session("add")])
        let mayNext = TVAccess(json(#"{"music": "queue", "play_next": true}"#))
        XCTAssertEqual(MusicLibrary.picks(song, session: session, access: mayNext, speaker: ""),
                       [.session("add"), .session("next")])
        XCTAssertEqual(MusicLibrary.picks(album, session: session, access: guest, speaker: ""), [])
        XCTAssertEqual(MusicLibrary.whyNot(album, session: session, access: guest), .songsOnly)
        XCTAssertEqual(MusicLibrary.picks(song, session: nil, access: guest, speaker: "media_player.den"), [],
                       "never on a speaker of its own")
        XCTAssertEqual(MusicLibrary.whyNot(song, session: nil, access: guest), .notPlaying)
        let none = TVAccess(json(#"{"music": "none"}"#))
        XCTAssertEqual(MusicLibrary.picks(song, session: session, access: none, speaker: ""), [])
        XCTAssertEqual(MusicLibrary.whyNot(song, session: session, access: none), .notAllowed)
        // An older server says nothing about playing next: it may.
        XCTAssertTrue(TVAccess(json(#"{"music": "queue"}"#)).musicPlayNext)
        XCTAssertFalse(guest.musicPlayNext)
        XCTAssertTrue(guest.musicCanAdd)
        XCTAssertFalse(full.musicCanAdd)
    }

    func testWhatPlayingSends() {
        let onSpeaker = J(MusicLibrary.playMessage(album, speaker: "media_player.den", enqueue: "next"))
        XCTAssertEqual(onSpeaker["domain"].str, "music_assistant")
        XCTAssertEqual(onSpeaker["service"].str, "play_media")
        XCTAssertEqual(onSpeaker["service_data"]["entity_id"].str, "media_player.den")
        XCTAssertEqual(onSpeaker["service_data"]["media_id"].str, "library://album/7")
        XCTAssertEqual(onSpeaker["service_data"]["media_type"].str, "album")
        XCTAssertEqual(onSpeaker["service_data"]["enqueue"].str, "next")
        let body = J(MusicLibrary.playBody(uri: "library://track/1", enqueue: "add"))
        XCTAssertEqual(body["uri"].str, "library://track/1")
        XCTAssertEqual(body["enqueue"].str, "add")
        XCTAssertEqual(MusicLibrary.addedPosition(Data(#"{"active": true, "added": {"position": 3, "in_line": 2}}"#.utf8)), 3)
        XCTAssertNil(MusicLibrary.addedPosition(Data(#"{"active": true}"#.utf8)))
        XCTAssertNil(MusicLibrary.addedPosition(Data(#"{"added": {"position": 0}}"#.utf8)))
    }

    func testWhereSelectPlaysOutsideMusicMode() {
        var config = TVConfig()
        config.musicPlayers = ["media_player.tv_bar", "media_player.kitchen", "media_player.den"]
        let all = states(entity("media_player.tv_bar", "playing", ["media_title": "TV"]),
                         entity("media_player.kitchen", "idle"),
                         entity("media_player.den", "playing", ["media_title": "So What"]))
        XCTAssertEqual(MusicLibrary.defaultSpeaker(config, states: all), "media_player.den", "whatever is playing")
        let quiet = states(entity("media_player.tv_bar", "playing", ["media_title": "TV"]),
                           entity("media_player.kitchen", "idle"))
        XCTAssertEqual(MusicLibrary.defaultSpeaker(config, states: quiet), "media_player.kitchen",
                       "else the first that is not the TV's own sound")
        config.musicPlayer = "media_player.study"
        XCTAssertEqual(MusicLibrary.defaultSpeaker(config, states: all), "media_player.study", "this room's own first")
        XCTAssertEqual(MusicLibrary.defaultSpeaker(TVConfig(), states: [:]), "")
    }
}
