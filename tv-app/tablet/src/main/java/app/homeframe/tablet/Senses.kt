package app.homeframe.tablet

import android.content.Context
import android.hardware.Sensor
import android.hardware.SensorEvent
import android.hardware.SensorEventListener
import android.hardware.SensorManager
import android.os.SystemClock

/**
 * Somebody at the tablet, from its own sensors. Each sense reports a wake kind the
 * kiosk passes to the page as `homeframe-sensed` (the page decides what a wake means):
 *
 * - `proximity`: the proximity sensor's far→near edge.
 * - `movement`: the accelerometer's vector jumps (the tablet was touched or bumped).
 * - `motion`: a face on the front camera ([FaceWake]), only while the screen rests
 *   ([watchFaces], decided by the kiosk with [FaceWakePolicy]).
 * - `touch`: sent by the kiosk itself, not by a sensor.
 *
 * And the room's light, for [AutoBrightness] (`onLight`, in lux), and whether something
 * is close to the proximity sensor (`onNear`, each change and the first reading), for
 * Home Assistant's proximity entity.
 *
 * Runs while the kiosk is resumed. A device-owner tablet that is really off (lockNow)
 * is woken by the server, not by these.
 */
class Senses(
    ctx: Context,
    private val faceWake: FaceWake = FaceWake.None,
    private val onLight: (Float) -> Unit = {},
    private val onNear: (Boolean) -> Unit = {},
    private val onSensed: (String) -> Unit,
) : SensorEventListener {
    private val sm = ctx.getSystemService(SensorManager::class.java)
    private val movement = MovementDetector()
    private val proximity = ProximityEdge()
    private var watching = false
    /** The proximity reading has been said since [start] (the first one always is). */
    private var nearSaid = false

    /** The tablet has a light sensor (auto brightness has something to go on). */
    val hasLight: Boolean get() = sm?.getDefaultSensor(Sensor.TYPE_LIGHT) != null

    fun start() {
        sm?.getDefaultSensor(Sensor.TYPE_PROXIMITY)?.let { sm.registerListener(this, it, SensorManager.SENSOR_DELAY_NORMAL) }
        sm?.getDefaultSensor(Sensor.TYPE_ACCELEROMETER)?.let { sm.registerListener(this, it, SensorManager.SENSOR_DELAY_NORMAL) }
        sm?.getDefaultSensor(Sensor.TYPE_LIGHT)?.let { sm.registerListener(this, it, SensorManager.SENSOR_DELAY_NORMAL) }
    }

    fun stop() {
        sm?.unregisterListener(this)
        nearSaid = false
        watchFaces(false)
    }

    /** Look for faces on the front camera, or stop looking. Cheap to call on every tick. */
    fun watchFaces(on: Boolean) {
        if (on == watching) return
        watching = on
        if (on) faceWake.start { onSensed(KIND_MOTION) } else faceWake.stop()
    }

    override fun onSensorChanged(e: SensorEvent) {
        val now = SystemClock.elapsedRealtime()
        when (e.sensor.type) {
            Sensor.TYPE_PROXIMITY -> {
                val was = proximity.near
                val wake = proximity.sample(e.values[0], e.sensor.maximumRange, now)
                if (proximity.near != was || !nearSaid) {
                    nearSaid = true
                    onNear(proximity.near)
                }
                if (wake) onSensed(KIND_PROXIMITY)
            }
            Sensor.TYPE_ACCELEROMETER -> if (movement.sample(e.values[0], e.values[1], e.values[2], now)) onSensed(KIND_MOVEMENT)
            Sensor.TYPE_LIGHT -> onLight(e.values[0])
        }
    }

    override fun onAccuracyChanged(sensor: Sensor?, accuracy: Int) {}

    companion object {
        const val KIND_MOTION = "motion"
        const val KIND_MOVEMENT = "movement"
        const val KIND_PROXIMITY = "proximity"
        const val KIND_TOUCH = "touch"
    }
}

/**
 * Camera face wake (docs/TABLET-APP.md, Senses): the front camera at a low frame rate
 * and an on-device face detector that calls `onFace` while the tablet rests. No frame
 * leaves the tablet or is stored. [FaceSense] is the real one; [None] for tests.
 */
interface FaceWake {
    fun start(onFace: () -> Unit)
    fun stop()

    object None : FaceWake {
        override fun start(onFace: () -> Unit) {}
        override fun stop() {}
    }
}
