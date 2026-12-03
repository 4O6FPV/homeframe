package app.homeframe.tablet

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class LogicTest {
    // backend/homeframe/core/discovery.py `proof`, computed in Python:
    // hmac.new(b"s3cret", ("ab" * 16 + "\n192.0.2.10:8080").encode(), sha256).hexdigest()
    private val serverSays = "df276e33d36e3a4452c2b880ab8a42076cc0d339992538ba954f31c023a94689"

    @Test fun the_proof_matches_the_servers() {
        assertEquals(serverSays, Proof.expected("s3cret", "ab".repeat(16), "192.0.2.10:8080"))
        assertTrue(Proof.verify("s3cret", "ab".repeat(16), "192.0.2.10:8080", serverSays))
    }

    @Test fun a_proof_over_another_address_or_secret_fails() {
        assertFalse(Proof.verify("s3cret", "ab".repeat(16), "192.0.2.11:8080", serverSays))
        assertFalse(Proof.verify("other", "ab".repeat(16), "192.0.2.10:8080", serverSays))
        assertFalse(Proof.verify("s3cret", "ab".repeat(16), "192.0.2.10:8080", null))
        assertFalse(Proof.verify("", "ab".repeat(16), "192.0.2.10:8080", serverSays))
    }

    @Test fun the_signed_host_is_the_host_header_okhttp_sends() {
        assertEquals("192.0.2.10:8080", Proof.hostHeader("http://192.0.2.10:8080"))
        assertEquals("192.0.2.10", Proof.hostHeader("http://192.0.2.10:80"))
        assertEquals("192.0.2.10", Proof.hostHeader("http://192.0.2.10"))
        assertEquals("http://192.0.2.10:8080", Proof.baseUrl("192.0.2.10", 8080))
    }

    @Test fun nonces_are_what_the_server_accepts() {
        val n = Proof.newNonce()
        assertTrue(Regex("^[0-9a-f]{32}$").matches(n))
    }

    @Test fun the_kiosk_url_carries_the_token_like_the_pi() {
        assertEquals("http://192.0.2.1:8080/panel?token=abc", Urls.kiosk("http://192.0.2.1:8080/", "/panel", "abc"))
        assertEquals("http://h:1/panel?x=1&token=a%2Bb", Urls.kiosk("http://h:1", "/panel?x=1", "a+b"))
        assertEquals("http://h:1/panel", Urls.bare("http://h:1/panel?token=secret"))
        assertEquals("ws://h:1/api/agent/ws", Urls.websocket("http://h:1/"))
        assertEquals("wss://h/api/agent/ws", Urls.websocket("https://h"))
    }

    @Test fun backoff_doubles_to_a_minute_and_resets() {
        val b = Backoff()
        assertEquals(listOf(2_000L, 4_000L, 8_000L, 16_000L, 32_000L, 60_000L, 60_000L), List(7) { b.next() })
        b.reset()
        assertEquals(2_000L, b.next())
    }

    @Test fun a_hung_page_is_ended_after_the_limit_and_the_clock_restarts_once_it_answers() {
        val h = HangWatch(20_000)
        assertFalse(h.unresponsive(1_000))
        assertFalse(h.unresponsive(6_000))
        assertFalse(h.unresponsive(11_000))
        assertFalse(h.unresponsive(16_000))
        assertFalse(h.unresponsive(20_999))
        assertTrue(h.unresponsive(21_000))
        h.responsive()
        assertFalse(h.unresponsive(30_000))
        assertFalse(h.unresponsive(35_000))
        assertFalse(h.unresponsive(40_000))
        assertFalse(h.unresponsive(45_000))
        assertTrue(h.unresponsive(50_000))
    }

    @Test fun stalls_apart_are_separate_episodes_and_never_add_up() {
        val h = HangWatch(20_000)
        // A heavy page stalls 5 s; minutes later another; no "responsive" in between.
        assertFalse(h.unresponsive(0))
        assertFalse(h.unresponsive(5_000))
        assertFalse(h.unresponsive(300_000))
        assertFalse(h.unresponsive(305_000))
        assertFalse(h.unresponsive(315_000))
        assertTrue(h.unresponsive(320_000))
    }

    @Test fun the_home_role_decides_who_is_home() {
        val us = "app.homeframe.tablet"
        // The role, where Android has it: the HOME lookup's answer (always us on API 30+
        // without a <queries> entry) no longer counts (#87).
        assertFalse(Policy.isHome(roleAvailable = true, roleHeld = false, defaultHomePackage = us, ownPackage = us))
        assertTrue(Policy.isHome(roleAvailable = true, roleHeld = true, defaultHomePackage = "android", ownPackage = us))
        // No home role on this device: the default HOME activity.
        assertTrue(Policy.isHome(roleAvailable = false, roleHeld = false, defaultHomePackage = us, ownPackage = us))
        assertFalse(Policy.isHome(roleAvailable = false, roleHeld = false, defaultHomePackage = "other.launcher", ownPackage = us))
        assertFalse(Policy.isHome(roleAvailable = false, roleHeld = false, defaultHomePackage = null, ownPackage = us))
    }

    @Test fun lockdown_mode() {
        assertEquals(LockdownMode.DEVICE_OWNER, Policy.lockdown(true, false))
        assertEquals(LockdownMode.HOME_APP, Policy.lockdown(false, true))
        assertEquals(LockdownMode.NONE, Policy.lockdown(false, false))
        assertTrue(Policy.powerOk(LockdownMode.DEVICE_OWNER, null))
        // Home app: the black window plus the tablet's own timeout is a real off...
        assertTrue(Policy.powerOk(LockdownMode.HOME_APP, 2L * 60 * 1000))
        // ...but not with a timeout a night would outlast, or none we can read.
        assertFalse(Policy.powerOk(LockdownMode.HOME_APP, 2L * 60 * 60 * 1000))
        assertFalse(Policy.powerOk(LockdownMode.HOME_APP, null))
        assertFalse(Policy.powerOk(LockdownMode.NONE, 0))
    }

    @Test fun the_watchdog_never_fights_an_unlocked_tablet_or_maintenance() {
        assertTrue(Policy.reclaimFront(LockdownMode.HOME_APP, foreground = false, provisioned = true, maintenance = false))
        assertTrue(Policy.reclaimFront(LockdownMode.DEVICE_OWNER, foreground = false, provisioned = true, maintenance = false))
        assertFalse(Policy.reclaimFront(LockdownMode.NONE, foreground = false, provisioned = true, maintenance = false))
        assertFalse(Policy.reclaimFront(LockdownMode.HOME_APP, foreground = false, provisioned = true, maintenance = true))
        assertFalse(Policy.reclaimFront(LockdownMode.HOME_APP, foreground = true, provisioned = true, maintenance = false))
        assertFalse(Policy.reclaimFront(LockdownMode.HOME_APP, foreground = false, provisioned = false, maintenance = false))
        // A system prompt (ADB's "Allow wireless debugging?") keeps the front for a while...
        assertFalse(Policy.reclaimFront(LockdownMode.HOME_APP, false, true, false, "com.android.systemui", 20_000))
        // ...not for ever: somebody left in Settings gets the wall back.
        assertTrue(Policy.reclaimFront(LockdownMode.HOME_APP, false, true, false, "com.android.settings", 6L * 60 * 1000))
        // Any other app is covered as before.
        assertTrue(Policy.reclaimFront(LockdownMode.HOME_APP, false, true, false, "com.example.game", 20_000))
    }

    @Test fun five_corner_taps_in_three_seconds_open_the_exit() {
        val d = ExitTapDetector()
        val hits = (0 until 5).map { d.onTap(10f, 10f, 1_000L + it * 500, 100f) }
        assertEquals(listOf(false, false, false, false, true), hits)
        // and it starts over afterwards
        assertFalse(d.onTap(10f, 10f, 4_000, 100f))
    }

    @Test fun slow_or_scattered_taps_do_not() {
        val slow = ExitTapDetector()
        assertFalse((0 until 5).map { slow.onTap(10f, 10f, it * 900L, 100f) }.any { it })
        val scattered = ExitTapDetector()
        val taps = listOf(10f to 10f, 10f to 10f, 500f to 300f, 10f to 10f, 10f to 10f, 10f to 10f)
        assertFalse(taps.mapIndexed { i, (x, y) -> scattered.onTap(x, y, i * 100L, 100f) }.any { it })
    }

    @Test fun css_pixels_scale_to_view_pixels() {
        assertEquals(Pair(300f, 150f), Policy.cssToView(150.0, 75.0, 2f))
    }

    @Test fun config_merges_and_absent_keys_change_nothing() {
        val served = Json.parseToJsonElement(
            """{"kiosk_path":"/panel","heartbeat_seconds":30,"screen":{},"tablet":{"exit_pin":"2468"}}""",
        ).jsonObject
        val c = AgentConfig(kioskPath = "/old", heartbeatSeconds = 60).merge(served)
        assertEquals(AgentConfig("/panel", 30, "2468"), c)
        val reply = Json.parseToJsonElement("""{"ok":true,"heartbeat_seconds":1}""").jsonObject
        assertEquals(c, c.merge(reply)) // 1 s is out of range; nothing else mentioned
        assertEquals("1357", AgentConfig().merge(Json.parseToJsonElement("""{"exit_pin":"1357"}""").jsonObject).exitPin)
        assertNull(AgentConfig().merge(Json.parseToJsonElement("""{"kiosk_path":"javascript:x"}""").jsonObject).exitPin)
    }

    @Test fun the_report_has_the_pi_fields_and_the_android_ones() {
        val r = DeviceState(
            screenState = "on", brightness = 80, agentVersion = "0.1.0", memoryMb = 123.456, touched = true,
            pagePainting = true, powerOk = false, battery = 67, plugged = true, batteryTempC = 31.25,
            batteryHealth = DeviceState.healthName(2), lockdown = LockdownMode.HOME_APP, appForeground = true,
            charging = DeviceState.charging(4),
        ).toJson()
        assertEquals(JsonPrimitive(false), r["charging"]) // status 4: plugged and holding at a charge limit
        assertEquals(JsonPrimitive("on"), r["screen_state"])
        assertEquals(JsonPrimitive(80), r["brightness"])
        assertEquals(JsonPrimitive(123.5), r["memory_mb"])
        assertEquals(JsonPrimitive(true), r["touched"])
        assertEquals(JsonPrimitive(true), r["page_painting"])
        assertEquals(JsonPrimitive(false), r["power_ok"])
        assertEquals(JsonPrimitive("android"), r["platform"])
        assertEquals(JsonPrimitive(67), r["battery"])
        assertEquals(JsonPrimitive(true), r["plugged"])
        assertEquals(JsonPrimitive(31.3), r["battery_temp_c"])
        assertEquals(JsonPrimitive("good"), r["battery_health"])
        assertEquals(JsonPrimitive("home_app"), r["lockdown"])
        assertEquals(JsonPrimitive(true), r["app_foreground"])
    }

    @Test fun unknown_values_are_left_out_of_the_report() {
        val r = DeviceState("off", 0, "0.1.0", null, false, null, true, null, null, null, null,
            LockdownMode.DEVICE_OWNER, false).toJson()
        for (k in listOf("memory_mb", "page_painting", "battery", "plugged", "battery_temp_c", "battery_health", "charging")) {
            assertFalse(k, r.containsKey(k))
        }
        assertEquals(JsonPrimitive("device_owner"), r["lockdown"])
        assertFalse(r.containsKey("crashes"))
        assertFalse(r.containsKey("last_crash"))
    }

    @Test fun a_report_carries_the_crash_count_and_the_trace_cut_to_size() {
        val r = DeviceState("on", 50, "0.15.0", null, false, null, true, null, null, null, null,
            LockdownMode.HOME_APP, true, crashes = 3, lastCrash = "x".repeat(CrashText.MAX + 50)).toJson()
        assertEquals(JsonPrimitive(3), r["crashes"])
        assertEquals(CrashText.MAX, (r["last_crash"] as JsonPrimitive).content.length)
        val quiet = DeviceState("on", 50, "0.15.0", null, false, null, true, null, null, null, null,
            LockdownMode.HOME_APP, true, crashes = 3, lastCrash = "").toJson()
        assertFalse(quiet.containsKey("last_crash"))
    }

    @Test fun charging_is_android_s_battery_status() {
        assertEquals(true, DeviceState.charging(2))
        assertEquals(true, DeviceState.charging(5))
        assertEquals(false, DeviceState.charging(3))
        assertEquals(false, DeviceState.charging(4))
        assertNull(DeviceState.charging(1))
        assertNull(DeviceState.charging(-1))
    }

    @Test fun battery_words_and_percent() {
        assertEquals("overheat", DeviceState.healthName(3))
        assertEquals("unknown", DeviceState.healthName(99))
        assertEquals(50, DeviceState.percent(50, 100))
        assertEquals(null, DeviceState.percent(-1, 100))
    }

    @Test fun movement_needs_a_jolt_and_cools_down() {
        val m = MovementDetector(threshold = 1.5f, cooldownMs = 3_000)
        assertFalse(m.sample(0f, 0f, 9.8f, 0))
        assertFalse(m.sample(0.1f, 0f, 9.8f, 100))      // sensor noise
        assertTrue(m.sample(2f, 0f, 9.8f, 200))          // a bump
        assertFalse(m.sample(0f, 0f, 9.8f, 300))         // inside the cooldown
        assertTrue(m.sample(3f, 0f, 9.8f, 4_000))
    }

    @Test fun proximity_fires_on_the_near_edge_only() {
        val p = ProximityEdge(cooldownMs = 0)
        assertFalse(p.sample(5f, 5f, 0))
        assertTrue(p.sample(0f, 5f, 10))
        assertFalse(p.sample(0f, 5f, 20))  // still near
        assertFalse(p.sample(5f, 5f, 30))
        assertTrue(p.sample(0f, 5f, 40))
    }
}
