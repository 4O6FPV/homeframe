package app.homeframe.tablet

import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Assert.fail
import org.junit.Test
import java.io.BufferedInputStream
import java.io.DataInputStream
import java.io.InputStream
import java.net.ServerSocket
import java.util.Base64
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit
import kotlin.concurrent.thread

class RtspTest {
    @Test fun publish_urls_and_their_masks() {
        val u = RtspUrl.parse("rtsp://hall:s3cret%40x@192.0.2.10:8554/hall_tablet")!!
        assertEquals(RtspUrl("192.0.2.10", 8554, "/hall_tablet", "hall", "s3cret@x"), u)
        assertEquals("rtsp://192.0.2.10:8554/hall_tablet", u.requestUri)
        assertFalse(u.toString(), "s3cret" in u.toString())
        assertEquals(554, RtspUrl.parse("rtsp://192.0.2.10/hall")!!.port)
        assertEquals("rtsp://[2001:db8::10]:8554/hall", RtspUrl.parse("rtsp://[2001:db8::10]:8554/hall")!!.requestUri)
        for (bad in listOf("http://192.0.2.10/x", "rtsp://192.0.2.10:8554", "rtsp://192.0.2.10:8554/", "rtsp:///x",
            "rtsp://192.0.2.10/x?video", "", null)) {
            assertNull(bad, RtspUrl.parse(bad))
        }
        assertEquals("rtsp://***@192.0.2.10:8554/hall_tablet", RtspUrl.mask("rtsp://hall:pw@192.0.2.10:8554/hall_tablet"))
        assertEquals("rtsp://192.0.2.10:8554/hall_tablet", RtspUrl.mask("rtsp://192.0.2.10:8554/hall_tablet"))
        assertNull(RtspUrl.mask(null))
    }

    @Test fun digest_matches_rfc_2617() {
        // RFC 2617 §3.5's worked example.
        val c = RtspAuth.parse(
            """Digest realm="testrealm@host.com", qop="auth,auth-int", nonce="dcd98b7102dd2f0e8b11d0f600bfb0c093", opaque="5ccc069c403ebaf9f0171e9517f40e41"""",
        )!!
        val header = RtspAuth.authorization(c, "Mufasa", "Circle Of Life", "GET", "/dir/index.html", cnonce = { "0a4f113b" })!!
        assertTrue(header, "response=\"6629fae49393a05397450978507c4ef1\"" in header)
        assertTrue(header, "nc=00000001" in header && "qop=auth" in header && "opaque=\"5ccc069c403ebaf9f0171e9517f40e41\"" in header)
    }

    @Test fun basic_and_the_choice_between_them() {
        val basic = RtspAuth.pick(listOf("Basic realm=\"go2rtc\""))!!
        assertEquals("Basic " + Base64.getEncoder().encodeToString("u:p".toByteArray()),
            RtspAuth.authorization(basic, "u", "p", "ANNOUNCE", "rtsp://h/x"))
        assertEquals("Digest", RtspAuth.pick(listOf("Basic realm=\"a\"", "Digest realm=\"a\", nonce=\"n\""))!!.scheme)
        assertNull(RtspAuth.pick(listOf("Bearer x")))
        // No qop: the RFC 2069 form RTSP servers mostly use.
        val d = RtspAuth.authorization(RtspAuth.parse("Digest realm=\"r\", nonce=\"n\"")!!, "u", "p", "SETUP", "rtsp://h/x")!!
        val want = RtspAuth.md5("${RtspAuth.md5("u:r:p")}:n:${RtspAuth.md5("SETUP:rtsp://h/x")}")
        assertTrue(d, "response=\"$want\"" in d && "qop" !in d)
    }

    @Test fun annex_b_is_split_into_nal_units() {
        val sps = byteArrayOf(0x67, 0x42, 0xC0.toByte(), 0x1F, 0x11)
        val pps = byteArrayOf(0x68, 0xCE.toByte(), 0x3C)
        val idr = byteArrayOf(0x65, 0x00, 0x00, 0x02, 0x01) // a 00 00 02 inside is not a start code
        val stream = byteArrayOf(0, 0, 0, 1) + sps + byteArrayOf(0, 0, 1) + pps + byteArrayOf(0, 0, 0, 1) + idr
        val nals = H264.split(stream)
        assertEquals(3, nals.size)
        assertArrayEquals(sps, nals[0]); assertArrayEquals(pps, nals[1]); assertArrayEquals(idr, nals[2])
        assertEquals(listOf(7, 8, 5), nals.map { H264.type(it) })
        assertEquals("42c01f", H264.profileLevelId(sps))
    }

    @Test fun the_sdp_carries_the_parameter_sets() {
        val sdp = Sdp.h264(byteArrayOf(0x67, 0x42, 0xC0.toByte(), 0x1F), byteArrayOf(0x68, 0xCE.toByte()))
        assertTrue(sdp.startsWith("v=0\r\n"))
        assertTrue(sdp, "m=video 0 RTP/AVP 96\r\n" in sdp)
        assertTrue(sdp, "a=rtpmap:96 H264/90000\r\n" in sdp)
        assertTrue(sdp, "packetization-mode=1;profile-level-id=42c01f;sprop-parameter-sets=Z0LAHw==,aM4=" in sdp)
        assertTrue(sdp, "a=control:trackID=0\r\n" in sdp)
    }

    @Test fun small_nals_are_single_packets_and_big_ones_fu_a() {
        val rtp = RtpH264(ssrc = 0x01020304, maxPayload = 100, firstSeq = 0xFFFF)
        val small = byteArrayOf(0x67, 1, 2, 3)
        val big = ByteArray(250) { (it % 251).toByte() }.also { it[0] = 0x65 }
        val packets = rtp.packets(listOf(small, big), RtpH264.clock90k(1_000_000))
        // 1 + ceil(249 / 98) = 1 + 3
        assertEquals(4, packets.size)
        packets.forEach { p ->
            assertEquals(0x80, p[0].toInt() and 0xFF)
            assertEquals(96, p[1].toInt() and 0x7F)
            assertEquals(90_000L, ((p[4].toLong() and 0xFF) shl 24) or ((p[5].toLong() and 0xFF) shl 16) or ((p[6].toLong() and 0xFF) shl 8) or (p[7].toLong() and 0xFF))
            assertArrayEquals(byteArrayOf(1, 2, 3, 4), p.copyOfRange(8, 12))
        }
        // Sequence numbers wrap.
        assertEquals(listOf(0xFFFF, 0, 1, 2), packets.map { ((it[2].toInt() and 0xFF) shl 8) or (it[3].toInt() and 0xFF) })
        // The marker is on the last packet of the access unit only.
        assertEquals(listOf(false, false, false, true), packets.map { it[1].toInt() and 0x80 != 0 })
        assertArrayEquals(small, packets[0].copyOfRange(12, packets[0].size))
        // FU-A: indicator keeps NRI, type 28; header has start/end and the NAL type; reassembles.
        val fus = packets.drop(1)
        fus.forEach { assertEquals((0x65 and 0xE0) or 28, it[12].toInt() and 0xFF) }
        assertEquals(listOf(0x80 or 5, 5, 0x40 or 5), fus.map { it[13].toInt() and 0xFF })
        val rebuilt = byteArrayOf(0x65) + fus.map { it.copyOfRange(14, it.size) }.reduce { a, b -> a + b }
        assertArrayEquals(big, rebuilt)
        assertTrue(fus.all { it.size <= 12 + 100 })
    }

    @Test fun interleaved_frames() {
        val f = RtpH264.interleaved(0, ByteArray(300))
        assertEquals('$'.code, f[0].toInt()); assertEquals(0, f[1].toInt())
        assertEquals(300, ((f[2].toInt() and 0xFF) shl 8) or (f[3].toInt() and 0xFF))
        assertEquals(304, f.size)
    }

    /** A go2rtc-shaped server: Digest on ANNOUNCE, then interleaved RTP after RECORD. */
    private class FakeServer(val user: String = "hall", val password: String = "s3cret", val refuseAll: Boolean = false) {
        val socket = ServerSocket(0)
        val port get() = socket.localPort
        val requests = mutableListOf<Pair<String, Map<String, String>>>()
        var sdp = ""
        val frames = mutableListOf<ByteArray>()
        val gotFrames = CountDownLatch(4)
        private val nonce = "abc123"

        fun run() = thread(isDaemon = true) {
            socket.accept().use { s ->
                val input = DataInputStream(BufferedInputStream(s.getInputStream()))
                val out = s.getOutputStream()
                while (true) {
                    val first = input.read()
                    if (first < 0) return@thread
                    if (first == '$'.code) {
                        input.read()
                        val len = input.readUnsignedShort()
                        frames += ByteArray(len).also { input.readFully(it) }
                        gotFrames.countDown()
                        continue
                    }
                    val line = first.toChar() + readLine(input)
                    val headers = HashMap<String, String>()
                    while (true) {
                        val h = readLine(input)
                        if (h.isEmpty()) break
                        headers[h.substringBefore(':').lowercase()] = h.substringAfter(':').trim()
                    }
                    val body = headers["content-length"]?.toInt()?.let { String(ByteArray(it).also { b -> input.readFully(b) }) }
                    val method = line.substringBefore(' ')
                    val uri = line.split(' ')[1]
                    requests += line to headers
                    val cseq = headers["cseq"]
                    val auth = headers["authorization"]
                    val expected = RtspAuth.md5("${RtspAuth.md5("$user:go2rtc:$password")}:$nonce:${RtspAuth.md5("$method:$uri")}")
                    val authorised = auth != null && "response=\"$expected\"" in auth
                    val reply = when {
                        method == "OPTIONS" -> "RTSP/1.0 200 OK\r\nCSeq: $cseq\r\nPublic: OPTIONS, ANNOUNCE, SETUP, RECORD\r\n\r\n"
                        refuseAll || !authorised ->
                            "RTSP/1.0 401 Unauthorized\r\nCSeq: $cseq\r\nWWW-Authenticate: Digest realm=\"go2rtc\", nonce=\"$nonce\"\r\n\r\n"
                        method == "ANNOUNCE" -> { sdp = body ?: ""; "RTSP/1.0 200 OK\r\nCSeq: $cseq\r\n\r\n" }
                        method == "SETUP" -> "RTSP/1.0 200 OK\r\nCSeq: $cseq\r\nTransport: RTP/AVP/TCP;unicast;interleaved=0-1\r\nSession: 7f3a;timeout=60\r\n\r\n"
                        method == "RECORD" -> "RTSP/1.0 200 OK\r\nCSeq: $cseq\r\nSession: 7f3a\r\n\r\n"
                        else -> "RTSP/1.0 405 Method Not Allowed\r\nCSeq: $cseq\r\n\r\n"
                    }
                    out.write(reply.toByteArray()); out.flush()
                }
            }
        }

        private fun readLine(input: InputStream): String {
            val sb = StringBuilder()
            while (true) {
                val b = input.read()
                if (b < 0 || b == '\n'.code) return sb.toString()
                if (b != '\r'.code) sb.append(b.toChar())
            }
        }
    }

    private val sps = byteArrayOf(0x67, 0x42, 0xC0.toByte(), 0x1F)
    private val pps = byteArrayOf(0x68, 0xCE.toByte())

    @Test fun publishes_to_a_server_that_wants_digest() {
        val server = FakeServer().also { it.run() }
        val url = RtspUrl.parse("rtsp://hall:s3cret@127.0.0.1:${server.port}/hall_tablet")!!
        val pub = RtspPublisher(url)
        pub.start(sps, pps)
        pub.send(listOf(sps, pps, byteArrayOf(0x65, 1, 2, 3)), 0)
        pub.send(listOf(byteArrayOf(0x41, 9, 9)), 200_000)
        assertTrue(server.gotFrames.await(5, TimeUnit.SECONDS))
        pub.close()

        val lines = server.requests.map { it.first }
        val base = "rtsp://127.0.0.1:${server.port}/hall_tablet"
        assertEquals(
            listOf("OPTIONS $base RTSP/1.0", "ANNOUNCE $base RTSP/1.0", "ANNOUNCE $base RTSP/1.0",
                "SETUP $base/trackID=0 RTSP/1.0", "RECORD $base RTSP/1.0"),
            lines,
        )
        // Never the password on the wire in the clear, nor the user:pass in a request URI.
        assertFalse(server.requests.toString(), "s3cret" in server.requests.toString())
        val setup = server.requests[3].second
        assertEquals("RTP/AVP/TCP;unicast;interleaved=0-1;mode=record", setup["transport"])
        assertEquals("7f3a", server.requests[4].second["session"])
        assertNotNull(server.requests[4].second["authorization"])
        assertTrue(server.sdp, "sprop-parameter-sets=Z0LAHw==,aM4=" in server.sdp)
        // RTP for the two access units: three single-NAL packets, then one; markers on the last of each.
        assertEquals(4, server.frames.size)
        assertTrue(server.frames.all { it[1].toInt() and 0x7F == 96 })
        assertEquals(listOf(false, false, true, true), server.frames.map { it[1].toInt() and 0x80 != 0 })
        assertArrayEquals(byteArrayOf(0x65, 1, 2, 3), server.frames[2].copyOfRange(12, server.frames[2].size))
    }

    @Test fun a_refusal_is_a_short_reason_without_the_url() {
        val server = FakeServer(refuseAll = true).also { it.run() }
        val url = RtspUrl.parse("rtsp://hall:wrongPass@127.0.0.1:${server.port}/hall_tablet")!!
        try {
            RtspPublisher(url).start(sps, pps)
            fail("refused")
        } catch (e: RtspException) {
            assertEquals("server refused the user and password", e.reason)
            assertFalse("wrongPass" in (e.message ?: ""))
        }
    }

    @Test fun nobody_listening_is_unreachable() {
        val port = ServerSocket(0).use { it.localPort }
        try {
            RtspPublisher(RtspUrl("127.0.0.1", port, "/x", null, null), connectTimeoutMs = 2_000).start(sps, pps)
            fail("unreachable")
        } catch (e: RtspException) {
            assertEquals("server unreachable", e.reason)
        }
    }
}
