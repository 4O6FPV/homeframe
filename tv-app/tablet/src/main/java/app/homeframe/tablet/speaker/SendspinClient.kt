package app.homeframe.tablet.speaker

import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.util.Log
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString
import java.util.concurrent.Executors
import java.util.concurrent.ScheduledFuture
import java.util.concurrent.TimeUnit

/**
 * The tablet's Sendspin connection: it dials Music Assistant's Sendspin server
 * (client-initiated, spec "Establishing a connection") and keeps dialing, with a
 * backoff from 2 s to 60 s, until [stop]. The address is the served one; without it,
 * the first `_sendspin-server._tcp` service found on the network.
 *
 * Everything the session does runs on one thread ([exec]); the socket's callbacks
 * only stamp the arrival time and hand over.
 */
class SendspinClient(
    private val ctx: Context,
    private val url: String?,
    private val newSession: (SendspinWire) -> SendspinSession,
) {
    private val tag = "HfSpeaker"
    private val exec = Executors.newSingleThreadScheduledExecutor { Thread(it, "sendspin").apply { isDaemon = true } }
    private val http = OkHttpClient.Builder()
        .connectTimeout(5, TimeUnit.SECONDS)
        .pingInterval(15, TimeUnit.SECONDS) // WebSocket pings: Sendspin's liveness
        .build()
    @Volatile private var stopped = false
    private var socket: WebSocket? = null
    @Volatile var session: SendspinSession? = null; private set
    private var ticker: ScheduledFuture<*>? = null
    private var backoffMs = 2_000L
    @Volatile var lastError: String? = null; private set

    fun start() {
        exec.execute { connect() }
        ticker = exec.scheduleWithFixedDelay({ runCatching { session?.tick() } }, 100, 100, TimeUnit.MILLISECONDS)
    }

    fun stop() {
        stopped = true
        exec.execute {
            ticker?.cancel(false)
            session?.goodbye("shutdown")
            session?.closed()
            session = null
            socket?.close(1000, null)
            socket = null
        }
        exec.shutdown()
    }

    /** On the session's thread; after [stop] (the executor shut down), nothing. */
    private fun onThread(block: () -> Unit) {
        runCatching { exec.execute(block) }
    }

    private fun connect() {
        if (stopped) return
        val target = url ?: discover()
        if (target == null) {
            lastError = "no Music Assistant found"
            retry()
            return
        }
        val request = runCatching { Request.Builder().url(target).build() }.getOrNull()
        if (request == null) {
            lastError = "bad address"
            retry()
            return
        }
        val generation = Any()
        current = generation
        val wire = object : SendspinWire {
            override fun sendText(text: String) { socket?.send(text) }
            override fun sendBinary(bytes: ByteArray) { socket?.send(bytes.toByteString()) }
            override fun close(why: String) { socket?.close(1000, null) }
        }
        val s = newSession(wire)
        session = s
        Log.i(tag, "connecting to Music Assistant")
        socket = http.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                onThread { if (current === generation) { lastError = null; s.start() } }
            }
            override fun onMessage(webSocket: WebSocket, text: String) {
                onThread { if (current === generation) s.onText(text) }
            }
            override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
                val arrival = System.nanoTime() / 1000
                val data = bytes.toByteArray()
                onThread {
                    if (current !== generation) return@onThread
                    s.onBinary(data, arrival)
                    if (s.state != SpeakerState.CONNECTING) backoffMs = 2_000L
                }
            }
            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) {
                webSocket.close(1000, null)
            }
            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) = gone(generation, null)
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) =
                gone(generation, t.javaClass.simpleName)
        })
    }

    @Volatile private var current: Any? = null

    private fun gone(generation: Any, error: String?) {
        onThread {
            if (current !== generation) return@onThread
            current = null
            if (error != null) lastError = error
            session?.closed()
            session = null
            socket = null
            if (!stopped) {
                Log.i(tag, "Music Assistant connection closed${error?.let { " ($it)" } ?: ""}")
                retry()
            }
        }
    }

    private fun retry() {
        if (stopped) return
        val wait = backoffMs
        backoffMs = (backoffMs * 2).coerceAtMost(60_000L)
        runCatching { exec.schedule({ connect() }, wait, TimeUnit.MILLISECONDS) }
    }

    /** The first Sendspin server announced on the network, as `ws://host:port/path`. */
    @Suppress("DEPRECATION") // resolveService: its replacement needs API 34; minSdk is 30
    private fun discover(): String? {
        val nsd = ctx.getSystemService(Context.NSD_SERVICE) as? NsdManager ?: return null
        val found = java.util.concurrent.LinkedBlockingQueue<String>()
        val listener = object : NsdManager.DiscoveryListener {
            override fun onServiceFound(info: NsdServiceInfo) {
                nsd.resolveService(info, object : NsdManager.ResolveListener {
                    override fun onServiceResolved(r: NsdServiceInfo) {
                        val host = r.host?.hostAddress ?: return
                        if (host.contains(':') || r.host?.isLoopbackAddress == true) return
                        val path = r.attributes["path"]?.toString(Charsets.UTF_8)?.takeIf { it.startsWith("/") } ?: "/sendspin"
                        found.offer("ws://$host:${r.port}$path")
                    }
                    override fun onResolveFailed(i: NsdServiceInfo, code: Int) {}
                })
            }
            override fun onDiscoveryStarted(type: String) {}
            override fun onDiscoveryStopped(type: String) {}
            override fun onServiceLost(info: NsdServiceInfo) {}
            override fun onStartDiscoveryFailed(type: String, code: Int) {}
            override fun onStopDiscoveryFailed(type: String, code: Int) {}
        }
        if (runCatching { nsd.discoverServices("_sendspin-server._tcp.", NsdManager.PROTOCOL_DNS_SD, listener) }.isFailure) return null
        return try {
            found.poll(6, TimeUnit.SECONDS)
        } finally {
            runCatching { nsd.stopServiceDiscovery(listener) }
        }
    }
}
