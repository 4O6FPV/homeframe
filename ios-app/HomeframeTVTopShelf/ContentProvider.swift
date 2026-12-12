import TVServices

/// The Top Shelf: what is next on the calendar, what is playing and the
/// cameras' latest frames, as the app last saw them (TVShared/TopShelfData.swift).
/// Each item opens the app on its screen.
final class ContentProvider: TVTopShelfContentProvider {
    override func loadTopShelfContent() async -> TVTopShelfContent? {
        let files = TopShelfFiles.group
        let snapshot = files.snapshot
        let now = Date()
        if TopShelfLogic.isEmpty(snapshot, now: now) { return nil }
        var sections: [TVTopShelfItemCollection<TVTopShelfSectionedItem>] = []

        var first: [TVTopShelfSectionedItem] = []
        if let playing = TopShelfLogic.playing(snapshot, now: now) {
            let item = TVTopShelfSectionedItem(identifier: "playing")
            item.title = playing.artist.isEmpty ? playing.title : "\(playing.title) · \(playing.artist)"
            item.imageShape = .hdtv
            if let image = files.imageURL(playing.image) { item.setImageURL(image, for: .screenScale1x) }
            if let link = TVLink.url("music") {
                item.displayAction = TVTopShelfAction(url: link)
                item.playAction = TVTopShelfAction(url: link)
            }
            first.append(item)
        }
        for (index, event) in TopShelfLogic.events(snapshot, now: now).enumerated() {
            let item = TVTopShelfSectionedItem(identifier: "event-\(index)")
            item.title = event.title
            item.imageShape = .hdtv
            if let image = files.imageURL(event.image) { item.setImageURL(image, for: .screenScale1x) }
            if let link = TVLink.url("home") { item.displayAction = TVTopShelfAction(url: link) }
            first.append(item)
        }
        if !first.isEmpty {
            let section = TVTopShelfItemCollection(items: first)
            section.title = TopShelfStrings.upNext
            sections.append(section)
        }

        let cameras: [TVTopShelfSectionedItem] = TopShelfLogic.cameras(snapshot, now: now).map { camera in
            let item = TVTopShelfSectionedItem(identifier: "camera-\(camera.id)")
            item.title = "\(camera.name) · \(TopShelfStrings.time(camera.takenAt))"
            item.imageShape = .hdtv
            if let image = files.imageURL(camera.image) { item.setImageURL(image, for: .screenScale1x) }
            if let link = TVLink.url("camera", item: camera.id) {
                item.displayAction = TVTopShelfAction(url: link)
            }
            return item
        }
        if !cameras.isEmpty {
            let section = TVTopShelfItemCollection(items: cameras)
            section.title = TopShelfStrings.cameras
            sections.append(section)
        }
        return TVTopShelfSectionedContent(sections: sections)
    }
}

enum TopShelfStrings {
    /// The Top Shelf: the row with what is playing and the next events.
    static var upNext: String { String(localized: "topshelf.upNext", defaultValue: "Up next at home") }
    /// The Top Shelf: the row of the cameras' last pictures.
    static var cameras: String { String(localized: "topshelf.cameras", defaultValue: "Cameras, as last seen") }

    static func time(_ date: Date) -> String {
        let format = DateFormatter()
        format.dateStyle = Calendar.current.isDateInToday(date) ? .none : .short
        format.timeStyle = .short
        return format.string(from: date)
    }
}
