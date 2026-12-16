import Foundation

/// Everything the server sends this TV to draw itself (`type: config`, backend
/// tv/tv_api.py `bundle_for`), with the Android TV app's field names
/// (tv-app/app Model.kt). Only what this app shows is read; the rest is left.
struct TVBundle: Equatable {
    var tvId = ""
    var room = ""
    var name = ""
    /// Where the server is now, so the TV follows a change of address.
    var hubURL = ""
    var discoverySecret = ""
    var config = TVConfig()
    var wallpapers: [String] = []
    var notes: [String] = []
    var brief: Brief?
    var trip = ""
    var access = TVAccess()

    init() {}

    init(_ top: J) {
        tvId = top["tv"]["id"].str
        room = top["tv"]["room"].str
        name = top["tv"]["name"].str
        var hub = top["hub_url"].str
        while hub.hasSuffix("/") { hub.removeLast() }
        hubURL = hub
        discoverySecret = top["discovery_secret"].str
        config = TVConfig(top["config"])
        wallpapers = top["wallpapers"].strings
        notes = top["notes"].array.map { $0["text"].str }.filter { !$0.isEmpty }
        brief = top["brief"].exists ? Brief(top["brief"]) : nil
        trip = top["trip"]["text"].str.trimmingCharacters(in: .whitespaces)
        access = TVAccess(top["access"])
    }
}

struct QuickAction: Equatable, Identifiable {
    var label: String
    var action: String
    var icon: String
    var id: String { action + "|" + label }
}

struct TVConfig: Equatable {
    var weatherEntity = ""
    var calendars: [String] = []
    var calendarHide: [String] = []
    var calendarNames: [String: String] = [:]
    var quickControls: [String] = []
    var quickActions: [QuickAction] = []
    var sensorChips: [String] = []
    /// Which lines the At home card shows ("people", "doors", "now_playing", ...).
    var infoPanel: [String] = []
    var climateEntity = ""
    var roomLights: [String] = []
    var cameras: [String] = []
    var cameraNames: [String: String] = [:]
    var cameraSnapshotBase = ""
    /// Where a camera's live video (HLS) is asked for; empty when the server offers none.
    var cameraLiveBase = ""
    var cameraMessage = ""
    /// The same reason as a key, worded here in the TV's language ("no_frigate"); empty: none (#240).
    var cameraMessageKey = ""
    var musicPlayer = ""
    var musicPlayers: [String] = []
    /// Music Assistant's entry in Home Assistant: what a library search names. Empty: no library.
    var maEntry = ""
    var morningNotes: [String] = []
    var entities = HouseEntities()

    /// The speakers that may be playing music: this room's own first, then the
    /// house's Music Assistant players, once each.
    var speakers: [String] {
        var seen = Set<String>()
        return ([musicPlayer] + musicPlayers).filter { !$0.isEmpty && seen.insert($0).inserted }
    }

    init() {}

    init(_ c: J) {
        weatherEntity = c["weather_entity"].str
        calendars = c["calendars"].strings
        calendarHide = c["calendar_hide"].strings
        calendarNames = c["calendar_names"].stringMap
        quickControls = c["quick_controls"].strings
        quickActions = c["quick_actions"].array.compactMap { item in
            let label = item["label"].str, action = item["action"].str
            return label.isEmpty || action.isEmpty
                ? nil : QuickAction(label: label, action: action, icon: item["icon"].str)
        }
        sensorChips = c["sensor_chips"].strings
        infoPanel = c["info_panel"].strings
        climateEntity = c["climate_entity"].str
        roomLights = c["room_lights"].strings
        cameras = c["cameras"].strings
        cameraNames = c["camera_names"].stringMap
        cameraSnapshotBase = c["camera_snapshot_base"].str
        cameraLiveBase = c["camera_live_base"].str
        cameraMessage = c["camera_message"].str
        cameraMessageKey = c["camera_message_key"].str
        musicPlayer = c["music_player"].str
        musicPlayers = c["music_players"].strings
        maEntry = c["ma_entry"].str
        morningNotes = c["morning_notes"].strings
        entities = HouseEntities(c["entities"])
    }
}

/// The household's own entity ids, by role, as the server sends them. A role
/// left empty hides its line: nothing here is ever guessed.
struct HouseEntities: Equatable {
    var people: [String] = []
    var personRooms: [String: String] = [:]
    var frontLock = ""
    var garageDoor = ""
    var doorSensors: [String] = []
    var petNames = ""
    var roomLightsMap = ""
    var names: [String: String] = [:]

    init() {}

    init(_ e: J) {
        people = e["people"].strings
        personRooms = e["person_rooms"].stringMap
        frontLock = e["front_lock"].str
        garageDoor = e["garage_door"].str
        doorSensors = e["door_sensors"].strings
        petNames = e["pet_names"].str
        roomLightsMap = e["room_lights_map"].str
        names = e["names"].stringMap
    }

    /// What to call `id` on screen: the house's short name, else Home
    /// Assistant's, else the id made readable.
    func label(_ id: String, _ states: [String: EntityState]) -> String {
        if let name = names[id], !name.trimmingCharacters(in: .whitespaces).isEmpty { return name }
        if let name = states[id]?.friendlyName, !name.isEmpty { return name }
        let tail = id.split(separator: ".").last.map(String.init) ?? id
        return tail.replacingOccurrences(of: "_", with: " ").capitalizedFirst
    }

    /// Every id of the roles this app shows, for the subscription.
    var ids: Set<String> {
        var out = Set(people)
        out.formUnion(personRooms.values)
        out.formUnion(doorSensors)
        out.formUnion([frontLock, garageDoor, roomLightsMap])
        return out.filter { $0.contains(".") }
    }
}

/// What this TV may use (Model.kt `MusicAccess`; docs/PERMISSIONS.md). The
/// server refuses the rest whatever is drawn: this is so the TV does not offer
/// what it may not do.
struct TVAccess: Equatable {
    var music = "full"
    /// "Queue only" may also put a song next (the profile's own option).
    var playNext = true
    var profile: String?
    var doors = "full"
    var blocked: [String] = []
    var ended = false

    init() {}

    init(_ a: J) {
        music = a["music"].string ?? "full"
        playNext = a["play_next"].bool ?? true
        profile = a["profile"].string
        doors = a["doors"].string ?? "full"
        blocked = a["blocked"].strings
        ended = a["ended"].bool ?? false
    }

    /// An unknown level (a newer server) is full, as the walls read it.
    var musicFull: Bool { !["queue", "none"].contains(music) }
    var musicVisible: Bool { music != "none" }
    /// A guest's TV: it sees what plays and the queue, and adds songs one at a time.
    var musicCanAdd: Bool { music == "queue" }
    var musicPlayNext: Bool { musicFull || playNext }

    static let doorDomains: Set<String> = ["lock", "alarm_control_panel"]

    func maySwitch(_ entityId: String) -> Bool {
        if profile != nil && ended { return false }
        if blocked.contains(entityId) { return false }
        let domain = entityId.components(separatedBy: ".").first ?? ""
        if profile != nil && doors != "full"
            && (Self.doorDomains.contains(domain) || entityId.contains("garage")) { return false }
        return true
    }
}

/// The morning brief as the server shapes it (backend brief/assemble.py): one
/// person's day when `person` is set, each person's in `people` when several
/// are in the room, else the house's.
struct Brief: Equatable {
    struct Event: Equatable {
        var title: String
        var startMs: Double
        var allDay: Bool
        var calendar: String
    }
    struct Leave: Equatable {
        var atMs: Double
        var event: String
        var minutes: Int
        var name: String
    }

    var personName = ""
    var events: [Event] = []
    var leaveBy: [Leave] = []
    var sleepMinutes = 0
    var notes: [String] = []
    var people: [Brief] = []
    var trip = ""

    init() {}

    init(_ b: J) {
        personName = b["person"]["name"].str
        events = b["events"].array.map {
            Event(title: $0["title"].str, startMs: $0["start_ms"].number ?? 0,
                  allDay: $0["all_day"].bool ?? false, calendar: $0["calendar"].str)
        }
        leaveBy = b["leave_by"].array.map {
            Leave(atMs: $0["at_ms"].number ?? 0, event: $0["event"].str,
                  minutes: $0["minutes"].int ?? 0, name: $0["name"].str)
        }
        sleepMinutes = b["sleep"]["minutes"].int ?? 0
        notes = b["notes"].strings
        people = b["people"].array.map(Brief.init)
        trip = b["trip"].str
    }
}

extension String {
    var capitalizedFirst: String { prefix(1).uppercased() + dropFirst() }
}
