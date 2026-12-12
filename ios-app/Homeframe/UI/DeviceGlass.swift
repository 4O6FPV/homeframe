import Network
import UIKit

/// The device's own glass: its brightness through UIScreen, Auto-Lock through
/// the idle timer, and the battery and network for the report.
@MainActor
final class DeviceGlass: Glass {
    /// What the person had set before the server's first level, to give back.
    private var original: CGFloat?
    private var ramp: Task<Void, Never>?
    private let monitor = NWPathMonitor()

    init() {
        UIDevice.current.isBatteryMonitoringEnabled = true
        monitor.start(queue: DispatchQueue(label: "app.homeframe.network"))
    }

    private var screen: UIScreen? {
        UIApplication.shared.connectedScenes.compactMap { ($0 as? UIWindowScene)?.screen }.first
    }

    func setBrightness(percent: Int, rampMs: Int) {
        guard let screen else { return }
        if original == nil { original = screen.brightness }
        ramp?.cancel()
        let target = CGFloat(min(max(percent, 0), 100)) / 100
        let from = screen.brightness
        let steps = min(rampMs / 50, 200)
        guard steps > 1, abs(target - from) > 0.01 else {
            screen.brightness = target
            return
        }
        // A level that follows the room walks there, so nobody sees it jump.
        ramp = Task {
            for step in 1...steps {
                try? await Task.sleep(nanoseconds: 50_000_000)
                if Task.isCancelled { return }
                screen.brightness = from + (target - from) * CGFloat(step) / CGFloat(steps)
            }
        }
    }

    func restoreBrightness() {
        ramp?.cancel()
        if let original, let screen { screen.brightness = original }
        original = nil
    }

    func keepAwake(_ on: Bool) {
        UIApplication.shared.isIdleTimerDisabled = on
    }

    func readDevice() -> DeviceReading {
        let device = UIDevice.current
        var reading = DeviceReading()
        reading.battery = DeviceReport.percent(level: device.batteryLevel)
        switch device.batteryState {
        case .charging, .full:
            reading.plugged = true
            reading.charging = true
        case .unplugged:
            reading.plugged = false
            reading.charging = false
        default:
            break
        }
        let path = monitor.currentPath
        if path.status == .satisfied {
            if path.usesInterfaceType(.wifi) {
                reading.network = "wifi"
            } else if path.usesInterfaceType(.wiredEthernet) {
                reading.network = "ethernet"
            }
        }
        reading.foreground = UIApplication.shared.applicationState == .active
        reading.guidedAccess = UIAccessibility.isGuidedAccessEnabled
        return reading
    }

    /// What this device calls itself to the admin: "iPad (iPad16,3)", "iPhone (iPhone8,4)".
    static func label() -> String {
        var info = utsname()
        uname(&info)
        let machine = withUnsafeBytes(of: &info.machine) { raw in
            String(decoding: raw.prefix { $0 != 0 }, as: UTF8.self)
        }
        let identifier = ProcessInfo.processInfo.environment["SIMULATOR_MODEL_IDENTIFIER"] ?? machine
        return "\(UIDevice.current.model) (\(identifier))"
    }
}
