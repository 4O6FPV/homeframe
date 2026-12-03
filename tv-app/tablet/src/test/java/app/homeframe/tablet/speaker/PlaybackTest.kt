package app.homeframe.tablet.speaker

import app.homeframe.tablet.AgentConfig
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

/** The player's timeline, the clock filter, the focus rules and the config, without Android. */
class PlaybackTest {
    private val f = PcmFormat()
    private val rate = f.sampleRate

    /** [frames] stereo frames whose left sample counts up from [first] (right is its negative). */
    private fun pcm(first: Int, frames: Int): ByteArray {
        val b = java.nio.ByteBuffer.allocate(frames * 4).order(java.nio.ByteOrder.LITTLE_ENDIAN)
        for (i in 0 until frames) { b.putShort((first + i).toShort()); b.putShort((-(first + i)).toShort()) }
        return b.array()
    }

    private fun us(frames: Long) = frames * 1_000_000L / rate

    @Test fun `audio starts exactly where the server's clock says, silence before it`() {
        val t = PcmTimeline(f)
        val start = 10_000_000L
        t.add(start, pcm(1, 960), 0, 960 * 4)
        val out = ShortArray(480 * 2)
        // Ten milliseconds before the chunk: all silence, nothing consumed.
        assertFalse(t.render(out, 480, t.position(start - us(480))))
        // A block starting 100 frames before it: 100 frames of silence, then 1, 2, 3...
        assertTrue(t.render(out, 480, t.position(start - us(100))))
        assertEquals(0, out[99 * 2].toInt())
        assertEquals(1, out[100 * 2].toInt())
        assertEquals(-1, out[100 * 2 + 1].toInt())
        assertEquals(380, out[479 * 2].toInt())
        // The next block carries straight on.
        t.render(out, 480, t.position(start + us(380)))
        assertEquals(381, out[0].toInt())
        assertEquals(0L, t.corrections)
    }

    @Test fun `late audio is dropped to join in sync`() {
        val t = PcmTimeline(f)
        t.add(5_000_000L, pcm(1, 960), 0, 960 * 4)
        val out = ShortArray(480 * 2)
        t.render(out, 480, t.position(5_000_000L + us(200)))
        assertEquals(201, out[0].toInt())
    }

    @Test fun `contiguous chunks join even when their microseconds round`() {
        val t = PcmTimeline(f)
        val start = 1_000_000L
        t.add(start, pcm(1, 441), 0, 441 * 4) // 441 frames = 9187.5 us
        t.add(start + 9_188, pcm(442, 441), 0, 441 * 4)
        val out = ShortArray(882 * 2)
        t.render(out, 882, t.position(start))
        for (i in 0 until 882) assertEquals(i + 1, out[i * 2].toInt())
    }

    @Test fun `a small error is corrected one frame at a time, a large one at once`() {
        val t = PcmTimeline(f)
        t.add(0L, pcm(1, 20_000), 0, 20_000 * 4)
        t.add(0L + us(20_000), pcm(20_001, 10_000), 0, 10_000 * 4)
        val out = ShortArray(480 * 2)
        t.render(out, 480, 0.0) // starts at frame 0: 1..480
        // The output is 2 ms behind the server's clock now (want is 96 frames further): one frame dropped.
        t.render(out, 480, 480.0 + 96)
        assertEquals(482, out[0].toInt())
        assertEquals(1L, t.corrections)
        // Ahead by 2 ms: the cursor's frame plays twice.
        t.render(out, 480, 961.0 - 96)
        assertEquals(out[0].toInt(), out[2].toInt())
        assertEquals(2L, t.corrections)
        // 100 ms off: a jump straight to where the clock is.
        t.render(out, 480, 10_000.0)
        assertEquals(10_001, out[0].toInt())
        assertEquals(1L, t.snaps)
    }

    @Test fun `within the dead band nothing is corrected`() {
        val t = PcmTimeline(f)
        t.add(0L, pcm(1, 4_800), 0, 4_800 * 4)
        val out = ShortArray(480 * 2)
        t.render(out, 480, 0.0)
        t.render(out, 480, 480.0 + 10) // 0.2 ms
        assertEquals(481, out[0].toInt())
        assertEquals(0L, t.corrections)
    }

    @Test fun `a clear from a timestamp keeps what plays before it`() {
        val t = PcmTimeline(f)
        t.add(0L, pcm(1, 4_800), 0, 4_800 * 4)
        t.clear(us(1_000))
        assertEquals(1_000L, t.bufferedFrames())
        t.add(us(1_000), pcm(-500, 480), 0, 480 * 4)
        val out = ShortArray(1_200 * 2)
        t.render(out, 1_200, 0.0)
        assertEquals(1_000, out[999 * 2].toInt())
        assertEquals(-500, out[1_000 * 2].toInt())
        t.clear(null)
        assertEquals(0L, t.bufferedFrames())
        assertNull(t.position(0))
    }

    @Test fun `an underrun is silence, and playback picks up in sync`() {
        val t = PcmTimeline(f)
        t.add(0L, pcm(1, 480), 0, 480 * 4)
        val out = ShortArray(960 * 2)
        assertTrue(t.render(out, 960, 0.0))
        assertEquals(0, out[500 * 2].toInt())
        assertEquals(1L, t.underruns)
        t.add(us(2_000), pcm(7, 480), 0, 480 * 4)
        t.render(out, 480, 2_000.0 + 100)
        assertEquals(107, out[0].toInt())
    }

    @Test fun `the clock filter finds the offset and follows drift`() {
        val filter = TimeFilter()
        var local = 1_000_000L
        val offset = 3_000_000L
        repeat(200) {
            val drift = it * 20L // the server's clock gains 20 us per second here
            filter.add(local, local + offset + drift + 500, local + offset + drift + 600, local + 1_100)
            local += 1_000_000L
        }
        val map = ClockMap.of(filter)
        assertEquals((offset + 200 * 20 + 50).toDouble(), (map.serverTime(local) - local).toDouble(), 100.0)
        assertEquals(local.toDouble(), map.clientTime(map.serverTime(local)).toDouble(), 2.0)
    }

    @Test fun `a measurement with no error bound, or out of order, is ignored`() {
        val filter = TimeFilter()
        filter.update(100, 0, 10)
        assertEquals(0, filter.count)
        filter.update(100, 5, 10)
        filter.update(200, 5, 9)
        assertEquals(1, filter.count)
        assertEquals(100.0, filter.offset, 0.0)
    }

    @Test fun `the music gives way to the tablet's other sounds`() {
        assertEquals(1f, SpeakerFocus.level(emptySet()))
        assertEquals(SpeakerFocus.DUCKED, SpeakerFocus.level(setOf(SpeakerFocus.Hold.VOICE)))
        assertEquals(0f, SpeakerFocus.level(setOf(SpeakerFocus.Hold.MEDIA, SpeakerFocus.Hold.INTERCOM)))
        assertEquals(0f, SpeakerFocus.level(setOf(SpeakerFocus.Hold.ALARM)))
        SpeakerFocus.duckFor(60_000)
        assertEquals(SpeakerFocus.DUCKED, SpeakerFocus.level())
        SpeakerFocus.duckFor(0)
        assertEquals(1f, SpeakerFocus.level())
    }

    @Test fun `the server's speaker_duck is read, within bounds`() {
        assertEquals(app.homeframe.tablet.Directive.SpeakerDuck(3), app.homeframe.tablet.Directive.parse("""{"type":"speaker_duck","seconds":3}"""))
        assertEquals(app.homeframe.tablet.Directive.SpeakerDuck(30), app.homeframe.tablet.Directive.parse("""{"type":"speaker_duck","seconds":600}"""))
    }

    @Test fun `the served speaker is read, an older server says nothing`() {
        val cfg = AgentConfig().merge(Json.parseToJsonElement(
            """{"speaker":{"enabled":true,"server_url":"ws://192.0.2.7:8927/sendspin","player_name":"Living room"}}""",
        ).jsonObject)
        assertEquals(SpeakerConfig(true, "ws://192.0.2.7:8927/sendspin", "Living room"), cfg.speaker)
        assertNull(AgentConfig().merge(Json.parseToJsonElement("{}").jsonObject).speaker)
        val bad = SpeakerConfig.from(Json.parseToJsonElement("""{"enabled":true,"server_url":"http://x","player_name":" "}""").jsonObject)
        assertEquals(SpeakerConfig(true, null, null), bad)
    }

    @Test fun `the trial switch speaks only while the server says nothing`() {
        assertNull(SpeakerConfig.effective(null, ""))
        assertEquals(SpeakerConfig(enabled = true), SpeakerConfig.effective(null, "on"))
        assertEquals(SpeakerConfig(true, "ws://192.0.2.7:8927/sendspin"), SpeakerConfig.effective(null, "ws://192.0.2.7:8927/sendspin"))
        assertNull(SpeakerConfig.effective(null, "http://nope"))
        assertEquals(SpeakerConfig(enabled = false), SpeakerConfig.effective(SpeakerConfig(enabled = false), "on"))
    }

    @Test fun `pairing records keep five, newest last`() {
        var text = ""
        for (i in 1..6) text = PairingRecords.put(text, "server$i", ByteArray(32) { i.toByte() }, 5)
        val kept = PairingRecords.parse(text)
        assertEquals(listOf("server2", "server3", "server4", "server5", "server6"), kept.keys.toList())
        text = PairingRecords.put(text, "server3", ByteArray(32) { 9 }, 5)
        assertEquals("server3", PairingRecords.parse(text).keys.last())
        assertArrayEquals(ByteArray(32) { 9 }, PairingRecords.parse(text)["server3"])
        assertFalse("server4" in PairingRecords.parse(PairingRecords.remove(text, "server4")))
    }
}
