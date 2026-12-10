package app.homeframe.tablet

import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class DirectivesTest {
    @Test fun the_servers_shapes_parse() {
        assertEquals(Directive.ScreenPower(true), Directive.parse("""{"type":"screen_power","on":true}"""))
        assertEquals(Directive.ScreenPower(false), Directive.parse("""{"type":"screen_power","on":false}"""))
        assertEquals(Directive.Screensaver(true, "ambient"),
            Directive.parse("""{"type":"screensaver","state":"on","mode":"ambient","appearance":"dark"}"""))
        assertEquals(Directive.Screensaver(false, "black"), Directive.parse("""{"type":"screensaver","state":"off","mode":"black"}"""))
        assertEquals(Directive.Brightness(12), Directive.parse("""{"type":"brightness","percent":12}"""))
        assertEquals(Directive.Navigate("http://192.0.2.1:8080/panel"), Directive.parse("""{"type":"navigate","url":"http://192.0.2.1:8080/panel"}"""))
        assertEquals(Directive.Reload, Directive.parse("""{"type":"reload"}"""))
        assertEquals(Directive.Screenshot, Directive.parse("""{"type":"screenshot"}"""))
        assertEquals(Directive.RemoteTap(120.5, 40.0), Directive.parse("""{"type":"remote_tap","x":120.5,"y":40}"""))
        assertEquals(Directive.Ping, Directive.parse("""{"type":"ping"}"""))
    }

    @Test fun pi_only_and_unknown_directives_are_ignored() {
        for (t in listOf("kiosk_type", "screen_cycle", "leave_safe_mode", "hello", "pong", "something_new")) {
            assertEquals(Directive.Ignored(t), Directive.parse("""{"type":"$t"}"""))
        }
    }

    @Test fun malformed_frames_are_rejected() {
        assertNull(Directive.parse("not json"))
        assertNull(Directive.parse("[1,2]"))
        assertEquals(Directive.Ignored("remote_tap"), Directive.parse("""{"type":"remote_tap","x":"a"}"""))
        assertEquals(Directive.Ignored("navigate"), Directive.parse("""{"type":"navigate"}"""))
        assertEquals(Directive.Ignored("brightness"), Directive.parse("""{"type":"brightness"}"""))
        assertEquals(Directive.Brightness(100), Directive.parse("""{"type":"brightness","percent":250}"""))
        // A followed level is walked to (#112): the ramp is carried, within bounds.
        assertEquals(Directive.Brightness(40, 3000), Directive.parse("""{"type":"brightness","percent":40,"ramp_ms":3000}"""))
        assertEquals(Directive.Brightness(40, 30_000), Directive.parse("""{"type":"brightness","percent":40,"ramp_ms":999999}"""))
        assertEquals(Directive.Brightness(40, 0), Directive.parse("""{"type":"brightness","percent":40,"ramp_ms":-5}"""))
    }

    private fun controller() = ScreenController { "http://192.0.2.1:8080" }

    @Test fun screen_off_then_on_wakes_with_day_brightness() {
        val c = controller()
        assertEquals(listOf(Action.PowerOff), c.handle(Directive.ScreenPower(false)))
        assertEquals("off", c.reportedState())
        assertEquals(listOf(Action.PowerOn, Action.SetBrightness(100)), c.handle(Directive.ScreenPower(true)))
        assertEquals("on", c.reportedState())
    }

    @Test fun the_power_on_beside_a_resting_face_is_not_a_person_waking_it() {
        val c = controller()
        c.handle(Directive.ScreenPower(false))
        // The scheduler: power before the page, or after it; either way the wall rests.
        assertEquals(listOf(Action.PowerOn), c.handle(Directive.Screensaver(true, "ambient")))
        assertEquals(emptyList<Action>(), c.handle(Directive.ScreenPower(true)))
        assertEquals("screensaver", c.reportedState())
        assertEquals("ambient", c.applied)
    }

    @Test fun an_unknown_face_falls_back_to_black_and_off_wakes() {
        val c = controller()
        c.handle(Directive.Screensaver(true, "dim"))
        assertEquals("black", c.applied)
        c.handle(Directive.Screensaver(false, null))
        assertEquals(ScreenController.AWAKE, c.applied)
    }

    @Test fun dim_is_awake_at_night_brightness_and_a_touch_keeps_it() {
        val c = controller()
        c.handle(Directive.Screensaver(false, null))
        c.handle(Directive.ScreenPower(true))
        // A followed level carries its ramp to the glass (#112).
        assertEquals(listOf(Action.SetBrightness(60, 3000)), c.handle(Directive.Brightness(60, 3000)))
        assertEquals(listOf(Action.SetBrightness(12)), c.handle(Directive.Brightness(12)))
        assertEquals(emptyList<Action>(), c.onTouch())
        assertEquals(12, c.brightness)
    }

    @Test fun a_touch_on_a_black_screen_wakes_it() {
        val c = controller()
        c.handle(Directive.ScreenPower(false))
        assertEquals(listOf(Action.PowerOn, Action.SetBrightness(100)), c.onTouch())
        assertTrue(c.powered)
    }

    @Test fun navigate_is_made_absolute_and_the_rest_pass_through() {
        val c = controller()
        assertEquals(listOf(Action.Navigate("http://192.0.2.1:8080/panel")), c.handle(Directive.Navigate("/panel")))
        assertEquals(listOf(Action.Navigate("https://example.org/x")), c.handle(Directive.Navigate("https://example.org/x")))
        assertEquals(listOf(Action.Tap(1.0, 2.0)), c.handle(Directive.RemoteTap(1.0, 2.0)))
        assertEquals(listOf(Action.Reload), c.handle(Directive.Reload))
        assertEquals(listOf(Action.Screenshot), c.handle(Directive.Screenshot))
        assertEquals(listOf(Action.Pong), c.handle(Directive.Ping))
        assertEquals(emptyList<Action>(), c.handle(Directive.Ignored("kiosk_type")))
    }
}
