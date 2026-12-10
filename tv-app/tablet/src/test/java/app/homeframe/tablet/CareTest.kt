package app.homeframe.tablet

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import kotlin.math.abs
import kotlin.math.roundToInt

class CareTest {
    private fun obj(text: String) = Json.parseToJsonElement(text).jsonObject

    // --- the setting ---------------------------------------------------------

    @Test fun everything_is_on_until_the_server_says() {
        val d = AgentConfig().display
        assertTrue(d.faceWake && d.autoBrightness && d.burnInShift)
        assertEquals(3, d.burnInMinutes)
        assertEquals(4, d.burnInPx)
    }

    @Test fun the_served_display_block_is_read_and_out_of_range_is_the_default() {
        val c = AgentConfig().merge(obj(
            """{"display":{"face_wake":false,"auto_brightness":false,"burn_in_shift":true,"burn_in_minutes":5,"burn_in_px":99}}""",
        ))
        assertFalse(c.display.faceWake)
        assertFalse(c.display.autoBrightness)
        assertEquals(5, c.display.burnInMinutes)
        assertEquals(4, c.display.burnInPx)
        // A reply without the block (the report's) changes nothing.
        assertEquals(c.display, c.merge(obj("""{"heartbeat_seconds":30}""")).display)
    }

    @Test fun the_screen_turns_with_the_tablet_unless_held_one_way_up() {
        assertEquals("auto", AgentConfig().display.orientation)
        assertEquals(android.content.pm.ActivityInfo.SCREEN_ORIENTATION_FULL_SENSOR, OrientationPolicy.requested("auto"))
        val held = AgentConfig().merge(obj("""{"display":{"orientation":"landscape_reverse"}}"""))
        assertEquals(android.content.pm.ActivityInfo.SCREEN_ORIENTATION_REVERSE_LANDSCAPE, OrientationPolicy.requested(held.display.orientation))
        // A word the app does not know is "auto", not a guess.
        assertEquals("auto", AgentConfig().merge(obj("""{"display":{"orientation":"sideways"}}""")).display.orientation)
    }

    @Test fun the_report_says_how_face_wake_and_the_light_stand() {
        val base = DeviceState("on", 100, "0.3.0", null, false, null, false, null, null, null, null, LockdownMode.NONE, true)
        val j = base.copy(faceWake = "watching_stream", lightLux = 123.456, glassBrightness = 61).toJson()
        assertEquals("\"watching_stream\"", j["face_wake"].toString())
        assertEquals("123.5", j["light_lux"].toString())
        assertEquals("61", j["glass_brightness"].toString())
        val none = base.toJson()
        assertNull(none["face_wake"]); assertNull(none["light_lux"]); assertNull(none["glass_brightness"])
    }

    // --- face wake -------------------------------------------------------------

    @Test fun faces_are_looked_for_only_while_the_screen_rests_or_is_black_but_awake() {
        fun watch(applied: String, powered: Boolean = true, enabled: Boolean = true, front: Boolean = true, interactive: Boolean = true) =
            FaceWakePolicy.watch(enabled, front, interactive, applied, powered)
        assertTrue(watch("clock"))
        assertTrue(watch("photos"))
        assertTrue(watch("off", powered = false))
        assertFalse(watch("awake")) // somebody is using it
        assertFalse(watch("night")) // never lights a bedroom for a passer-by
        assertFalse(watch("clock", enabled = false))
        assertFalse(watch("clock", front = false))
        assertFalse(watch("off", powered = false, interactive = false)) // the display is really off
    }

    @Test fun the_reported_state_names_where_frames_come_from_or_why_not() {
        assertEquals("off", FaceWakePolicy.state(false, true, false, null))
        assertEquals("idle", FaceWakePolicy.state(true, false, false, "no camera permission"))
        assertEquals("watching", FaceWakePolicy.state(true, true, false, null))
        assertEquals("watching_stream", FaceWakePolicy.state(true, true, true, null))
        assertEquals("no camera permission", FaceWakePolicy.state(true, true, false, "no camera permission"))
    }

    @Test fun one_face_frame_is_not_a_person_two_in_a_row_are() {
        val g = FaceGate(intervalMs = 500, needed = 2, cooldownMs = 10_000)
        assertTrue(g.look(0)); assertFalse(g.found(1, 0))
        assertFalse(g.look(200)) // too soon after the last look
        assertTrue(g.look(500)); assertFalse(g.found(0, 500)) // the streak breaks
        assertTrue(g.look(1000)); assertFalse(g.found(1, 1000))
        assertTrue(g.look(1500)); assertTrue(g.found(2, 1500)) // a wake
        assertFalse(g.look(2000)) // quiet after a wake
        assertFalse(g.look(11_000))
        assertTrue(g.look(11_500))
    }

    @Test fun watching_again_forgets_a_half_streak() {
        val g = FaceGate(intervalMs = 0, needed = 2, cooldownMs = 0)
        g.look(0); g.found(1, 0)
        g.reset()
        g.look(1); assertFalse(g.found(1, 1))
        g.look(2); assertTrue(g.found(1, 2))
    }

    @Test fun a_frame_is_shrunk_to_the_detectors_size_with_an_even_width() {
        // 1280x720 with a row stride wider than the row: shrunk by 3 to 426x240, then even.
        val w = 1280; val h = 720; val stride = 1344
        val luma = ByteArray(stride * h) { 0x80.toByte() }
        val p = FaceFrame.picture(luma, w, h, stride, 0)
        assertEquals(3, FaceFrame.step(w, h, 480))
        assertEquals(426, p.width)
        assertEquals(240, p.height)
        assertEquals(p.width * p.height, p.pixels.size)
        assertEquals(0, p.width % 2)
        assertEquals(FaceFrame.grey565(0x80), p.pixels[0])
        val turned = FaceFrame.picture(luma, w, h, stride, 90)
        assertEquals(240, turned.width); assertEquals(426, turned.height)
    }

    @Test fun a_frame_is_turned_upright_clockwise() {
        // 4x2 frame, values 0..7 row by row; no shrinking.
        val luma = ByteArray(8) { (it * 10).toByte() }
        fun grey(v: Int) = FaceFrame.grey565(v)
        val r90 = FaceFrame.picture(luma, 4, 2, 4, 90, maxSide = 4)
        // Turned clockwise: 2 wide, 4 high; the top row is the source's left column, bottom first.
        assertEquals(2, r90.width); assertEquals(4, r90.height)
        assertEquals(listOf(grey(40), grey(0)), r90.pixels.take(2))
        val r180 = FaceFrame.picture(luma, 4, 2, 4, 180, maxSide = 4)
        assertEquals(grey(70), r180.pixels[0])
        val r270 = FaceFrame.picture(luma, 4, 2, 4, 270, maxSide = 4)
        assertEquals(listOf(grey(30), grey(70)), r270.pixels.take(2))
    }

    @Test fun grey_is_the_same_level_in_every_channel() {
        assertEquals(0, FaceFrame.grey565(0).toInt())
        assertEquals(0xffff.toShort(), FaceFrame.grey565(255))
    }

    @Test fun the_front_cameras_turn_is_sensor_plus_display() {
        assertEquals(270, FaceFrame.rotation(270, 0))
        assertEquals(0, FaceFrame.rotation(270, 90))
        assertEquals(90, FaceFrame.rotation(90, 0))
        assertEquals(180, FaceFrame.rotation(90, 90))
    }

    @Test fun the_stream_face_output_keeps_the_streams_shape_and_is_small() {
        val offered = listOf(1920 to 1080, 1280 to 720, 640 to 480, 640 to 360, 320 to 240)
        assertEquals(640 to 360, CameraChoice.faceSize(offered, 1280, 720))
        assertEquals(640 to 480, CameraChoice.faceSize(offered, 1024, 768))
        assertNull(CameraChoice.faceSize(emptyList(), 1280, 720))
    }

    // --- burn-in ---------------------------------------------------------------

    @Test fun the_page_moves_only_lit_shown_and_untouched() {
        assertTrue(BurnInPolicy.shift(true, true, false, 60_000))
        assertFalse(BurnInPolicy.shift(true, true, false, 59_999)) // a finger was just on it
        assertFalse(BurnInPolicy.shift(true, false, false, 120_000))
        assertFalse(BurnInPolicy.shift(true, true, true, 120_000)) // black: nothing to burn
        assertFalse(BurnInPolicy.shift(false, true, false, 120_000))
    }

    @Test fun the_shift_walks_one_pixel_at_a_time_and_never_strays() {
        val s = PixelShift(4)
        assertEquals(0 to 0, s.offset)
        var last = s.offset
        val seen = mutableSetOf(last)
        repeat(400) {
            val now = s.next()
            assertEquals(1, abs(now.first - last.first) + abs(now.second - last.second))
            assertTrue(abs(now.first) <= 4 && abs(now.second) <= 4)
            seen += now
            last = now
        }
        assertEquals(81, seen.size) // every spot of the 9x9 square, so no edge sits still
    }

    @Test fun a_one_pixel_shift_still_moves() {
        val s = PixelShift(1)
        val a = s.next(); val b = s.next()
        assertTrue(a != (0 to 0) && b != a)
    }

    // --- brightness --------------------------------------------------------------

    @Test fun a_ramp_walks_to_the_level_and_ends_on_it() {
        val r = BrightnessRamp()
        assertFalse(r.running)
        r.start(from = 90, to = 30, durationMs = 3_000, nowMs = 1_000)
        assertTrue(r.running)
        assertEquals(90, r.at(1_000))
        assertEquals(60, r.at(2_500))
        assertTrue(r.running)
        assertEquals(30, r.at(4_000))
        assertFalse(r.running)
        assertEquals(30, r.at(9_000))
        // Upward too, and never past the level when the clock ran on.
        r.start(from = 10, to = 20, durationMs = 1_000, nowMs = 0)
        assertEquals(15, r.at(500))
        assertEquals(20, r.at(60_000))
    }

    @Test fun a_ramp_to_the_same_level_or_of_no_length_is_not_one() {
        val r = BrightnessRamp()
        r.start(from = 50, to = 50, durationMs = 3_000, nowMs = 0)
        assertFalse(r.running)
        r.start(from = 50, to = 80, durationMs = 0, nowMs = 0)
        assertFalse(r.running)
        assertEquals(80, r.at(0))
        r.start(from = 50, to = 80, durationMs = 3_000, nowMs = 0)
        r.stop()
        assertFalse(r.running)
    }

    @Test fun no_light_sensor_is_the_servers_level() {
        val a = AutoBrightness()
        assertEquals(80, a.step(80, night = false))
    }

    @Test fun a_dark_room_dims_to_the_floor_a_lit_one_is_the_servers_level() {
        val a = AutoBrightness(floor = 0.25, fullLux = 300.0)
        a.sample(0f, 0)
        assertEquals(25, a.step(100, night = false))
        val b = AutoBrightness(floor = 0.25, fullLux = 300.0)
        b.sample(2_000f, 0)
        assertEquals(100, b.step(100, night = false))
        assertEquals(50, b.step(50, night = false)) // never above the server's word
    }

    @Test fun the_curve_rises_with_the_light() {
        val a = AutoBrightness()
        assertEquals(0.25, a.curve(0.0), 1e-9)
        assertTrue(a.curve(10.0) < a.curve(100.0))
        assertEquals(1.0, a.curve(300.0), 1e-9)
        assertEquals(1.0, a.curve(30_000.0), 1e-9)
    }

    @Test fun the_night_face_stays_dim_whatever_the_room() {
        val a = AutoBrightness(floor = 0.25)
        a.sample(1_000f, 0)
        assertEquals(3, a.step(12, night = true))
        assertEquals(1, a.step(2, night = true))
    }

    @Test fun light_flicker_does_not_flicker_the_screen() {
        val a = AutoBrightness(tauMs = 4_000, deadband = 0.08, stepPerTick = 3)
        a.sample(100f, 0)
        val start = a.step(100, night = false)
        // A lamp's flicker around 100 lux, half a second apart: the level holds.
        var t = 0L
        repeat(40) { i ->
            t += 500
            a.sample(if (i % 2 == 0) 70f else 140f, t)
            assertEquals(start, a.step(100, night = false))
        }
    }

    @Test fun a_lamp_switched_off_walks_down_and_a_new_ceiling_applies_at_once() {
        val a = AutoBrightness(tauMs = 4_000, deadband = 0.08, stepPerTick = 3)
        a.sample(300f, 0)
        assertEquals(100, a.step(100, night = false))
        var t = 0L
        var last = 100
        var steps = 0
        while (last > 30 && steps < 200) {
            t += 500
            a.sample(0f, t)
            val now = a.step(100, night = false)
            assertTrue(last - now in 0..3) // never a jump
            last = now
            steps++
        }
        assertTrue(last <= 30)
        // The server dims for the night: straight there, no walk.
        assertEquals((12 * a.fraction).roundToInt().coerceIn(1, 12), a.step(12, night = false))
        // And back up to the day level: at once too, at the room's fraction of it.
        assertEquals((100 * a.fraction).roundToInt(), a.step(100, night = false))
    }
}
