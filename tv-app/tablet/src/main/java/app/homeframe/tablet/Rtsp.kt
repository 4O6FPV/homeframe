package app.homeframe.tablet

import java.io.BufferedOutputStream
import java.io.ByteArrayOutputStream
import java.io.IOException
import java.io.BufferedInputStream
import java.io.InputStream
import java.io.OutputStream
import java.net.InetSocketAddress
import java.net.Socket
import java.net.SocketTimeoutException
import java.net.URI
import java.net.URLDecoder
import java.security.MessageDigest
import java.security.SecureRandom
import java.util.Base64

/*
 * A minimal RTSP publisher: one H.264 track pushed with ANNOUNCE / SETUP / RECORD, RTP
 * interleaved on the RTSP connection (RFC 2326 §10.12), H.264 in RTP per RFC 6184
 * (single NAL units and FU-A). Enough for go2rtc, which then serves the stream to
 * Frigate. Pure JVM: no Android here, so all of it runs in unit tests.
 *
 * The URL is a secret (it may carry a user and password): nothing in this file puts it,
 * or anything the server says back, into an exception message.
 */

/** A failure with a short reason fit for the report's `camera_error`. Never carries the URL. */
class RtspException(val reason: String) : IOException(reason)

/** `rtsp://[user[:pass]@]host[:port]/path`, with the credentials kept apart from the request URI. */
data class RtspUrl(val host: String, val port: Int, val path: String, val user: String?, val password: String?) {
    /** The URI on the request line: no credentials. */
    val requestUri: String get() = "rtsp://${hostForUri()}:$port$path"

    private fun hostForUri() = if (host.contains(':')) "[$host]" else host

    override fun toString(): String = "RtspUrl(${mask(requestUri)})"

    companion object {
        fun parse(url: String?): RtspUrl? {
            if (url.isNullOrBlank()) return null
            val u = runCatching { URI(url.trim()) }.getOrNull() ?: return null
            if (!u.scheme.equals("rtsp", ignoreCase = true)) return null
            val host = u.host?.trim('[', ']')?.takeIf { it.isNotEmpty() } ?: return null
            val port = if (u.port == -1) 554 else u.port
            if (port !in 1..65535) return null
            val path = u.rawPath?.takeIf { it.length > 1 && it.startsWith("/") } ?: return null
            if (u.rawQuery != null || u.rawFragment != null) return null
            val info = u.rawUserInfo
            val user = info?.substringBefore(':')?.let { URLDecoder.decode(it, "UTF-8") }
            val pass = info?.takeIf { ':' in it }?.substringAfter(':')?.let { URLDecoder.decode(it, "UTF-8") }
            return RtspUrl(host, port, path, user?.takeIf { it.isNotEmpty() }, pass)
        }

        /** Host, port and path; any credentials as `***`. The only form of the URL a log may hold. */
        fun mask(url: String?): String? {
            if (url == null) return null
            val u = runCatching { URI(url.trim()) }.getOrNull() ?: return "rtsp://***"
            val host = u.rawAuthority?.substringAfterLast('@') ?: return "rtsp://***"
            val creds = if (u.rawUserInfo != null) "***@" else ""
            return "rtsp://$creds$host${u.rawPath ?: ""}"
        }
    }
}

/** Basic and Digest (RFC 2617, as RTSP servers use it), from a `WWW-Authenticate` challenge. */
object RtspAuth {
    data class Challenge(val scheme: String, val params: Map<String, String>)

    fun parse(header: String): Challenge? {
        val scheme = header.trim().substringBefore(' ').takeIf { it.isNotEmpty() } ?: return null
        val rest = header.trim().substringAfter(' ', "")
        val params = Regex("""(\w+)\s*=\s*(?:"([^"]*)"|([^,\s]*))""").findAll(rest)
            .associate { m -> m.groupValues[1].lowercase() to (m.groups[2]?.value ?: m.groupValues[3]) }
        return Challenge(scheme, params)
    }

    /** Digest when the server offers it, else Basic; null for anything else. */
    fun pick(headers: List<String>): Challenge? {
        val parsed = headers.mapNotNull { parse(it) }
        return parsed.firstOrNull { it.scheme.equals("Digest", true) } ?: parsed.firstOrNull { it.scheme.equals("Basic", true) }
    }

    fun authorization(
        c: Challenge, user: String, password: String, method: String, uri: String,
        cnonce: () -> String = { hex(ByteArray(8).also { SecureRandom().nextBytes(it) }) }, nc: Int = 1,
    ): String? = when {
        c.scheme.equals("Basic", true) ->
            "Basic " + Base64.getEncoder().encodeToString("$user:$password".toByteArray(Charsets.UTF_8))
        c.scheme.equals("Digest", true) -> {
            val realm = c.params["realm"] ?: ""
            val nonce = c.params["nonce"] ?: ""
            val ha1 = md5("$user:$realm:$password")
            val ha2 = md5("$method:$uri")
            val qop = c.params["qop"]?.split(',')?.map { it.trim() }?.firstOrNull { it == "auth" }
            val sb = StringBuilder("Digest username=\"$user\", realm=\"$realm\", nonce=\"$nonce\", uri=\"$uri\"")
            if (qop != null) {
                val ncs = "%08x".format(nc)
                val cn = cnonce()
                sb.append(", response=\"${md5("$ha1:$nonce:$ncs:$cn:$qop:$ha2")}\", qop=$qop, nc=$ncs, cnonce=\"$cn\"")
            } else {
                sb.append(", response=\"${md5("$ha1:$nonce:$ha2")}\"")
            }
            c.params["opaque"]?.let { sb.append(", opaque=\"$it\"") }
            c.params["algorithm"]?.let { sb.append(", algorithm=$it") }
            sb.toString()
        }
        else -> null
    }

    fun md5(s: String): String = hex(MessageDigest.getInstance("MD5").digest(s.toByteArray(Charsets.UTF_8)))
    private fun hex(b: ByteArray) = b.joinToString("") { "%02x".format(it) }
}

/** H.264 byte streams as MediaCodec writes them (Annex B). */
object H264 {
    const val NAL_IDR = 5
    const val NAL_SPS = 7
    const val NAL_PPS = 8

    fun type(nal: ByteArray): Int = if (nal.isEmpty()) -1 else nal[0].toInt() and 0x1F

    /** The NAL units in an Annex B buffer, start codes stripped. */
    fun split(data: ByteArray, offset: Int = 0, length: Int = data.size - offset): List<ByteArray> {
        val end = offset + length
        val starts = ArrayList<Pair<Int, Int>>() // (start code position, payload position)
        var i = offset
        while (i + 2 < end) {
            if (data[i].toInt() == 0 && data[i + 1].toInt() == 0) {
                if (data[i + 2].toInt() == 1) { starts += i to i + 3; i += 3; continue }
                if (i + 3 < end && data[i + 2].toInt() == 0 && data[i + 3].toInt() == 1) { starts += i to i + 4; i += 4; continue }
            }
            i++
        }
        if (starts.isEmpty()) return if (length > 0) listOf(data.copyOfRange(offset, end)) else emptyList()
        return starts.mapIndexedNotNull { k, (_, from) ->
            val to = if (k + 1 < starts.size) starts[k + 1].first else end
            if (to > from) data.copyOfRange(from, to) else null
        }
    }

    /** profile-level-id for the SDP: the three bytes after the SPS's NAL header. */
    fun profileLevelId(sps: ByteArray): String =
        if (sps.size < 4) "42e01f" else "%02x%02x%02x".format(sps[1].toInt() and 0xFF, sps[2].toInt() and 0xFF, sps[3].toInt() and 0xFF)
}

object Sdp {
    fun h264(sps: ByteArray, pps: ByteArray): String {
        val b64 = Base64.getEncoder()
        return listOf(
            "v=0",
            "o=- 0 0 IN IP4 127.0.0.1",
            "s=Homeframe tablet",
            "c=IN IP4 0.0.0.0",
            "t=0 0",
            "m=video 0 RTP/AVP 96",
            "a=rtpmap:96 H264/90000",
            "a=fmtp:96 packetization-mode=1;profile-level-id=${H264.profileLevelId(sps)};" +
                "sprop-parameter-sets=${b64.encodeToString(sps)},${b64.encodeToString(pps)}",
            "a=control:trackID=0",
        ).joinToString("\r\n", postfix = "\r\n")
    }
}

/** H.264 into RTP packets (RFC 6184): a NAL that fits is one packet, a bigger one is FU-A fragments. */
class RtpH264(private val ssrc: Int = SecureRandom().nextInt(), private val maxPayload: Int = 1400, firstSeq: Int = SecureRandom().nextInt(0x10000)) {
    private var seq = firstSeq and 0xFFFF

    /** The RTP packets for one access unit; the marker bit is on the last. */
    fun packets(nals: List<ByteArray>, timestamp90k: Long): List<ByteArray> {
        val out = ArrayList<ByteArray>()
        val units = nals.filter { it.isNotEmpty() }
        units.forEachIndexed { n, nal ->
            val lastNal = n == units.size - 1
            if (nal.size <= maxPayload) {
                out += packet(nal, 0, nal.size, timestamp90k, lastNal)
            } else {
                val indicator = (nal[0].toInt() and 0xE0) or 28
                val type = nal[0].toInt() and 0x1F
                var pos = 1
                val chunk = maxPayload - 2
                while (pos < nal.size) {
                    val len = minOf(chunk, nal.size - pos)
                    val first = pos == 1
                    val last = pos + len == nal.size
                    val header = (if (first) 0x80 else 0) or (if (last) 0x40 else 0) or type
                    val payload = ByteArray(len + 2)
                    payload[0] = indicator.toByte(); payload[1] = header.toByte()
                    System.arraycopy(nal, pos, payload, 2, len)
                    out += packet(payload, 0, payload.size, timestamp90k, lastNal && last)
                    pos += len
                }
            }
        }
        return out
    }

    private fun packet(src: ByteArray, off: Int, len: Int, ts: Long, marker: Boolean): ByteArray {
        val p = ByteArray(12 + len)
        p[0] = 0x80.toByte()
        p[1] = ((if (marker) 0x80 else 0) or 96).toByte()
        p[2] = (seq shr 8).toByte(); p[3] = seq.toByte()
        seq = (seq + 1) and 0xFFFF
        val t = ts and 0xFFFFFFFFL
        p[4] = (t shr 24).toByte(); p[5] = (t shr 16).toByte(); p[6] = (t shr 8).toByte(); p[7] = t.toByte()
        p[8] = (ssrc shr 24).toByte(); p[9] = (ssrc shr 16).toByte(); p[10] = (ssrc shr 8).toByte(); p[11] = ssrc.toByte()
        System.arraycopy(src, off, p, 12, len)
        return p
    }

    companion object {
        /** Microseconds to the 90 kHz RTP clock. */
        fun clock90k(ptsUs: Long): Long = ptsUs * 9 / 100

        /** `$`, channel, length: RTP interleaved on the RTSP connection. */
        fun interleaved(channel: Int, packet: ByteArray): ByteArray {
            val f = ByteArray(4 + packet.size)
            f[0] = '$'.code.toByte(); f[1] = channel.toByte()
            f[2] = (packet.size shr 8).toByte(); f[3] = packet.size.toByte()
            System.arraycopy(packet, 0, f, 4, packet.size)
            return f
        }
    }
}

/**
 * One RTSP publishing session. [start] does the handshake and throws [RtspException]
 * with a short reason; [send] pushes one access unit and throws once the connection is
 * gone. A daemon thread drains what the server sends (RTCP reports) and closes a socket
 * whose write has been stuck for [writeStallMs].
 */
class RtspPublisher(
    private val url: RtspUrl,
    private val connectTimeoutMs: Int = 10_000,
    private val readTimeoutMs: Int = 10_000,
    private val writeStallMs: Long = 15_000,
    private val userAgent: String = "Homeframe-tablet",
) {
    private var socket: Socket? = null
    private lateinit var input: InputStream
    private lateinit var output: OutputStream
    private var cseq = 0
    private var session: String? = null
    private var challenge: RtspAuth.Challenge? = null
    private var nc = 0
    private val rtp = RtpH264()
    @Volatile var closed = false; private set
    @Volatile private var writeStartedAt = 0L

    fun start(sps: ByteArray, pps: ByteArray) {
        val s = Socket()
        socket = s
        try {
            s.connect(InetSocketAddress(url.host, url.port), connectTimeoutMs)
        } catch (e: IOException) {
            close()
            throw RtspException("server unreachable")
        }
        s.tcpNoDelay = true
        s.soTimeout = readTimeoutMs
        input = BufferedInputStream(s.getInputStream())
        output = BufferedOutputStream(s.getOutputStream(), 64 * 1024)
        try {
            request("OPTIONS", url.requestUri)
            request("ANNOUNCE", url.requestUri, mapOf("Content-Type" to "application/sdp"), Sdp.h264(sps, pps))
            val setup = request(
                "SETUP", url.requestUri.trimEnd('/') + "/trackID=0",
                mapOf("Transport" to "RTP/AVP/TCP;unicast;interleaved=0-1;mode=record"),
            )
            session = setup.headers["session"]?.substringBefore(';')?.trim()
            request("RECORD", url.requestUri, mapOf("Range" to "npt=0.000-"))
        } catch (e: RtspException) {
            close(); throw e
        } catch (e: SocketTimeoutException) {
            close(); throw RtspException("server did not answer")
        } catch (e: IOException) {
            close(); throw RtspException("connection lost")
        }
        s.soTimeout = 1_000
        Thread(::drain, "hf-rtsp-drain").apply { isDaemon = true }.start()
    }

    /** One access unit (its NAL units, start codes stripped) at [ptsUs]. */
    fun send(nals: List<ByteArray>, ptsUs: Long) {
        if (closed) throw RtspException("connection lost")
        try {
            writeStartedAt = System.currentTimeMillis()
            for (p in rtp.packets(nals, RtpH264.clock90k(ptsUs))) output.write(RtpH264.interleaved(0, p))
            output.flush()
        } catch (e: IOException) {
            close(); throw RtspException("connection lost")
        } finally {
            writeStartedAt = 0
        }
    }

    fun close() {
        closed = true
        runCatching { socket?.close() }
    }

    private fun drain() {
        val buf = ByteArray(4096)
        while (!closed) {
            try {
                if (input.read(buf) < 0) break
            } catch (e: SocketTimeoutException) {
                // fine: nothing from the server
            } catch (e: IOException) {
                break
            }
            val started = writeStartedAt
            if (started != 0L && System.currentTimeMillis() - started > writeStallMs) break
        }
        close()
    }

    class Response(val status: Int, val headers: Map<String, String>, val authenticate: List<String>)

    private fun request(method: String, uri: String, headers: Map<String, String> = emptyMap(), body: String? = null): Response {
        var r = send(method, uri, headers, body)
        if (r.status == 401 && url.user != null) {
            challenge = RtspAuth.pick(r.authenticate) ?: throw RtspException("server wants an unknown sign-in")
            r = send(method, uri, headers, body)
        }
        if (r.status == 401) throw RtspException(if (url.user == null) "server wants a user and password" else "server refused the user and password")
        if (r.status !in 200..299) throw RtspException("server refused $method (${r.status})")
        return r
    }

    private fun send(method: String, uri: String, headers: Map<String, String>, body: String?): Response {
        val bytes = body?.toByteArray(Charsets.UTF_8)
        val sb = StringBuilder("$method $uri RTSP/1.0\r\nCSeq: ${++cseq}\r\nUser-Agent: $userAgent\r\n")
        session?.let { sb.append("Session: $it\r\n") }
        val c = challenge
        if (c != null && url.user != null) {
            RtspAuth.authorization(c, url.user, url.password ?: "", method, uri, nc = ++nc)?.let { sb.append("Authorization: $it\r\n") }
        }
        headers.forEach { (k, v) -> sb.append("$k: $v\r\n") }
        if (bytes != null) sb.append("Content-Length: ${bytes.size}\r\n")
        sb.append("\r\n")
        output.write(sb.toString().toByteArray(Charsets.UTF_8))
        if (bytes != null) output.write(bytes)
        output.flush()
        return readResponse()
    }

    private fun readResponse(): Response {
        while (true) {
            val first = input.read()
            if (first < 0) throw IOException("closed")
            if (first == '$'.code) { // an interleaved frame before the answer: skip it
                val head = IntArray(3) { input.read() }
                if (head.any { it < 0 }) throw IOException("closed")
                repeat((head[1] shl 8) or head[2]) { if (input.read() < 0) throw IOException("closed") }
                continue
            }
            val status = (first.toChar() + readLine()).trim()
            val code = Regex("^RTSP/1\\.\\d (\\d{3})").find(status)?.groupValues?.get(1)?.toInt()
                ?: throw RtspException("not an RTSP server")
            val headers = HashMap<String, String>()
            val authenticate = ArrayList<String>()
            while (true) {
                val line = readLine()
                if (line.isEmpty()) break
                val name = line.substringBefore(':').trim().lowercase()
                val value = line.substringAfter(':', "").trim()
                if (name == "www-authenticate") authenticate += value else headers[name] = value
            }
            val length = headers["content-length"]?.toIntOrNull() ?: 0
            var left = length
            while (left > 0) { if (input.read() < 0) throw IOException("closed"); left-- }
            return Response(code, headers, authenticate)
        }
    }

    private fun readLine(): String {
        val out = ByteArrayOutputStream()
        while (true) {
            val b = input.read()
            if (b < 0) throw IOException("closed")
            if (b == '\n'.code) break
            if (b != '\r'.code) out.write(b)
            if (out.size() > 8192) throw RtspException("not an RTSP server")
        }
        return out.toString(Charsets.UTF_8.name())
    }
}
