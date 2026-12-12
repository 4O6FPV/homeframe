import Foundation

/// What the Top Shelf shows, written by the app into the app group each time
/// the house changes while it is open, and read by the Top Shelf extension
/// (HomeframeTVTopShelf). The extension asks the server nothing: an Apple TV
/// app is only connected while it is open, so the shelf shows what the app
/// last saw, and leaves out what would be wrong by now (`TopShelfLogic`).
struct TopShelfSnapshot: Codable, Equatable {
    struct Event: Codable, Equatable {
        var title: String
        var start: Date
        var allDay: Bool
        /// A card drawn by the app (a PNG in the group's folder), named here.
        var image: String
    }

    struct Camera: Codable, Equatable {
        var id: String
        var name: String
        /// Its latest frame as the app last saw it (a file in the group's folder).
        var image: String
        var takenAt: Date
    }

    struct Playing: Codable, Equatable {
        var title: String
        var artist: String
        var rooms: String
        var image: String
    }

    var writtenAt = Date(timeIntervalSince1970: 0)
    var events: [Event] = []
    var cameras: [Camera] = []
    var playing: Playing?

    static let fileName = "topshelf"
    static let imageFolder = "topshelf-images"
}

/// The links the Top Shelf's items open the app with (`homeframe-tv://…`).
enum TVLink {
    static let scheme = "homeframe-tv"

    static func url(_ screen: String, item: String? = nil) -> URL? {
        var parts = URLComponents()
        parts.scheme = scheme
        parts.host = screen
        if let item { parts.queryItems = [URLQueryItem(name: "item", value: item)] }
        return parts.url
    }

    /// The screen a link names, and its item ("camera", "front_door").
    static func parse(_ url: URL) -> (screen: String, item: String?)? {
        guard url.scheme == scheme, let host = url.host, !host.isEmpty else { return nil }
        let item = URLComponents(url: url, resolvingAgainstBaseURL: false)?
            .queryItems?.first { $0.name == "item" }?.value
        return (host, item)
    }
}

enum TopShelfLogic {
    /// How long "now playing" is believed after the app last wrote it.
    static let playingFreshFor: TimeInterval = 10 * 60
    /// How long a camera's last frame is worth showing.
    static let cameraFreshFor: TimeInterval = 24 * 3600

    /// The events still ahead (a timed one drops off half an hour after it
    /// starts, an all-day one at the end of its day).
    static func events(_ snapshot: TopShelfSnapshot, now: Date, calendar: Calendar = .current,
                       limit: Int = 5) -> [TopShelfSnapshot.Event] {
        Array(snapshot.events.filter { event in
            if event.allDay {
                let end = calendar.date(byAdding: .day, value: 1, to: calendar.startOfDay(for: event.start))
                return (end ?? event.start) > now
            }
            return event.start > now.addingTimeInterval(-30 * 60)
        }.prefix(limit))
    }

    static func playing(_ snapshot: TopShelfSnapshot, now: Date) -> TopShelfSnapshot.Playing? {
        now.timeIntervalSince(snapshot.writtenAt) <= playingFreshFor ? snapshot.playing : nil
    }

    static func cameras(_ snapshot: TopShelfSnapshot, now: Date) -> [TopShelfSnapshot.Camera] {
        snapshot.cameras.filter { now.timeIntervalSince($0.takenAt) <= cameraFreshFor }
    }

    /// Nothing worth a shelf: the system then shows the app's own Top Shelf picture.
    static func isEmpty(_ snapshot: TopShelfSnapshot, now: Date, calendar: Calendar = .current) -> Bool {
        events(snapshot, now: now, calendar: calendar).isEmpty && playing(snapshot, now: now) == nil
            && cameras(snapshot, now: now).isEmpty
    }
}

/// The shelf's files in the app group (or, in the tests, a folder of their own).
struct TopShelfFiles {
    let directory: URL?

    static var group: TopShelfFiles { TopShelfFiles(directory: AppGroup.directory) }

    var snapshot: TopShelfSnapshot {
        SharedFiles(directory: directory).read(TopShelfSnapshot.self, TopShelfSnapshot.fileName)
            ?? TopShelfSnapshot()
    }

    @discardableResult
    func save(_ snapshot: TopShelfSnapshot) -> Bool {
        SharedFiles(directory: directory).write(snapshot, TopShelfSnapshot.fileName)
    }

    var imageFolder: URL? { directory?.appendingPathComponent(TopShelfSnapshot.imageFolder, isDirectory: true) }

    func imageURL(_ name: String) -> URL? {
        guard !name.isEmpty, !name.contains("/") else { return nil }
        return imageFolder?.appendingPathComponent(name)
    }

    /// Keep a picture under `name`; false when the group has no folder (an unsigned build).
    @discardableResult
    func saveImage(_ data: Data, name: String) -> Bool {
        guard let folder = imageFolder, let url = imageURL(name) else { return false }
        try? FileManager.default.createDirectory(at: folder, withIntermediateDirectories: true)
        return (try? data.write(to: url, options: .atomic)) != nil
    }

    /// Drop the pictures the snapshot no longer names.
    func prune(keeping snapshot: TopShelfSnapshot) {
        guard let folder = imageFolder,
              let names = try? FileManager.default.contentsOfDirectory(atPath: folder.path) else { return }
        let kept = Set(snapshot.events.map(\.image) + snapshot.cameras.map(\.image)
                       + (snapshot.playing.map { [$0.image] } ?? []))
        for name in names where !kept.contains(name) {
            try? FileManager.default.removeItem(at: folder.appendingPathComponent(name))
        }
    }

    func clear() {
        SharedFiles(directory: directory).remove(TopShelfSnapshot.fileName)
        if let folder = imageFolder { try? FileManager.default.removeItem(at: folder) }
    }
}
