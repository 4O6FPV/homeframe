package app.homeframe.tablet

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class IntercomTest {
    private fun call(state: String, role: String = "callee", mode: String = "live", id: String = "c1"): JsonObject =
        json.parseToJsonElement("""{"id":"$id","state":"$state","role":"$role","mode":"$mode"}""").jsonObject

    @Test fun the_directive_parses() {
        val d = Directive.parse("""{"type":"intercom","call":{"id":"c1","state":"ringing"}}""")
        assertTrue(d is Directive.IntercomCall)
        assertEquals("c1", (d as Directive.IntercomCall).call.str("id"))
        assertEquals(Directive.Ignored("intercom"), Directive.parse("""{"type":"intercom"}"""))
    }

    @Test fun a_live_call_starts_audio_once_and_an_end_stops_it() {
        assertEquals(IntercomPlan.Step.START_LIVE, IntercomPlan.step(call("live"), null, null))
        assertNull(IntercomPlan.step(call("live"), "c1", null))
        assertEquals(IntercomPlan.Step.START_LIVE, IntercomPlan.step(call("live", id = "c2"), "c1", null))
        assertNull(IntercomPlan.step(call("ringing"), null, null))
        assertEquals(IntercomPlan.Step.STOP, IntercomPlan.step(call("ended"), "c1", null))
    }

    @Test fun a_message_records_then_sends_only_from_the_caller() {
        assertEquals(IntercomPlan.Step.START_RECORDING,
            IntercomPlan.step(call("recording", role = "caller", mode = "walkie"), null, null))
        assertNull(IntercomPlan.step(call("recording", role = "caller", mode = "walkie"), null, "c1"))
        assertEquals(IntercomPlan.Step.SEND_RECORDING,
            IntercomPlan.step(call("sending", role = "caller", mode = "walkie"), null, "c1"))
        // Not recording it: nothing to send.
        assertNull(IntercomPlan.step(call("sending", role = "caller", mode = "walkie"), null, null))
        assertNull(IntercomPlan.step(call("waiting", role = "caller", mode = "walkie"), null, null))
    }

    @Test fun a_wav_wraps_the_samples() {
        val wav = Wav.of(byteArrayOf(1, 2, 3, 4), 16_000)
        assertEquals(48, wav.size)
        assertArrayEquals("RIFF".toByteArray(), wav.copyOfRange(0, 4))
        assertArrayEquals("WAVE".toByteArray(), wav.copyOfRange(8, 12))
        assertArrayEquals(byteArrayOf(1, 2, 3, 4), wav.copyOfRange(44, 48))
        // 16 kHz, little-endian, at byte 24.
        assertEquals(0x80, wav[24].toInt() and 0xff)
        assertEquals(0x3e, wav[25].toInt() and 0xff)
    }

    @Test fun the_urls_are_the_servers() {
        assertEquals("ws://192.0.2.1:8080/api/intercom/ws?call=c1", Urls.intercom("http://192.0.2.1:8080/", "c1"))
        assertEquals("http://192.0.2.1:8080/api/intercom/calls/c1/clip", Urls.intercomClip("http://192.0.2.1:8080", "c1"))
    }
}
