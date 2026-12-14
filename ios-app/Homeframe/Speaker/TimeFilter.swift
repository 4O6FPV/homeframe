import Foundation

/// Sendspin's time filter ("Clock synchronization"), as tv-app/tablet
/// speaker/TimeFilter.kt: a two-dimensional Kalman filter over the server
/// clock's offset from ours and its drift, fed one measurement per burst of
/// `client/time` messages. Times are microseconds. Written from the spec, with
/// its parameter values.
final class TimeFilter {
    private let processStdDev: Double
    private let driftProcessStdDev: Double
    private let forgetFactor: Double
    private let adaptiveCutoff: Double
    private let minSamples: Int
    private let driftSignificanceThreshold: Double
    private let maxErrorScale: Double

    private(set) var offset = 0.0
    private(set) var drift = 0.0
    private var pOO = Double.infinity
    private var pOD = 0.0
    private var pDD = 0.0
    private(set) var lastUpdate: Int64 = 0
    private(set) var count = 0
    private var useDrift = false

    init(processStdDev: Double = 0, driftProcessStdDev: Double = 1e-11, forgetFactor: Double = 2,
         adaptiveCutoff: Double = 3, minSamples: Int = 100, driftSignificanceThreshold: Double = 2,
         maxErrorScale: Double = 0.5) {
        self.processStdDev = processStdDev
        self.driftProcessStdDev = driftProcessStdDev
        self.forgetFactor = forgetFactor
        self.adaptiveCutoff = adaptiveCutoff
        self.minSamples = minSamples
        self.driftSignificanceThreshold = driftSignificanceThreshold
        self.maxErrorScale = maxErrorScale
    }

    /// The standard deviation of `offset`, in microseconds.
    var error: Double { pOO.squareRoot() }

    /// One exchange: t1 we sent, t2 the server received, t3 it sent, t4 we received.
    func add(_ t1: Int64, _ t2: Int64, _ t3: Int64, _ t4: Int64) {
        let measurement = ((t2 - t1) + (t3 - t4)) / 2
        let maxError = ((t4 - t1) - (t3 - t2)) / 2
        update(measurement: measurement, maxError: maxError, timeAdded: t4)
    }

    func update(measurement: Int64, maxError: Int64, timeAdded: Int64) {
        if timeAdded <= lastUpdate || maxError <= 0 { return }
        let dt = Double(timeAdded - lastUpdate)
        lastUpdate = timeAdded
        let m = Double(measurement)
        let r = (maxErrorScale * Double(maxError)) * (maxErrorScale * Double(maxError))
        switch count {
        case 0:
            offset = m; pOO = r; drift = 0; count = 1
            return
        case 1:
            drift = (m - offset) / dt
            pDD = (pOO + r) / (dt * dt)
            offset = m; pOO = r; count = 2
            return
        default:
            break
        }
        let offsetP = offset + drift * dt
        var pOOp = pOO + 2 * pOD * dt + pDD * dt * dt + processStdDev * processStdDev * dt
        var pODp = pOD + pDD * dt
        var pDDp = pDD + driftProcessStdDev * driftProcessStdDev * dt
        let y = m - offsetP
        if count < minSamples {
            count += 1
        } else if abs(y) > adaptiveCutoff * Double(maxError) {
            let f = forgetFactor * forgetFactor
            pOOp *= f; pODp *= f; pDDp *= f
        }
        let s = pOOp + r
        let kO = pOOp / s
        let kD = pODp / s
        offset = offsetP + kO * y
        drift += kD * y
        pOO = pOOp - kO * pOOp
        pOD = pODp - kD * pOOp
        pDD = pDDp - kD * pODp
        useDrift = drift * drift > driftSignificanceThreshold * driftSignificanceThreshold * pDD
    }

    /// The drift the conversions apply: `drift` once it is significant, else none.
    var usedDrift: Double { useDrift ? drift : 0 }

    func serverTime(_ clientUs: Int64) -> Int64 {
        clientUs + Self.roundAway(offset + usedDrift * Double(clientUs - lastUpdate))
    }

    func clientTime(_ serverUs: Int64) -> Int64 {
        Self.roundAway((Double(serverUs) - offset + usedDrift * Double(lastUpdate)) / (1 + usedDrift))
    }

    /// Halves away from zero, as the spec rounds.
    static func roundAway(_ v: Double) -> Int64 {
        v >= 0 ? Int64(v + 0.5) : -Int64(-v + 0.5)
    }
}

/// The time filter's mapping at one moment: safe to hand to the audio thread.
struct ClockMap: Equatable {
    let offset: Double
    let drift: Double
    let lastUpdate: Int64

    func serverTime(_ clientUs: Int64) -> Int64 {
        clientUs + Int64((offset + drift * Double(clientUs - lastUpdate)).rounded())
    }

    func clientTime(_ serverUs: Int64) -> Int64 {
        Int64(((Double(serverUs) - offset + drift * Double(lastUpdate)) / (1 + drift)).rounded())
    }

    static func of(_ f: TimeFilter) -> ClockMap {
        ClockMap(offset: f.offset, drift: f.usedDrift, lastUpdate: f.lastUpdate)
    }
}

/// The client's monotonic clock in microseconds: `mach_absolute_time`, the
/// clock the audio hardware's host times are in.
enum MonoClock {
    private static let timebase: mach_timebase_info_data_t = {
        var info = mach_timebase_info_data_t()
        mach_timebase_info(&info)
        return info
    }()

    static func nanos(hostTime: UInt64) -> Int64 {
        Int64(Double(hostTime) * Double(timebase.numer) / Double(timebase.denom))
    }

    static func nowUs() -> Int64 { nanos(hostTime: mach_absolute_time()) / 1000 }
}
