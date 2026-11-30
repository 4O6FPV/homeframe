package app.homeframe.tablet

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class CameraTest {
    private val secret = "rtsp://hall:s3cretPass@192.0.2.10:8554/hall_tablet"

    private fun obj(s: String) = Json.parseToJsonElement(s).jsonObject

    @Test fun the_served_camera_config_is_read_with_defaults() {
        val cfg = AgentConfig().merge(obj(
            """{"camera":{"enabled":true,"url":"$secret","only_when_plugged":false,"resolution":"640x480","fps":10,"bitrate_kbps":800}}""",
        )).camera!!
        assertEquals(CameraConfig(true, secret, false, 640, 480, 10, 800), cfg)

        val odd = CameraConfig.from(obj("""{"enabled":true,"resolution":"huge","fps":99,"bitrate_kbps":5}"""))
        assertEquals(CameraConfig(enabled = true), odd)
        assertNull(CameraConfig.parseSize("4000x3000"))
        assertEquals(1920 to 1080, CameraConfig.parseSize("1920x1080"))
    }

    @Test fun a_heartbeat_reply_without_camera_keeps_it() {
        val withCamera = AgentConfig().merge(obj("""{"camera":{"enabled":true,"url":"$secret"}}"""))
        val after = withCamera.merge(obj("""{"ok":true,"heartbeat_seconds":30}"""))
        assertEquals(withCamera.camera, after.camera)
        assertNull(AgentConfig().merge(obj("""{"ok":true}""")).camera)
    }

    @Test fun neither_config_says_the_url_or_pin_when_printed() {
        val cfg = AgentConfig(exitPin = "482913").merge(obj("""{"camera":{"enabled":true,"url":"$secret"}}"""))
        val printed = cfg.toString()
        assertFalse(printed, "s3cretPass" in printed)
        assertFalse(printed, "482913" in printed)
        assertTrue(printed, "rtsp://***@192.0.2.10:8554/hall_tablet" in printed)
    }

    @Test fun when_to_stream() {
        val p = CameraPolicy()
        val on = CameraConfig(enabled = true, url = secret)
        assertEquals(CameraDecision(true), p.decide(on, plugged = true, batteryTempC = 30.0, hasPermission = true))
        assertEquals(CameraDecision(false), p.decide(null, true, 30.0, true))
        assertEquals(CameraDecision(false), p.decide(on.copy(enabled = false), true, 30.0, true))
        assertEquals(CameraDecision(false, "no stream URL"), p.decide(on.copy(url = null), true, 30.0, true))
        assertEquals(CameraDecision(false, "unplugged"), p.decide(on, false, 30.0, true))
        assertEquals(CameraDecision(false, "unplugged"), p.decide(on, null, 30.0, true))
        assertEquals(CameraDecision(true), p.decide(on.copy(onlyWhenPlugged = false), false, 30.0, true))
        assertEquals(CameraDecision(false, "no camera permission"), p.decide(on, true, 30.0, false))
    }

    @Test fun a_hot_tablet_stops_until_it_has_cooled() {
        val p = CameraPolicy()
        val on = CameraConfig(enabled = true, url = secret)
        assertTrue(p.decide(on, true, 41.9, true).stream)
        val hot = p.decide(on, true, 42.0, true)
        assertFalse(hot.stream)
        assertEquals("too hot (42.0 °C)", hot.reason)
        // Under the line but not cool yet: still off, so it does not flap.
        assertFalse(p.decide(on, true, 40.5, true).stream)
        assertTrue(p.decide(on, true, 38.9, true).stream)
    }

    @Test fun the_camera_size_and_rate_are_chosen_from_what_it_offers() {
        val offered = listOf(3840 to 2160, 1920 to 1080, 1280 to 720, 640 to 480, 1080 to 1920)
        assertEquals(1280 to 720, CameraChoice.size(offered, 1280 to 720))
        // Never bigger than asked when something smaller is offered...
        assertEquals(640 to 480, CameraChoice.size(listOf(1920 to 1080, 640 to 480), 1280 to 720))
        // ...else the nearest, in the same orientation.
        assertEquals(1920 to 1080, CameraChoice.size(listOf(3840 to 2160, 1920 to 1080), 1000 to 600))
        assertEquals(1920 to 1080, CameraChoice.size(listOf(1080 to 1920, 1920 to 1080), 1280 to 720))
        assertNull(CameraChoice.size(emptyList(), 1280 to 720))

        val ranges = listOf(15 to 15, 5 to 30, 30 to 30, 7 to 15)
        assertEquals(7 to 15, CameraChoice.fpsRange(ranges, 10))
        assertEquals(15 to 15, CameraChoice.fpsRange(ranges, 15))
        assertEquals(5 to 30, CameraChoice.fpsRange(ranges, 5))
        assertEquals(15 to 15, CameraChoice.fpsRange(listOf(15 to 15, 30 to 30), 5))
        assertNull(CameraChoice.fpsRange(emptyList(), 5))
    }

    @Test fun the_report_says_the_camera_only_when_configured() {
        val base = DeviceState("on", 100, "0.1.0", null, false, null, false, 50, true, 30.0, "good", LockdownMode.HOME_APP, true)
        val none = base.toJson()
        assertFalse("camera_streaming" in none)
        assertFalse("camera_error" in none)
        val down = base.copy(cameraStreaming = false, cameraError = "too hot (43.0 °C)").toJson()
        assertEquals("false", down["camera_streaming"].toString())
        assertEquals("\"too hot (43.0 °C)\"", down["camera_error"].toString())
        val up = base.copy(cameraStreaming = true).toJson()
        assertEquals("null", up["camera_error"].toString())
    }

    @Test fun the_server_can_ask_for_the_config_again() {
        assertEquals(Directive.Reconfigure, Directive.parse("""{"type":"agent_config"}"""))
        assertEquals(emptyList<Action>(), ScreenController { "http://h" }.handle(Directive.Reconfigure))
    }

    // --- only when nobody is home --------------------------------------------------------

    @Test fun the_mode_is_read_and_an_old_server_means_always() {
        val away = CameraConfig.from(obj("""{"enabled":false,"mode":"away","url":"$secret","motion_sensor":true}"""))
        assertEquals(CameraMode.AWAY, away.mode)
        assertTrue(away.motionSensor)
        assertEquals(CameraMode.ALWAYS, CameraConfig.from(obj("""{"enabled":true,"url":"$secret"}""")).mode)
        assertEquals(CameraMode.OFF, CameraConfig.from(obj("""{"url":"$secret"}""")).mode)
        // A mode this app does not know is off, not a guess.
        assertEquals(CameraMode.OFF, CameraConfig.from(obj("""{"enabled":true,"mode":"sometimes","url":"$secret"}""")).mode)
        assertFalse(CameraConfig().motionSensor)
        assertFalse("s3cretPass" in away.toString())
    }

    @Test fun away_streams_only_while_the_house_is_known_to_be_empty() {
        val p = CameraPolicy()
        val away = CameraConfig(url = secret, mode = CameraMode.AWAY)
        assertEquals(CameraDecision(false, CameraPolicy.AWAY_UNKNOWN), p.decide(away, true, 30.0, true, houseEmpty = null))
        assertEquals(CameraDecision(false, CameraPolicy.AWAY_HOME), p.decide(away, true, 30.0, true, houseEmpty = false))
        assertEquals(CameraDecision(true), p.decide(away, true, 30.0, true, houseEmpty = true))
        // An old server's `enabled` (false while somebody is home) does not turn `away` off...
        assertEquals(CameraDecision(true), p.decide(away.copy(enabled = false), true, 30.0, true, houseEmpty = true))
        // ...and `always` does not care who is home.
        val always = CameraConfig(enabled = true, url = secret)
        assertEquals(CameraDecision(true), p.decide(always, true, 30.0, true, houseEmpty = false))
        assertEquals(CameraDecision(true), p.decide(always, true, 30.0, true, houseEmpty = null))
        assertEquals(CameraDecision(false), p.decide(away.copy(mode = CameraMode.OFF), true, 30.0, true, houseEmpty = true))
    }

    @Test fun away_keeps_the_charger_heat_and_permission_guards() {
        val p = CameraPolicy()
        val away = CameraConfig(url = secret, mode = CameraMode.AWAY)
        assertEquals(CameraDecision(false, "unplugged"), p.decide(away, false, 30.0, true, houseEmpty = true))
        assertEquals(CameraDecision(false, "no camera permission"), p.decide(away, true, 30.0, false, houseEmpty = true))
        assertEquals(CameraDecision(false, "no stream URL"), p.decide(away.copy(url = null), true, 30.0, true, houseEmpty = true))
        val hot = p.decide(away, true, 42.5, true, houseEmpty = true)
        assertEquals(CameraDecision(false, "too hot (42.5 °C)"), hot)
        assertTrue(p.hot)
        // Heat is tracked even while somebody is home, so it is not forgotten on the way out.
        assertFalse(p.decide(away, true, 40.0, true, houseEmpty = false).stream)
        assertFalse(p.decide(away, true, 40.0, true, houseEmpty = true).stream)
        assertTrue(p.decide(away, true, 38.0, true, houseEmpty = true).stream)
        assertFalse(p.hot)
    }

    @Test fun the_houses_answer_is_forgotten_when_not_heard_again() {
        val h = HousePresence(maxAgeMs = 180_000)
        assertNull(h.empty(0))
        h.heard(true, 1_000)
        assertEquals(true, h.empty(100_000))
        assertNull(h.empty(181_001)) // cut off from the server: unknown, so off
        h.heard(false, 200_000)
        assertEquals(false, h.empty(200_000))
        h.heard(null, 210_000)
        assertNull(h.empty(210_000))
    }

    @Test fun the_server_says_the_house_changed() {
        assertEquals(Directive.CameraPresence(true), Directive.parse("""{"type":"camera_presence","house_empty":true}"""))
        assertEquals(Directive.CameraPresence(false), Directive.parse("""{"type":"camera_presence","house_empty":false}"""))
        assertEquals(Directive.CameraPresence(null), Directive.parse("""{"type":"camera_presence","house_empty":null}"""))
        assertEquals(Directive.CameraPresence(null), Directive.parse("""{"type":"camera_presence"}"""))
        assertEquals(Directive.CameraPresence(null), Directive.parse("""{"type":"camera_presence","house_empty":"yes"}"""))
        assertEquals(emptyList<Action>(), ScreenController { "http://h" }.handle(Directive.CameraPresence(true)))
    }
}
