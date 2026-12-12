import SwiftUI
import TVServices
import UIKit

/// Writes what the Top Shelf shows (TVShared/TopShelfData.swift) into the app
/// group whenever the house changes while the app is open: the next events and
/// what is playing as cards drawn here, and each camera's latest frame. Needs
/// the app group, so a signed build (the simulator's own signing is enough).
@MainActor
final class TopShelfWriter {
    private let files: TopShelfFiles
    private var pending: Task<Void, Never>?
    private var lastCameras = Date.distantPast
    private var cameras: [TopShelfSnapshot.Camera] = []
    private var lastWritten: TopShelfSnapshot?
    /// Seconds between rounds of camera frames.
    private let cameraEvery: TimeInterval = 5 * 60

    init(files: TopShelfFiles) {
        self.files = files
    }

    /// Soon, once: the house changes many times a second while it connects.
    func update(from house: TVHouse) {
        guard files.directory != nil, pending == nil else { return }
        pending = Task { [weak self, weak house] in
            try? await Task.sleep(nanoseconds: 3 * 1_000_000_000)
            guard let self, let house else { return }
            self.pending = nil
            await self.write(house)
        }
    }

    func clear() {
        pending?.cancel()
        pending = nil
        cameras = []
        lastWritten = nil
        files.clear()
        TVTopShelfContentProvider.topShelfContentDidChange()
    }

    private func write(_ house: TVHouse) async {
        let now = Date()
        var snapshot = TopShelfSnapshot(writtenAt: now)
        for event in HomeLogic.upNext(house.events, hide: house.config.calendarHide, now: now, limit: 5) {
            let name = "event-\(TopShelfCards.key(event.id)).png"
            if !exists(name), let data = TopShelfCards.render(TopShelfEventCard(
                title: HomeLogic.title(event), when: TVFormat.when(event, now: now))) {
                files.saveImage(data, name: name)
            }
            snapshot.events.append(.init(title: HomeLogic.title(event), start: event.start,
                                         allDay: event.allDay, image: name))
        }
        if let card = house.nowPlaying(now: now), card.playing {
            let name = "playing-\(TopShelfCards.key(card.title + "|" + card.artist)).png"
            if !exists(name) {
                var cover: UIImage?
                if let url = house.server.url(path: card.image), let data = await house.server.image(url) {
                    cover = UIImage(data: data)
                }
                if let data = TopShelfCards.render(TopShelfPlayingCard(
                    title: card.title, artist: card.artist, rooms: card.rooms.joined(separator: " + "),
                    cover: cover)) {
                    files.saveImage(data, name: name)
                }
            }
            snapshot.playing = .init(title: card.title, artist: card.artist,
                                     rooms: card.rooms.joined(separator: " + "), image: name)
        }
        if now.timeIntervalSince(lastCameras) >= cameraEvery {
            lastCameras = now
            var seen: [TopShelfSnapshot.Camera] = []
            for camera in house.config.cameras.prefix(6) {
                guard let url = house.snapshotURL(camera, height: 540),
                      let data = await house.server.image(url),
                      // Kept as JPEG: the shelf's pictures are read by the system, not by this app.
                      let jpeg = UIImage(data: data)?.jpegData(compressionQuality: 0.8) else { continue }
                let name = "camera-\(TopShelfCards.key(camera)).jpg"
                if files.saveImage(jpeg, name: name) {
                    seen.append(.init(id: camera, name: house.cameraName(camera), image: name, takenAt: Date()))
                }
            }
            // A camera that did not answer this round keeps its last frame and its time.
            let fresh = Set(seen.map(\.id))
            cameras = seen + cameras.filter { !fresh.contains($0.id) && house.config.cameras.contains($0.id) }
        }
        snapshot.cameras = cameras
        var compared = snapshot
        compared.writtenAt = lastWritten?.writtenAt ?? compared.writtenAt
        let changed = compared != lastWritten
        files.save(snapshot)
        lastWritten = snapshot
        if changed {
            files.prune(keeping: snapshot)
            TVTopShelfContentProvider.topShelfContentDidChange()
        }
    }

    private func exists(_ name: String) -> Bool {
        files.imageURL(name).map { FileManager.default.fileExists(atPath: $0.path) } ?? false
    }
}

enum TopShelfCards {
    /// A file name's stable part for some words (not `hashValue`, which changes each launch).
    static func key(_ text: String) -> String {
        var hash: UInt64 = 0xcbf29ce484222325
        for byte in text.utf8 {
            hash ^= UInt64(byte)
            hash = hash &* 0x100000001b3
        }
        return String(hash, radix: 16)
    }

    /// A card as a PNG, 16:9 at the size the shelf draws it.
    @MainActor static func render<Card: View>(_ card: Card) -> Data? {
        let renderer = ImageRenderer(content: card.frame(width: 800, height: 450))
        renderer.scale = 1
        return renderer.uiImage?.pngData()
    }
}

/// An event on the Top Shelf: when, large, and what.
struct TopShelfEventCard: View {
    let title: String
    let when: String

    var body: some View {
        ZStack(alignment: .bottomLeading) {
            LinearGradient(colors: [Color(red: 0.10, green: 0.13, blue: 0.18), Theme.paper],
                           startPoint: .topLeading, endPoint: .bottomTrailing)
            VStack(alignment: .leading, spacing: 10) {
                Image(systemName: "calendar").font(.system(size: 54)).foregroundStyle(Theme.accent)
                Spacer()
                Text(when).font(.system(size: 40, weight: .semibold)).foregroundStyle(Theme.accent)
                Text(title).font(.system(size: 58, weight: .light)).foregroundStyle(.white)
                    .lineLimit(2).minimumScaleFactor(0.7)
            }
            .padding(44)
        }
    }
}

/// What is playing, on the Top Shelf.
struct TopShelfPlayingCard: View {
    let title: String
    let artist: String
    let rooms: String
    let cover: UIImage?

    var body: some View {
        ZStack {
            LinearGradient(colors: [Color(red: 0.30, green: 0.24, blue: 0.10), Color(red: 0.05, green: 0.07, blue: 0.10)],
                           startPoint: .topTrailing, endPoint: .bottomLeading)
            HStack(spacing: 36) {
                Group {
                    if let cover {
                        Image(uiImage: cover).resizable().aspectRatio(contentMode: .fill)
                    } else {
                        ZStack {
                            Color.white.opacity(0.12)
                            Image(systemName: "music.note").font(.system(size: 90)).foregroundStyle(.white.opacity(0.5))
                        }
                    }
                }
                .frame(width: 280, height: 280)
                .clipShape(RoundedRectangle(cornerRadius: 22, style: .continuous))
                VStack(alignment: .leading, spacing: 10) {
                    Text(rooms.uppercased()).font(.system(size: 26, weight: .semibold))
                        .foregroundStyle(.white.opacity(0.7)).lineLimit(1)
                    Text(title).font(.system(size: 54, weight: .light)).foregroundStyle(.white)
                        .lineLimit(2).minimumScaleFactor(0.7)
                    Text(artist).font(.system(size: 36)).foregroundStyle(.white.opacity(0.85)).lineLimit(1)
                }
                Spacer(minLength: 0)
            }
            .padding(44)
        }
    }
}
