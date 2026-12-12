import Foundation

/// Music mode's session as the server keeps and pushes it (docs/MUSIC-MODE.md;
/// tv-app/app MusicModeLogic.kt has the same shapes).
struct MusicRoom: Equatable, Identifiable {
    var id: String
    var name: String
    var inSession: Bool
    var available: Bool
    var tv: String?
    var volume: Int?
    var muted: Bool
}

struct MusicTrack: Equatable, Identifiable {
    var id: String
    var uri = ""
    var title: String
    var artist: String
    var album: String
    var image: String?
    var duration: Double
}

struct MusicNowPlaying: Equatable {
    var state: String
    var uri: String
    var title: String
    var artist: String
    var album: String
    var image: String?
    var duration: Double
    var position: Double
    /// The server's clock (seconds) when `position` was read.
    var positionAt: Double

    var playing: Bool { state == "playing" }
}

struct MusicSession: Equatable {
    var active = false
    var rooms: [MusicRoom] = []
    var volume = 0
    var nowPlaying: MusicNowPlaying?
    /// The playing item's place in `queue` (-1 outside it). `queue` is a
    /// window of the whole queue: it starts `queueOffset` in, of `queueTotal`.
    var queueIndex = -1
    var queue: [MusicTrack] = []
    var queueOffset = 0
    var queueTotal = 0
    var shuffle = false
    var `repeat` = "off"
    /// The server's clock (seconds) when this state was sent.
    var now: Double = 0

    init() {}

    init?(_ s: J) {
        guard s.raw is [String: Any] else { return nil }
        active = s["active"].bool ?? false
        rooms = s["rooms"].array.map { room in
            MusicRoom(id: room["id"].str, name: room["name"].str, inSession: room["in"].bool ?? false,
                      available: room["available"].bool ?? true, tv: room["tv"].string,
                      volume: room["volume"].int, muted: room["muted"].bool ?? false)
        }
        volume = s["volume"].int ?? 0
        let np = s["now_playing"]
        if np.exists {
            nowPlaying = MusicNowPlaying(
                state: np["state"].string ?? "idle", uri: np["uri"].str, title: np["title"].str,
                artist: np["artist"].str, album: np["album"].str, image: np["image"].string,
                duration: np["duration"].number ?? 0, position: np["position"].number ?? 0,
                positionAt: np["position_at"].number ?? 0)
        }
        queueIndex = s["queue"]["index"].int ?? -1
        queue = s["queue"]["items"].array.map { item in
            MusicTrack(id: item["id"].str, uri: item["uri"].str, title: item["title"].str,
                       artist: item["artist"].str, album: item["album"].str, image: item["image"].string,
                       duration: item["duration"].number ?? 0)
        }
        queueOffset = s["queue"]["offset"].int ?? 0
        queueTotal = s["queue"]["total"].int ?? queue.count
        shuffle = s["shuffle"].bool ?? false
        `repeat` = s["repeat"].string ?? "off"
        now = s["now"].number ?? 0
    }
}

/// What the server told this TV over its socket about music mode.
enum MusicDirective: Equatable {
    case state(MusicSession)
    case open
    case close
}

enum MusicLogic {
    static let volumeStep = 3

    /// A socket message as a music mode directive, or nil when it is something
    /// else. A message of its own type, or the same three as a `command` action.
    static func directive(_ message: J) -> MusicDirective? {
        let type = message["type"].str
        let kind = type == "command" ? message["action"].str : type
        let body = type == "command" ? message["data"] : message
        switch kind {
        case "music_mode": return MusicSession(body["state"]).map(MusicDirective.state)
        case "music_mode_open": return .open
        case "music_mode_close": return .close
        default: return nil
        }
    }

    /// A reply that carries the new session (an `active` field), applied at once.
    static func replySession(_ reply: J) -> MusicSession? {
        reply["active"].bool == nil ? nil : MusicSession(reply)
    }

    /// The next `count` in the queue after the one playing.
    static func upNext(_ session: MusicSession, count: Int = 4) -> [MusicTrack] {
        let items = session.queue
        let rest = items.indices.contains(session.queueIndex)
            ? Array(items.dropFirst(session.queueIndex + 1)) : items
        return Array(rest.prefix(count))
    }

    /// The rooms the session plays in, by name.
    static func roomNames(_ session: MusicSession) -> [String] {
        session.rooms.filter(\.inSession).map(\.name)
    }

    /// This TV's room in the session (the room whose `tv` is this TV), or nil.
    static func myRoom(_ session: MusicSession?, tvId: String) -> MusicRoom? {
        tvId.isEmpty ? nil : session?.rooms.first { $0.tv == tvId }
    }

    static func stepVolume(_ level: Int, up: Bool, step: Int = volumeStep) -> Int {
        min(100, max(0, level + (up ? step : -step)))
    }

    /// Where the track is now (seconds): the last report plus the time since,
    /// while playing; never past the end. `offset`: the server's clock minus
    /// this box's, in seconds (`clockOffset`).
    static func livePosition(_ np: MusicNowPlaying, now: Date, offset: Double) -> Double {
        let serverNow = now.timeIntervalSince1970 + offset
        let moved = np.playing && np.positionAt > 0 ? max(0, serverNow - np.positionAt) : 0
        let position = np.position + moved
        return np.duration > 0 ? min(max(0, position), np.duration) : max(0, position)
    }

    /// The server's clock minus this box's, from a state's `now` at `received`.
    static func clockOffset(serverNow: Double, received: Date) -> Double {
        serverNow > 0 ? serverNow - received.timeIntervalSince1970 : 0
    }

    /// "3:07", "1:02:45".
    static func clock(_ seconds: Double) -> String {
        let total = Int(max(0, seconds).rounded(.down))
        let (h, m, s) = (total / 3600, total % 3600 / 60, total % 60)
        return h > 0 ? String(format: "%d:%02d:%02d", h, m, s) : String(format: "%d:%02d", m, s)
    }

    // MARK: what the TV sends (`POST /api/music/mode/...`, backend api/music_mode.py)

    static func transportBody(_ action: String) -> [String: Any] { ["action": action] }
    static func startBody(room: String?) -> [String: Any] {
        ["rooms": room.map { [$0] as Any } ?? "all"]
    }
    static func roomsBody(_ room: MusicRoom) -> [String: Any] {
        room.inSession ? ["add": [String](), "remove": [room.id]] : ["add": [room.id], "remove": [String]()]
    }
    static func volumeBody(_ level: Int, room: String? = nil) -> [String: Any] {
        var body: [String: Any] = ["level": level]
        if let room { body["room"] = room }
        return body
    }
    static func nextRepeat(_ current: String) -> String {
        switch current {
        case "off": return "all"
        case "all": return "one"
        default: return "off"
        }
    }

    /// Why the server refused, in its own words when it gave some
    /// (`{"detail": {"error": …}}`, or a plain `detail`).
    static func errorText(_ body: Data) -> String? {
        let answer = J(data: body)
        for words in [answer["detail"]["error"].string, answer["detail"].string, answer["error"].string] {
            if let words, !words.isEmpty { return words }
        }
        return nil
    }

    // MARK: outside music mode: the speakers themselves

    /// A speaker that is only passing the TV's own sound along.
    static func isTvAudio(_ player: EntityState) -> Bool {
        let title = (player.text("media_title") ?? "").trimmingCharacters(in: .whitespaces).lowercased()
        return ["tv audio", "tv", "line-in", "line in"].contains(title)
    }

    static func speakerName(_ player: EntityState) -> String {
        let name = player.name
        return name.hasSuffix(" Speaker") ? String(name.dropLast(8)) : name
    }

    /// What the music card shows with no session on: the playing (or paused)
    /// speaker, this room's own first (MusicUi.kt `musicLeader`).
    static func leader(_ config: TVConfig, states: [String: EntityState]) -> EntityState? {
        let players = config.speakers.compactMap { states[$0] }.filter { !isTvAudio($0) }
        return players.first { $0.state == "playing" }
            ?? players.first { $0.state == "paused" && $0.attrs["media_title"] != nil }
    }
}

/// What is playing, wherever it comes from: music mode's session when one is
/// on, else the speaker Home Assistant says is playing.
struct NowPlayingCard: Equatable {
    enum Source: Equatable {
        case session
        case speaker(String)
    }

    var source: Source
    var title: String
    var artist: String
    var rooms: [String]
    var playing: Bool
    /// A path on the server (music mode's cover) or Home Assistant's own
    /// picture path; only the first is drawn (the TV holds no Home Assistant address).
    var image: String?

    static func from(session: MusicSession?, config: TVConfig, states: [String: EntityState],
                     now: Date) -> NowPlayingCard? {
        if let session, session.active, let np = session.nowPlaying, !np.title.isEmpty {
            return NowPlayingCard(source: .session, title: np.title, artist: np.artist,
                                  rooms: MusicLogic.roomNames(session), playing: np.playing,
                                  image: np.image)
        }
        guard let player = MusicLogic.leader(config, states: states),
              let title = player.text("media_title") else { return nil }
        // Paused for more than half an hour (left overnight): not "now playing" any more.
        if player.state != "playing", player.changed > 0,
           now.timeIntervalSince1970 - player.changed > 1800 { return nil }
        let group = (player.attrs["group_members"] as? [Any])?.compactMap { $0 as? String } ?? []
        let rooms = (group.isEmpty ? [player.id] : group).compactMap { states[$0] }
            .map(MusicLogic.speakerName)
        return NowPlayingCard(source: .speaker(player.id), title: title,
                              artist: player.text("media_artist") ?? "",
                              rooms: rooms.isEmpty ? [MusicLogic.speakerName(player)] : rooms,
                              playing: player.state == "playing", image: nil)
    }
}
