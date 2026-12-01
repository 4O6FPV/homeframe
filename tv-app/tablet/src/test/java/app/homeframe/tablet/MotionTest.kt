package app.homeframe.tablet

import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class MotionTest {
    private val w = 160
    private val h = 120
    private val stride = 176 // a row padded past the picture, as camera planes are

    /** A flat gray frame with a bright square at ([x], [y]). */
    private fun frame(grey: Int = 80, x: Int = -1, y: Int = 0, size: Int = 30, bright: Int = 220): ByteArray {
        val out = ByteArray(stride * h) { grey.toByte() }
        if (x >= 0) for (row in y until minOf(h, y + size)) for (col in x until minOf(w, x + size)) out[row * stride + col] = bright.toByte()
        return out
    }

    @Test fun a_still_room_is_not_motion_and_something_moving_is() {
        val d = MotionDetector()
        assertFalse("the first frame is a baseline", d.frame(frame(x = 10), w, h, stride, 0))
        assertFalse(d.frame(frame(x = 10), w, h, stride, 500))
        assertTrue(d.frame(frame(x = 90), w, h, stride, 1_000))
        assertFalse(d.frame(frame(x = 90), w, h, stride, 1_500))
    }

    @Test fun the_whole_picture_brightening_is_not_motion() {
        val d = MotionDetector()
        d.frame(frame(grey = 80, x = 10, bright = 200), w, h, stride, 0)
        // Auto exposure, or a lamp: every cell moves alike.
        assertFalse(d.frame(frame(grey = 110, x = 10, bright = 230), w, h, stride, 500))
    }

    @Test fun sensor_noise_is_not_motion() {
        val d = MotionDetector()
        val rnd = java.util.Random(7)
        val noisy = { ByteArray(stride * h) { (80 + rnd.nextInt(17) - 8).toByte() } }
        d.frame(noisy(), w, h, stride, 0)
        repeat(20) { assertFalse(d.frame(noisy(), w, h, stride, 500L * (it + 1))) }
    }

    @Test fun a_gap_or_a_new_size_starts_over() {
        val d = MotionDetector()
        d.frame(frame(x = 10), w, h, stride, 0)
        // The camera was closed for a while: what it saw then is not evidence.
        assertFalse(d.frame(frame(x = 90), w, h, stride, 10_000))
        assertTrue(d.frame(frame(x = 10), w, h, stride, 10_500))
        val small = ByteArray(80 * 60)
        assertFalse(d.frame(small, 80, 60, 80, 11_000))
        // Too small, or a buffer shorter than it says: no answer rather than a crash.
        assertFalse(d.frame(ByteArray(10), w, h, stride, 11_500))
    }

    @Test fun motion_needs_two_moving_frames_and_holds_until_quiet() {
        val m = MotionDebounce(needed = 2, holdMs = 30_000)
        assertNull("one odd frame is not a person", m.frame(true, 0))
        assertNull(m.frame(false, 500))
        assertNull(m.frame(true, 1_000))
        assertEquals(true, m.frame(true, 1_500))
        assertTrue(m.on)
        // Still moving: no news.
        assertNull(m.frame(true, 2_000))
        // Quiet frames hold it on...
        assertNull(m.frame(false, 20_000))
        assertNull(m.tick(31_999))
        // ...until the hold has passed since the last movement: then one OFF.
        assertEquals(false, m.frame(false, 32_000))
        assertFalse(m.on)
        assertNull(m.tick(60_000))
    }

    @Test fun motion_ends_even_when_the_frames_stop() {
        val m = MotionDebounce(needed = 2, holdMs = 30_000)
        m.frame(true, 0)
        assertEquals(true, m.frame(true, 500))
        // The camera closed (the screen came on, the stream stopped): time alone ends it.
        assertNull(m.tick(10_000))
        assertEquals(false, m.tick(30_500))
        // And a new start needs two frames again, not one left over.
        assertNull(m.frame(true, 31_000))
        assertEquals(true, m.frame(true, 31_500))
    }

    @Test fun the_motion_sensor_opens_the_camera_only_when_asked_and_allowed() {
        val on = CameraConfig(motionSensor = true)
        assertFalse("off by default", MotionPolicy.ownCamera(CameraConfig(), true, false, true))
        assertFalse(MotionPolicy.ownCamera(null, true, false, true))
        assertTrue(MotionPolicy.ownCamera(on, true, false, true))
        assertFalse("hot", MotionPolicy.ownCamera(on, true, true, true))
        assertFalse("unplugged", MotionPolicy.ownCamera(on, false, false, true))
        assertTrue(MotionPolicy.ownCamera(on.copy(onlyWhenPlugged = false), false, false, true))
        assertFalse("no permission", MotionPolicy.ownCamera(on, true, false, false))
    }

    @Test fun the_report_says_whose_frames() {
        assertEquals("stream", MotionPolicy.source(streamTap = true, ownOpen = false, faceWatching = true))
        assertEquals("face_wake", MotionPolicy.source(false, ownOpen = true, faceWatching = true))
        assertEquals("motion_sensor", MotionPolicy.source(false, ownOpen = true, faceWatching = false))
        assertNull(MotionPolicy.source(false, ownOpen = false, faceWatching = true))

        val base = DeviceState("on", 100, "0.1.0", null, false, null, false, 50, true, 30.0, "good", LockdownMode.HOME_APP, true)
        assertFalse("motion" in base.toJson())
        val seen = base.copy(motion = true, motionSource = "stream").toJson()
        assertEquals("true", seen["motion"].toString())
        assertEquals("\"stream\"", seen["motion_source"].toString())
    }
}
