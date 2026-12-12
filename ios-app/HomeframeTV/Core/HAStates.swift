import Foundation

/// One Home Assistant entity as the TV sees it. `changed`: when its state last
/// changed (epoch seconds; 0 when unknown).
struct EntityState: Equatable {
    var id: String
    var state: String
    var attrs: [String: Any]
    var changed: Double

    var friendlyName: String { attrs["friendly_name"] as? String ?? "" }
    var name: String { friendlyName.isEmpty ? id : friendlyName }
    var domain: String { id.components(separatedBy: ".").first ?? "" }

    func text(_ key: String) -> String? { attrs[key] as? String }
    func number(_ key: String) -> Double? { J(attrs[key]).number }

    static func == (a: EntityState, b: EntityState) -> Bool {
        a.id == b.id && a.state == b.state && a.changed == b.changed
            && NSDictionary(dictionary: a.attrs).isEqual(to: b.attrs)
    }
}

/// Home Assistant through the server (backend tv/ha_proxy.py): `ha_states`
/// messages in Home Assistant's own compressed shape (`a` added in full, `c`
/// changed, `r` removed), laid over what the TV holds.
enum HAStates {
    static func apply(_ message: J, to current: [String: EntityState]) -> [String: EntityState] {
        var out = current
        for (id, entry) in message["a"].object {
            out[id] = EntityState(id: id, state: entry["s"].str, attrs: entry["a"].dictionary,
                                  changed: entry["lc"].number ?? 0)
        }
        for (id, diff) in message["c"].object {
            guard var old = out[id] else { continue }
            let plus = diff["+"]
            if let state = plus["s"].string { old.state = state }
            for (key, value) in plus["a"].dictionary { old.attrs[key] = value }
            for key in diff["-"]["a"].strings { old.attrs[key] = nil }
            if let changed = plus["lc"].number { old.changed = changed }
            out[id] = old
        }
        for id in message["r"].strings { out[id] = nil }
        return out
    }

    /// Everything this TV watches: what its config shows, the house's entities
    /// by role (only the roles set), and its room's lights (HaClient.kt
    /// `subscribedEntities`). The server lets a TV act only on what it watches.
    static func subscribed(_ config: TVConfig, lights: [String]) -> [String] {
        var out: Set<String> = [config.weatherEntity, "sun.sun", config.climateEntity, config.musicPlayer]
        out.formUnion(config.sensorChips)
        out.formUnion(config.quickControls)
        out.formUnion(config.calendars)
        out.formUnion(config.entities.ids)
        out.formUnion(config.musicPlayers)
        out.formUnion(lights)
        return out.filter { !$0.trimmingCharacters(in: .whitespaces).isEmpty }.sorted()
    }

    /// This room's lights: the TV's own list, else Home Assistant's room-lights
    /// map sensor (main light first), without the ones its profile may not switch.
    static func roomLights(_ config: TVConfig, room: String, states: [String: EntityState],
                           access: TVAccess) -> [String] {
        var all = config.roomLights
        if all.isEmpty, !config.entities.roomLightsMap.isEmpty,
           let rooms = states[config.entities.roomLightsMap]?.attrs["rooms"] as? [String: Any],
           let mine = rooms[room] as? [String: Any] {
            let main = (mine["main"] as? String).map { [$0] } ?? []
            all = main + ((mine["all"] as? [Any])?.compactMap { $0 as? String } ?? [])
        }
        var seen = Set<String>()
        return all.filter { seen.insert($0).inserted && access.maySwitch($0) }
    }
}

/// What pressing a quick control does (HaClient.kt `press`): never unlocks a
/// door and never opens a garage from a TV.
struct ServiceCall: Equatable {
    var domain: String
    var service: String
    var entityIds: [String]
    var data: [String: Double] = [:]

    static func press(_ entityId: String, state: String?, access: TVAccess) -> ServiceCall? {
        guard access.maySwitch(entityId) else { return nil }
        let domain = entityId.components(separatedBy: ".").first ?? ""
        switch domain {
        case "scene", "script":
            return ServiceCall(domain: domain, service: "turn_on", entityIds: [entityId])
        case "cover":
            let closing = state == "open" || state == "opening"
            if entityId.contains("garage") && !closing { return nil }
            return ServiceCall(domain: "cover", service: closing ? "close_cover" : "open_cover",
                               entityIds: [entityId])
        case "lock":
            return ServiceCall(domain: "lock", service: "lock", entityIds: [entityId])
        case "media_player":
            return ServiceCall(domain: "media_player", service: "media_play_pause", entityIds: [entityId])
        default:
            return ServiceCall(domain: "homeassistant", service: "toggle", entityIds: [entityId])
        }
    }

    /// The Lights button: everything off when any is on, else the main light on
    /// (RoomUi.kt `lightsShortPress`).
    static func lightsToggle(_ lights: [String], states: [String: EntityState]) -> ServiceCall? {
        guard !lights.isEmpty else { return nil }
        let on = lights.filter { states[$0]?.state == "on" }
        if !on.isEmpty {
            return ServiceCall(domain: "light", service: "turn_off", entityIds: lights, data: ["transition": 3])
        }
        return ServiceCall(domain: "light", service: "turn_on", entityIds: [lights[0]], data: ["transition": 1])
    }

    /// The `ha_call` message for the socket.
    func message(id: Int) -> [String: Any] {
        var serviceData: [String: Any] = ["entity_id": entityIds.count == 1 ? entityIds[0] : entityIds]
        for (key, value) in data { serviceData[key] = value }
        return ["type": "ha_call", "id": id, "domain": domain, "service": service,
                "service_data": serviceData]
    }
}
