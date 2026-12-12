import Foundation

/// A calendar event on the home screen (Model.kt `CalEvent`).
struct CalEvent: Equatable, Identifiable {
    var title: String
    var start: Date
    var allDay: Bool
    /// Its calendar, without "calendar.".
    var calendar: String
    var id: String { "\(title)|\(start.timeIntervalSince1970)" }
}

struct ForecastPoint: Equatable {
    var condition: String
    var high: Double?
    var low: Double?
    var precip: Int?
    var time: Date?
}

struct Weather: Equatable {
    var condition: String
    var temp: Double?
    var today: ForecastPoint?
    var hours: [ForecastPoint] = []

    /// From the current hour on: a forecast fetched earlier still lists the hours gone by.
    func hoursAhead(now: Date = Date()) -> [ForecastPoint] {
        hours.filter { point in
            guard let time = point.time else { return true }
            return time > now.addingTimeInterval(-3600)
        }
    }
}

/// One line of the At home card.
struct InfoLine: Equatable, Identifiable {
    var text: String
    var alert = false
    var symbol = "circle.fill"
    var id: String { text }
}

/// What the home screen says, worked out from the server's answers: plain
/// functions, unit-tested (the Android TV app's InfoPanel.kt, HomeUi.kt,
/// HaClient.kt, in this app's v1 subset).
enum HomeLogic {
    // MARK: calendar

    private static let isoFractional: ISO8601DateFormatter = {
        let format = ISO8601DateFormatter()
        format.formatOptions = [.withInternetDateTime, .withFractionalSeconds]
        return format
    }()
    private static let iso = ISO8601DateFormatter()

    static func instant(_ text: String) -> Date? {
        iso.date(from: text) ?? isoFractional.date(from: text)
    }

    /// A day as the server writes an all-day event's start ("2026-12-01"): that day's midnight here.
    static func day(_ text: String, calendar: Calendar = .current) -> Date? {
        let parts = text.split(separator: "-").compactMap { Int($0) }
        guard parts.count == 3 else { return nil }
        return calendar.date(from: DateComponents(year: parts[0], month: parts[1], day: parts[2]))
    }

    /// `ha_calendar`'s events (backend tv/ha_proxy.py): `start` is a date for an
    /// all-day event, else a time with its offset. Soonest first, at most twelve.
    static func events(_ answer: J, calendar: Calendar = .current) -> [CalEvent] {
        let out: [CalEvent] = answer["events"].array.compactMap { event in
            let start = event["start"].str
            let allDay = start.count <= 10
            guard let at = allDay ? day(start, calendar: calendar) : instant(start) else { return nil }
            let from = event["entity_id"].str
            return CalEvent(title: event["summary"].str, start: at, allDay: allDay,
                            calendar: from.hasPrefix("calendar.") ? String(from.dropFirst(9)) : from)
        }
        return Array(out.sorted { $0.start < $1.start }.prefix(12))
    }

    /// Up next: without the house's hidden words; a timed event drops off half
    /// an hour after it starts (HomeUi.kt `UpNext`).
    static func upNext(_ events: [CalEvent], hide: [String], now: Date, limit: Int = 3) -> [CalEvent] {
        let words = hide.map { $0.lowercased() }.filter { !$0.trimmingCharacters(in: .whitespaces).isEmpty }
        let shown = events.filter { event in
            let title = event.title.lowercased()
            if words.contains(where: { title.contains($0) }) { return false }
            return event.allDay || event.start > now.addingTimeInterval(-30 * 60)
        }
        return Array(shown.prefix(limit))
    }

    /// A title shouted in capitals is said normally.
    static func title(_ event: CalEvent) -> String {
        event.title == event.title.uppercased() && event.title != event.title.lowercased()
            ? event.title.lowercased().capitalizedFirst : event.title
    }

    // MARK: weather

    static func forecast(_ answer: J) -> [ForecastPoint] {
        answer["forecast"].array.map { point in
            ForecastPoint(condition: point["condition"].str, high: point["temperature"].number,
                          low: point["templow"].number,
                          precip: point["precipitation_probability"].int,
                          time: instant(point["datetime"].str))
        }
    }

    static func weather(entity: EntityState?, daily: [ForecastPoint], hourly: [ForecastPoint]) -> Weather? {
        guard entity != nil || !daily.isEmpty else { return nil }
        return Weather(condition: entity?.state ?? daily.first?.condition ?? "",
                       temp: entity?.number("temperature"), today: daily.first,
                       hours: Array(hourly.prefix(24)))
    }

    /// Home Assistant's condition word, as a person says it.
    static func conditionLabel(_ condition: String) -> String {
        switch condition {
        case "sunny": return TVL10n.weatherSunny
        case "clear-night": return TVL10n.weatherClear
        case "partlycloudy": return TVL10n.weatherPartlyCloudy
        case "cloudy": return TVL10n.weatherCloudy
        case "fog": return TVL10n.weatherFog
        case "rainy": return TVL10n.weatherRain
        case "pouring": return TVL10n.weatherHeavyRain
        case "snowy": return TVL10n.weatherSnow
        case "snowy-rainy": return TVL10n.weatherSleet
        case "hail": return TVL10n.weatherHail
        case "lightning", "lightning-rainy": return TVL10n.weatherThunder
        case "windy", "windy-variant": return TVL10n.weatherWindy
        default:
            return condition.replacingOccurrences(of: "-", with: " ").capitalizedFirst
        }
    }

    /// The SF Symbol for a condition, the night's after dark.
    static func conditionSymbol(_ condition: String, night: Bool) -> String {
        switch condition {
        case "sunny": return night ? "moon.stars.fill" : "sun.max.fill"
        case "clear-night": return "moon.stars.fill"
        case "partlycloudy": return night ? "cloud.moon.fill" : "cloud.sun.fill"
        case "fog": return "cloud.fog.fill"
        case "rainy": return "cloud.rain.fill"
        case "pouring": return "cloud.heavyrain.fill"
        case "snowy": return "cloud.snow.fill"
        case "snowy-rainy": return "cloud.sleet.fill"
        case "hail": return "cloud.hail.fill"
        case "lightning": return "cloud.bolt.fill"
        case "lightning-rainy": return "cloud.bolt.rain.fill"
        case "windy", "windy-variant": return "wind"
        default: return "cloud.fill"
        }
    }

    static func degrees(_ value: Double?) -> String {
        guard let value, value.isFinite else { return "–" }
        return "\(Int(value.rounded()))°"
    }

    // MARK: at home

    private static func known(_ value: String?) -> String? {
        guard let value, !["unknown", "unavailable", ""].contains(value) else { return nil }
        return value
    }

    /// The At home card's lines, in the order the TV's editor put them. This
    /// version knows `people`, `doors` and `now_playing`; the Android TV app's
    /// other lines (pets, packages, laundry, timers, alarms, the sun) are not here yet.
    static func infoLines(_ config: TVConfig, states: [String: EntityState], hour: Int,
                          playing: Bool = true, limit: Int = 6) -> [InfoLine] {
        let house = config.entities
        var out: [InfoLine] = []
        // A TV whose editor chose nothing still says who is home.
        let items = config.infoPanel.isEmpty ? ["people", "doors"] : config.infoPanel
        for item in items {
            switch item {
            case "people":
                for person in house.people {
                    guard let state = states[person]?.state else { continue }
                    let room = house.personRooms[person].flatMap { known(states[$0]?.state) }
                    let place = state == "home" ? (room ?? TVL10n.personHome) : TVL10n.personAway
                    out.append(InfoLine(text: "\(house.label(person, states)) · \(place)",
                                        symbol: state == "home" ? "person.fill" : "person"))
                }
            case "doors":
                var open: [String] = []
                if !house.frontLock.isEmpty, states[house.frontLock]?.state == "unlocked" {
                    open.append(TVL10n.doorUnlocked(house.names[house.frontLock] ?? TVL10n.frontDoor))
                }
                if !house.garageDoor.isEmpty, states[house.garageDoor]?.state == "open" {
                    open.append(TVL10n.doorOpen(house.names[house.garageDoor] ?? TVL10n.garage))
                }
                for sensor in house.doorSensors where states[sensor]?.state == "on" {
                    open.append(TVL10n.doorOpen(house.label(sensor, states)))
                }
                if open.isEmpty {
                    // All secure is only worth saying in the evening and overnight.
                    if !house.frontLock.isEmpty, states[house.frontLock] != nil, hour >= 20 || hour < 6 {
                        out.append(InfoLine(text: TVL10n.houseLockedUp, symbol: "checkmark.shield.fill"))
                    }
                } else {
                    out += open.map { InfoLine(text: $0, alert: true, symbol: "exclamationmark.triangle.fill") }
                }
            case "now_playing":
                // The home screen has a card of its own for what is playing.
                guard playing else { continue }
                var seen = Set<String>()
                for player in config.speakers.compactMap({ states[$0] })
                where player.state == "playing" && !MusicLogic.isTvAudio(player) {
                    guard let title = player.text("media_title"), seen.insert(title).inserted else { continue }
                    let artist = player.text("media_artist").map { " · \($0)" } ?? ""
                    out.append(InfoLine(text: "\(title)\(artist) · \(MusicLogic.speakerName(player))",
                                        symbol: "music.note"))
                }
            default:
                continue
            }
        }
        return Array(out.prefix(limit))
    }

    /// The people at home, by name, for the greeting.
    static func homeNames(_ config: TVConfig, states: [String: EntityState]) -> [String] {
        config.entities.people.filter { states[$0]?.state == "home" }
            .map { config.entities.label($0, states) }
    }

    // MARK: lights and controls

    /// The one-press buttons this TV shows. The Lights tile already stands for
    /// `lights_toggle` when the room has lights, and an Apple TV cannot be
    /// turned off by the server (`tv_off` is Android's, over ADB).
    static func quickActions(_ config: TVConfig, lights: [String]) -> [QuickAction] {
        config.quickActions.filter { action in
            if action.action == "tv_off" { return false }
            return !(action.action == "lights_toggle" && !lights.isEmpty)
        }
    }

    /// "2 on", "Off", for the Lights tile.
    static func lightsSummary(_ lights: [String], states: [String: EntityState]) -> String {
        let on = lights.filter { states[$0]?.state == "on" }.count
        return on == 0 ? TVL10n.lightsOff : TVL10n.lightsOn(on)
    }

    /// What a quick control's tile says under its name.
    static func controlState(_ entity: EntityState?) -> String {
        guard let entity else { return "" }
        switch entity.domain {
        case "scene", "script", "button", "input_button": return ""
        case "light", "switch", "fan", "input_boolean":
            if entity.state == "on", let brightness = entity.number("brightness") {
                return "\(Int((brightness / 255 * 100).rounded()))%"
            }
            return entity.state == "on" ? TVL10n.stateOn : TVL10n.stateOff
        case "lock": return entity.state == "locked" ? TVL10n.stateLocked : TVL10n.stateUnlocked
        case "cover": return entity.state.capitalizedFirst
        default: return entity.state.replacingOccurrences(of: "_", with: " ").capitalizedFirst
        }
    }

    static func controlSymbol(_ entityId: String, on: Bool) -> String {
        switch entityId.components(separatedBy: ".").first ?? "" {
        case "light": return on ? "lightbulb.fill" : "lightbulb"
        case "scene": return "sparkles"
        case "script", "button", "input_button": return "play.circle"
        case "switch", "input_boolean": return "power"
        case "fan": return "fan"
        case "lock": return on ? "lock.open" : "lock"
        case "cover": return "blinds.horizontal.closed"
        case "media_player": return "hifispeaker"
        case "climate": return "thermometer.medium"
        default: return "circle.grid.2x2"
        }
    }

    /// The home screen's wallpaper for this hour: the list walked one an hour.
    static func wallpaper(_ refs: [String], now: Date) -> String? {
        guard !refs.isEmpty else { return nil }
        let hours = Int(now.timeIntervalSince1970 / 3600)
        return refs[((hours % refs.count) + refs.count) % refs.count]
    }

    /// An image ref's address on the TVs' listener (`/img/u/<id>`, `i/…`, `b/…`).
    static func imageURL(hub: String, ref: String, hd: Bool = true) -> URL? {
        guard !hub.isEmpty, !ref.isEmpty else { return nil }
        let path = ref.addingPercentEncoding(withAllowedCharacters: .urlPathAllowed) ?? ref
        return URL(string: "\(hub)/img/\(path)" + (hd ? "?size=hd" : ""))
    }
}
