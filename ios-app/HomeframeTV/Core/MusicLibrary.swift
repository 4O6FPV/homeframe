import Foundation

/// Something in the music library: a playlist, an artist, an album, a song or
/// a radio station, as Music Assistant names it through Home Assistant
/// (tv-app/app MusicLibrary.kt `MusicItem`).
struct MusicItem: Equatable, Identifiable {
    var type: String
    var uri: String
    var name: String
    /// Its artists, album and owner, whichever it has.
    var subtitle: String
    var image: String?

    var id: String { uri }

    init(type: String, uri: String, name: String, subtitle: String = "", image: String? = nil) {
        self.type = type
        self.uri = uri
        self.name = name
        self.subtitle = subtitle
        self.image = image
    }

    /// One item of an answer; nil without a `uri` (nothing could play it).
    init?(_ o: J) {
        guard let uri = o["uri"].string, !uri.isEmpty else { return nil }
        let artists = o["artists"].array.compactMap { $0["name"].string }.joined(separator: ", ")
        let parts = [artists, o["album"]["name"].str, o["owner"].str].filter { !$0.isEmpty }
        self.init(type: o["media_type"].string ?? "track", uri: uri, name: o["name"].str,
                  subtitle: parts.joined(separator: " · "), image: o["image"].string)
    }
}

/// One row of a search's results: every playlist found, every artist, and so on.
struct MusicGroup: Equatable, Identifiable {
    /// The answer's own key: `playlists`, `artists`, `albums`, `tracks`, `radio`.
    var id: String
    var items: [MusicItem]
}

/// What Select on a search result can do.
enum MusicPick: Equatable {
    /// Into music mode's one queue (`POST /api/music/mode/play`): `play`, `next` or `add`.
    case session(String)
    /// On a speaker, outside music mode (`music_assistant.play_media`): `replace`, `next` or `add`.
    case speaker(String, enqueue: String)
}

/// What Select on a song in the queue can do (MusicModeLogic.kt `queueActions`).
enum QueueAction: String, Equatable {
    case play, next, up, down, remove
}

/// The music library and music mode's queue: search through Music Assistant
/// (the server passes `music_assistant.search` on for a TV, tv/ha_proxy.py),
/// and the queue's own commands (`POST /api/music/mode/queue`).
enum MusicLibrary {
    static let searchLimit = 12
    /// The answer's groups, in the order they are shown.
    static let groupOrder = ["playlists", "artists", "albums", "tracks", "radio"]

    // MARK: search

    /// The `ha_call` that searches the library; nil with nothing to ask or no
    /// Music Assistant to ask.
    static func searchMessage(entry: String, query: String) -> [String: Any]? {
        let words = query.trimmingCharacters(in: .whitespacesAndNewlines)
        guard !entry.isEmpty, !words.isEmpty else { return nil }
        return ["type": "ha_call", "domain": "music_assistant", "service": "search",
                "service_data": ["config_entry_id": entry, "name": words, "limit": searchLimit],
                "return_response": true]
    }

    /// The server's answer (`ha_result`) as rows; nil when the search failed,
    /// empty when it found nothing. An item is shown once per row.
    static func groups(_ answer: J?) -> [MusicGroup]? {
        guard let answer, answer["ok"].bool == true else { return nil }
        let response = answer["response"]
        return groupOrder.compactMap { key in
            var seen = Set<String>()
            let items = response[key].array.compactMap(MusicItem.init).filter { seen.insert($0.uri).inserted }
            return items.isEmpty ? nil : MusicGroup(id: key, items: items)
        }
    }

    /// The `ha_call` that plays `item` on a speaker, outside music mode.
    static func playMessage(_ item: MusicItem, speaker: String, enqueue: String) -> [String: Any] {
        ["type": "ha_call", "domain": "music_assistant", "service": "play_media",
         "service_data": ["entity_id": speaker, "media_id": item.uri, "media_type": item.type,
                          "enqueue": enqueue]]
    }

    /// Where Select plays outside music mode: this room's speaker, else
    /// whatever is playing, else the first speaker that is not the TV's own
    /// sound (MusicLibrary.kt `defaultSpeaker`).
    static func defaultSpeaker(_ config: TVConfig, states: [String: EntityState]) -> String {
        if !config.musicPlayer.isEmpty { return config.musicPlayer }
        if let leader = MusicLogic.leader(config, states: states) { return leader.id }
        return config.musicPlayers.first { id in states[id].map { !MusicLogic.isTvAudio($0) } ?? false } ?? ""
    }

    /// What Select offers on a search result (MusicLibrary.kt `MusicItemMenu`).
    /// With music mode on, into its one queue; a guest's TV adds songs only,
    /// one at a time. With it off, on this room's speaker. Empty: nothing
    /// (`whyNot` says why).
    static func picks(_ item: MusicItem, session: MusicSession?, access: TVAccess, speaker: String) -> [MusicPick] {
        let active = session?.active == true
        if !access.musicFull {
            guard active, access.musicCanAdd, item.type == "track" else { return [] }
            return access.musicPlayNext ? [.session("add"), .session("next")] : [.session("add")]
        }
        if active { return [.session("play"), .session("next"), .session("add")] }
        guard !speaker.isEmpty else { return [] }
        var out: [MusicPick] = [.speaker(speaker, enqueue: "replace")]
        if item.type == "track" || item.type == "album" {
            out += [.speaker(speaker, enqueue: "next"), .speaker(speaker, enqueue: "add")]
        }
        return out
    }

    enum Refusal: Equatable {
        /// A guest's TV with no music mode on.
        case notPlaying
        /// A guest's TV and something that is not a song.
        case songsOnly
        /// A TV that may not add at all.
        case notAllowed
        /// No speaker to play on.
        case noSpeaker
    }

    /// Why `picks` is empty for `item`.
    static func whyNot(_ item: MusicItem, session: MusicSession?, access: TVAccess) -> Refusal {
        if access.musicFull { return .noSpeaker }
        if !access.musicCanAdd { return .notAllowed }
        return session?.active == true ? .songsOnly : .notPlaying
    }

    static func playBody(uri: String, enqueue: String) -> [String: Any] {
        ["uri": uri, "enqueue": enqueue]
    }

    /// A guest's add answered: its place in line (the reply's `added.position`), when the server said.
    static func addedPosition(_ reply: Data) -> Int? {
        let position = J(data: reply)["added"]["position"].int
        return position.flatMap { $0 > 0 ? $0 : nil }
    }

    /// A cover as an address: the server's own path (`/api/media/cover?…`) on
    /// the server, a full address as it is (MusicModeLogic.kt `coverUrl`).
    static func coverURL(hub: String, image: String?) -> URL? {
        guard let image, !image.trimmingCharacters(in: .whitespaces).isEmpty else { return nil }
        if image.hasPrefix("http") { return URL(string: image) }
        var base = hub
        while base.hasSuffix("/") { base.removeLast() }
        return URL(string: base + (image.hasPrefix("/") ? image : "/" + image))
    }

    // MARK: the queue

    /// What can be done to the item at `index` of the queue's window: nothing
    /// to the song playing now, and nothing from a TV that may not change the music.
    static func queueActions(_ session: MusicSession, index: Int, access: TVAccess) -> [QueueAction] {
        let items = session.queue
        guard access.musicFull, items.indices.contains(index) else { return [] }
        let current = session.queueIndex
        if index == current { return [] }
        var out: [QueueAction] = [.play]
        if items.indices.contains(current), index != current + 1 { out.append(.next) }
        if index > 0, index - 1 != current { out.append(.up) }
        if index < items.count - 1 { out.append(.down) }
        out.append(.remove)
        return out
    }

    /// Where `move` puts the item at `index` for `action`, within the window; nil if nowhere.
    static func moveTarget(_ session: MusicSession, index: Int, action: QueueAction) -> Int? {
        let count = session.queue.count
        let current = session.queueIndex
        let to: Int
        switch action {
        case .up: to = index - 1
        case .down: to = index + 1
        case .next:
            guard (0..<count).contains(current) else { return nil }
            to = index > current ? current + 1 : current
        default: return nil
        }
        return (0..<count).contains(to) && to != index ? to : nil
    }

    /// The body of `POST /api/music/mode/queue` for `action` on the item at
    /// `index`; nil when there is nothing to send.
    static func queueBody(_ session: MusicSession, index: Int, action: QueueAction) -> [String: Any]? {
        guard session.queue.indices.contains(index) else { return nil }
        let id = session.queue[index].id
        switch action {
        case .play: return ["action": "play_index", "item_id": id]
        case .remove: return ["action": "remove", "item_id": id]
        case .next, .up, .down:
            guard let to = moveTarget(session, index: index, action: action) else { return nil }
            return ["action": "move", "item_id": id, "to": to]
        }
    }

    static let clearBody: [String: Any] = ["action": "clear"]

    /// The playing item's place in the whole queue ("3 of 24" is 3 and 24), or nil when it is not known.
    static func queuePosition(_ session: MusicSession?) -> (place: Int, total: Int)? {
        guard let session, session.queueIndex >= 0, session.queueTotal > 0 else { return nil }
        return (session.queueOffset + session.queueIndex + 1, session.queueTotal)
    }

    /// The row the queue opens on: the next song, else the one playing, else the first.
    static func queueStart(_ session: MusicSession) -> String? {
        let items = session.queue
        let current = session.queueIndex
        if items.indices.contains(current + 1) { return items[current + 1].id }
        if items.indices.contains(current) { return items[current].id }
        return items.first?.id
    }
}
