package app.homeframe.tablet

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertSame
import org.junit.Assert.assertTrue
import org.junit.Test

class CallCameraTest {
    private fun call(
        state: String = "live", id: String = "c1", mode: String = "live",
        video: String? = """{"send":true,"receive":false,"upside_down":false,"native":true,"off":false}""",
    ): JsonObject = json.parseToJsonElement(
        """{"id":"$id","state":"$state","mode":"$mode"${video?.let { ""","video":$it""" } ?: ""}}""",
    ).jsonObject

    private fun step(
        call: JsonObject, activeId: String? = null, askedId: String? = null,
        foreground: Boolean = true, hot: Boolean = false, permitted: Boolean = true,
    ) = CallCameraPlan.step(call, activeId, askedId, foreground, hot, permitted)

    @Test fun the_camera_is_wanted_only_on_a_live_call_whose_view_says_the_app_sends() {
        assertTrue(CallCameraPlan.wanted(call()))
        // Ringing, or over: never.
        assertFalse(CallCameraPlan.wanted(call(state = "ringing")))
        assertFalse(CallCameraPlan.wanted(call(state = "ended")))
        // A server from before this, a call with no camera, the switch off, a call that answered itself.
        assertFalse(CallCameraPlan.wanted(call(video = null)))
        assertFalse(CallCameraPlan.wanted(call(video = """{"send":false,"receive":true,"upside_down":false}""")))
        // A wall's view (the page has the camera there): not the app's.
        assertFalse(CallCameraPlan.wanted(call(video = """{"send":true,"receive":false,"upside_down":false}""")))
        // The person turned it off.
        assertFalse(CallCameraPlan.wanted(call(video = """{"send":true,"native":true,"off":true}""")))
        // A message to a speaker is not a call.
        assertFalse(CallCameraPlan.wanted(call(mode = "walkie")))
        // Anything that is not plainly yes is no.
        assertFalse(CallCameraPlan.wanted(call(video = """{"send":"yes","native":true}""")))
        assertFalse(CallCameraPlan.wanted(call(video = """[]""")))
    }

    @Test fun a_live_call_starts_the_camera_once_and_its_end_stops_it() {
        assertEquals(CallCameraPlan.Step.START, step(call()))
        assertNull(step(call(), activeId = "c1"))
        assertEquals(CallCameraPlan.Step.STOP, step(call(state = "ended", video = """{"send":false}"""), activeId = "c1"))
        // Nothing to stop.
        assertNull(step(call(state = "ended", video = """{"send":false}""")))
        assertNull(step(call(state = "ringing")))
        // Another call's news (a second one ringing here) does not close this call's camera.
        assertNull(step(call(state = "ringing", id = "c2"), activeId = "c1"))
        assertNull(step(call(state = "ended", id = "c2"), activeId = "c1"))
        // A new live call takes over.
        assertEquals(CallCameraPlan.Step.START, step(call(id = "c2"), activeId = "c1"))
        assertNull(step(json.parseToJsonElement("""{"state":"live"}""").jsonObject, activeId = "c1"))
    }

    @Test fun stop_camera_closes_it_and_start_camera_opens_it_again() {
        val off = call(video = """{"send":true,"native":true,"off":true}""")
        assertEquals(CallCameraPlan.Step.STOP, step(off, activeId = "c1"))
        assertNull(step(off))
        assertEquals(CallCameraPlan.Step.START, step(call()))
    }

    @Test fun the_camera_is_open_only_with_the_kiosk_in_front_and_the_tablet_cool() {
        assertNull(step(call(), foreground = false))
        assertEquals(CallCameraPlan.Step.STOP, step(call(), activeId = "c1", foreground = false))
        assertEquals(CallCameraPlan.Step.START, step(call(), foreground = true))
        assertNull(step(call(), hot = true))
        assertEquals(CallCameraPlan.Step.STOP, step(call(), activeId = "c1", hot = true))
    }

    @Test fun the_permission_is_asked_once_a_call_and_only_when_a_live_call_needs_it() {
        // Never while it rings, never without the switch (the view says no `send`).
        assertNull(step(call(state = "ringing"), permitted = false))
        assertNull(step(call(video = """{"send":false}"""), permitted = false))
        // Never from behind another app: the question needs the kiosk.
        assertNull(step(call(), permitted = false, foreground = false))
        assertEquals(CallCameraPlan.Step.ASK, step(call(), permitted = false))
        // Asked, and still without it: refused. The page says so; no second question this call.
        assertEquals(CallCameraPlan.Step.DENIED, step(call(), askedId = "c1", permitted = false))
        // Asked and allowed.
        assertEquals(CallCameraPlan.Step.START, step(call(), askedId = "c1", permitted = true))
        // The next call may ask again (Android itself stops asking after two refusals).
        assertEquals(CallCameraPlan.Step.ASK, step(call(id = "c2"), askedId = "c1", permitted = false))
        // The person turned the camera off: nothing to ask for.
        assertNull(step(call(video = """{"send":true,"native":true,"off":true}"""), permitted = false))
    }

    @Test fun the_others_stand_down_once_before_the_call_and_resume_once_after() {
        val said = mutableListOf<String>()
        val h = CameraHandover(standDown = { said += "stand down" }, resume = { said += "resume" })
        assertFalse(h.held)
        // Giving what was never taken resumes nothing.
        h.give()
        assertEquals(emptyList<String>(), said)
        h.take()
        assertTrue(h.held)
        // The camera's second and third tries take nothing again.
        h.take(); h.take()
        assertEquals(listOf("stand down"), said)
        h.give()
        assertFalse(h.held)
        // The call's end is heard twice (its socket, its directive): one resume.
        h.give()
        assertEquals(listOf("stand down", "resume"), said)
        // The next call takes it again.
        h.take(); h.give()
        assertEquals(listOf("stand down", "resume", "stand down", "resume"), said)
    }

    @Test fun one_owner_of_the_camera_at_a_time() {
        // A call first, then the stream, then the app's own small camera.
        assertTrue(CameraOwners.stream(wanted = true, callHolds = false))
        assertFalse(CameraOwners.stream(wanted = true, callHolds = true))
        assertFalse(CameraOwners.stream(wanted = false, callHolds = false))
        assertTrue(CameraOwners.own(wanted = true, streamerHolds = false, callHolds = false))
        assertFalse(CameraOwners.own(wanted = true, streamerHolds = true, callHolds = false))
        assertFalse(CameraOwners.own(wanted = true, streamerHolds = false, callHolds = true))
        assertFalse(CameraOwners.own(wanted = false, streamerHolds = false, callHolds = false))
    }

    @Test fun pictures_go_about_eight_a_second_whatever_the_camera_gives() {
        assertTrue(CallFrame.due(nowMs = 5, lastSentMs = 0))
        assertFalse(CallFrame.due(nowMs = 1_100, lastSentMs = 1_000))
        assertTrue(CallFrame.due(nowMs = 1_125, lastSentMs = 1_000))
    }

    @Test fun a_picture_is_no_wider_than_640_whichever_way_the_tablet_is_held() {
        assertEquals(1, CallFrame.step(640, 480, 0))
        assertEquals(2, CallFrame.step(1280, 720, 0))
        assertEquals(2, CallFrame.step(1280, 720, 180))
        // Portrait: the frame's height is the picture's width.
        assertEquals(1, CallFrame.step(640, 480, 90))
        assertEquals(2, CallFrame.step(1280, 720, 270))
        assertEquals(1, CallFrame.step(320, 240, 0))
    }

    /** An 8x4 frame, row stride 10, chroma interleaved: white top-left quarter, black elsewhere. */
    private class Frame {
        val w = 8; val h = 4; val ys = 10; val uvs = 10
        val y = ByteArray(ys * h) { 16 }
        val u = ByteArray(uvs * 2) { 128.toByte() }
        val v = ByteArray(uvs * 2) { 128.toByte() }
        init { for (row in 0 until 2) for (col in 0 until 4) y[row * ys + col] = 235.toByte() }
        fun picture(rotation: Int, maxWidth: Int = 640, into: IntArray? = null) =
            CallFrame.picture(y, ys, u, v, uvs, 2, w, h, rotation, maxWidth, into)
    }
    private val white = 0xffffffff.toInt()
    private val black = 0xff000000.toInt()

    @Test fun a_frame_is_turned_upright_for_landscape_and_portrait_and_never_mirrored() {
        val f = Frame()
        // Landscape, as the sensor gives it: the white corner stays top-left.
        val flat = f.picture(0)!!
        assertEquals(8 to 4, flat.width to flat.height)
        assertEquals(white, flat.pixels[0])
        assertEquals(black, flat.pixels[7])
        assertEquals(black, flat.pixels[3 * 8])
        // A quarter turn clockwise (portrait): top-left goes to top-right.
        val portrait = f.picture(90)!!
        assertEquals(4 to 8, portrait.width to portrait.height)
        assertEquals(white, portrait.pixels[3])
        assertEquals(black, portrait.pixels[0])
        assertEquals(black, portrait.pixels[7 * 4 + 3])
        // Upside down (landscape the other way): top-left goes to bottom-right.
        val flipped = f.picture(180)!!
        assertEquals(8 to 4, flipped.width to flipped.height)
        assertEquals(white, flipped.pixels[3 * 8 + 7])
        assertEquals(black, flipped.pixels[0])
        // Three quarters (portrait the other way): top-left goes to bottom-left.
        val other = f.picture(270)!!
        assertEquals(4 to 8, other.width to other.height)
        assertEquals(white, other.pixels[7 * 4])
        assertEquals(black, other.pixels[3])
        // A mirror image would have put the white corner top-right at 0 and top-left at 90.
        assertEquals(black, flat.pixels[7])
        assertEquals(black, portrait.pixels[0])
    }

    @Test fun a_frame_is_thinned_reuses_its_buffer_and_a_short_one_is_no_picture() {
        val f = Frame()
        val small = f.picture(0, maxWidth = 4)!!
        assertEquals(4 to 2, small.width to small.height)
        assertEquals(white, small.pixels[0])
        assertEquals(black, small.pixels[3])
        val again = f.picture(0, maxWidth = 4, into = small.pixels)!!
        assertSame(small.pixels, again.pixels)
        // Held the other way: a new size, a new buffer.
        val turned = f.picture(90, maxWidth = 4, into = small.pixels)!!
        assertEquals(4 to 8, turned.width to turned.height)
        assertTrue(turned.pixels !== small.pixels)
        assertNull(CallFrame.picture(ByteArray(5), f.ys, f.u, f.v, f.uvs, 2, f.w, f.h, 0))
        assertNull(CallFrame.picture(f.y, f.ys, ByteArray(1), f.v, f.uvs, 2, f.w, f.h, 0))
        assertNull(CallFrame.picture(f.y, f.ys, f.u, f.v, f.uvs, 2, 1, 1, 0))
    }

    @Test fun the_page_is_told_with_a_script_that_carries_nothing_unchecked() {
        val on = CallCameraPage.script("0123456789abcdef", CallCameraPage.ON, byteArrayOf(-1, -40, -1))!!
        assertTrue(on.contains("call:'0123456789abcdef',state:'on',picture:'data:image/jpeg;base64,/9j/'"))
        assertTrue(on.contains("new CustomEvent('homeframe-call-camera',{detail:d})"))
        // The last state is kept for a page that was not listening yet, without the picture.
        assertTrue(on.contains("window.__hfCallCamera={call:d.call,state:d.state}"))
        val off = CallCameraPage.script("c1", CallCameraPage.OFF, byteArrayOf(1))!!
        assertTrue(off.contains("state:'off'}"))
        assertFalse(off.contains("picture"))
        assertTrue(CallCameraPage.script("c1", CallCameraPage.DENIED)!!.contains("state:'denied'"))
        // An id that is not one, or a state that is not one: no script.
        assertNull(CallCameraPage.script("c1');alert(1);//", CallCameraPage.ON))
        assertNull(CallCameraPage.script("", CallCameraPage.ON))
        assertNull(CallCameraPage.script("c1", "on'}"))
    }

    @Test fun the_picture_socket_is_the_servers_and_only_sends() {
        assertEquals(
            "ws://192.0.2.1:8080/api/intercom/video?call=c1&send=1",
            Urls.intercomVideo("http://192.0.2.1:8080/", "c1"),
        )
        assertEquals(
            "wss://home.example/api/intercom/video?call=c1&send=1",
            Urls.intercomVideo("https://home.example", "c1"),
        )
    }
}
