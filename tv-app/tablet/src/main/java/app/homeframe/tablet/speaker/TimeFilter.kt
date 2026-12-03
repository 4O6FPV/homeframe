package app.homeframe.tablet.speaker

import kotlin.math.abs

/**
 * Sendspin's time filter ("Clock synchronization"): a two-dimensional Kalman filter
 * over the server clock's offset from ours and its drift, fed one measurement per
 * burst of `client/time` messages. Times are microseconds. Written from the spec,
 * with its parameter values.
 */
class TimeFilter(
    private val processStdDev: Double = 0.0,
    private val driftProcessStdDev: Double = 1e-11,
    private val forgetFactor: Double = 2.0,
    private val adaptiveCutoff: Double = 3.0,
    private val minSamples: Int = 100,
    private val driftSignificanceThreshold: Double = 2.0,
    private val maxErrorScale: Double = 0.5,
) {
    var offset = 0.0; private set
    var drift = 0.0; private set
    private var pOO = Double.POSITIVE_INFINITY
    private var pOD = 0.0
    private var pDD = 0.0
    var lastUpdate = 0L; private set
    var count = 0; private set
    private var useDrift = false

    /** The standard deviation of [offset], in microseconds. */
    val error: Double get() = kotlin.math.sqrt(pOO)

    fun reset() {
        offset = 0.0; drift = 0.0; pOO = Double.POSITIVE_INFINITY; pOD = 0.0; pDD = 0.0
        lastUpdate = 0; count = 0; useDrift = false
    }

    /** One exchange: [t1] we sent, [t2] the server received, [t3] it sent, [t4] we received. */
    fun add(t1: Long, t2: Long, t3: Long, t4: Long) {
        val measurement = ((t2 - t1) + (t3 - t4)) / 2
        val maxError = ((t4 - t1) - (t3 - t2)) / 2
        update(measurement, maxError, t4)
    }

    fun update(measurement: Long, maxError: Long, timeAdded: Long) {
        if (timeAdded <= lastUpdate || maxError <= 0) return
        val dt = (timeAdded - lastUpdate).toDouble()
        lastUpdate = timeAdded
        val m = measurement.toDouble()
        val r = (maxErrorScale * maxError).let { it * it }
        when (count) {
            0 -> {
                offset = m; pOO = r; drift = 0.0; count = 1
                return
            }
            1 -> {
                drift = (m - offset) / dt
                pDD = (pOO + r) / (dt * dt)
                offset = m; pOO = r; count = 2
                return
            }
        }
        val offsetP = offset + drift * dt
        var pOOp = pOO + 2 * pOD * dt + pDD * dt * dt + processStdDev * processStdDev * dt
        var pODp = pOD + pDD * dt
        var pDDp = pDD + driftProcessStdDev * driftProcessStdDev * dt
        val y = m - offsetP
        if (count < minSamples) {
            count++
        } else if (abs(y) > adaptiveCutoff * maxError) {
            val f = forgetFactor * forgetFactor
            pOOp *= f; pODp *= f; pDDp *= f
        }
        val s = pOOp + r
        val kO = pOOp / s
        val kD = pODp / s
        offset = offsetP + kO * y
        drift += kD * y
        pOO = pOOp - kO * pOOp
        pOD = pODp - kD * pOOp
        pDD = pDDp - kD * pODp
        useDrift = drift * drift > driftSignificanceThreshold * driftSignificanceThreshold * pDD
    }

    private val d: Double get() = if (useDrift) drift else 0.0

    /** The drift the conversions apply: [drift] once it is significant, else none. */
    val usedDrift: Double get() = d

    fun serverTime(clientUs: Long): Long = clientUs + roundAway(offset + d * (clientUs - lastUpdate))

    fun clientTime(serverUs: Long): Long = roundAway((serverUs - offset + d * lastUpdate) / (1 + d))

    /** Halves away from zero, as the spec rounds. */
    private fun roundAway(v: Double): Long = if (v >= 0) (v + 0.5).toLong() else -((-v + 0.5).toLong())
}
