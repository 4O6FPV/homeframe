import Foundation

/// What the app does to the glass and the page; produced by `ScreenController`,
/// carried out by the room screen.
enum ScreenAction: Equatable {
    case powerOn
    case powerOff
    /// `rampMs`: walk there over that long, not at once.
    case setBrightness(percent: Int, rampMs: Int)
    case navigate(url: String)
    case reload
    case pong
    /// Fetch the config again (`agent_config`).
    case reconfigure
}

/// The Pi agent's screen bookkeeping, as the Android app keeps it (tv-app/tablet
/// Screen.kt), without a local schedule: the iPad follows the server's
/// directives and a local touch, nothing else.
///
/// `applied` is the last target: awake, `off`, or a resting face the page wears
/// (`pageModes`). `powered` is the backlight. They are separate for the reason
/// the Pi learned: the scheduler sends `screen_power on` beside every resting
/// face, and reading that as a person waking the panel put a kitchen on
/// "awake" with the wall resting.
///
/// An iPad cannot switch its backlight off: "off" here is a black cover at the
/// lowest brightness (RoomScreen), and iPadOS's own Auto-Lock is held off.
final class ScreenController {
    static let awake = "awake"
    static let dayBrightness = 100
    /// The resting faces the server can ask the page to wear (agent service.py PAGE_MODES).
    static let pageModes: Set<String> = ["ambient", "clock", "black", "night", "photos"]

    private(set) var applied = ScreenController.awake
    private(set) var powered = true
    private(set) var brightness = ScreenController.dayBrightness
    private let serverURL: () -> String

    init(serverURL: @escaping () -> String) {
        self.serverURL = serverURL
    }

    func handle(_ directive: Directive) -> [ScreenAction] {
        switch directive {
        case .screenPower(let on):
            if !on { return apply("off") }
            if Self.pageModes.contains(applied) {
                if powered { return [] }
                powered = true
                return [.powerOn]
            }
            return apply(Self.awake)
        case .screensaver(let on, let mode):
            if !on { return apply(Self.awake) }
            if let mode, Self.pageModes.contains(mode) { return apply(mode) }
            return apply("black")
        case .brightness(let percent, let rampMs):
            brightness = percent
            return [.setBrightness(percent: percent, rampMs: rampMs)]
        case .navigate(let url):
            return [.navigate(url: Urls.absolute(server: serverURL(), url: url))]
        case .reload:
            return [.reload]
        case .reconfigure:
            return [.reconfigure]
        case .ping:
            return [.pong]
        case .use, .ignored, .intercom, .alarmsChanged, .screenshot, .remoteTap, .speakerDuck:
            return []
        }
    }

    /// A person touched the glass: wake locally first, tell the server in the next report.
    func onTouch() -> [ScreenAction] { apply(Self.awake) }

    /// The three states Home Assistant can act on, as the Pi reports them.
    var reportedState: String {
        if !powered { return "off" }
        return Self.pageModes.contains(applied) ? "screensaver" : "on"
    }

    private func apply(_ target: String) -> [ScreenAction] {
        if target == applied && (target == "off") == !powered { return [] }
        applied = target
        switch target {
        case Self.awake:
            powered = true
            brightness = Self.dayBrightness
            return [.powerOn, .setBrightness(percent: Self.dayBrightness, rampMs: 0)]
        case "off":
            powered = false
            return [.powerOff]
        default:
            // A resting face: the page draws it, the backlight stays lit.
            if powered { return [] }
            powered = true
            return [.powerOn]
        }
    }
}
