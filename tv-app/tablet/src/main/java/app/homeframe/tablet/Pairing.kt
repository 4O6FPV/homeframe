package app.homeframe.tablet

import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.put
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import java.util.concurrent.TimeUnit

/**
 * Setting the tablet up by a code, with no ADB (docs/ADD-A-SCREEN.md, "the pairing
 * protocol"; backend api/pairing.py): find the server (`_homeframe._tcp`, else the
 * legacy `_hadash._tcp`) or take a typed address, ask it for a code (`kind: tablet`),
 * show it, and wait. Adopting the code in the admin answers the wait once with the
 * panel's id, its key and the discovery secret: what ProvisionActivity takes over ADB.
 * The start's secret stays in memory; nothing here is logged.
 */
object PairLogic {
    const val DEFAULT_PORT = 8080

    /** "192.168.0.5" → "http://192.168.0.5:8080"; null for nothing usable. */
    fun normalise(typed: String, defaultPort: Int = DEFAULT_PORT): String? {
        var t = typed.trim().trimEnd('/')
        if (t.isEmpty() || t.any { it.isWhitespace() }) return null
        val scheme = when {
            t.startsWith("http://", ignoreCase = true) -> "http"
            t.startsWith("https://", ignoreCase = true) -> "https"
            t.contains("://") -> return null
            else -> "http"
        }
        t = t.substringAfter("://")
        val hostPort = t.substringBefore('/')
        if (hostPort.isEmpty() || hostPort.startsWith(":")) return null
        val tail = hostPort.substringAfterLast(':', "")
        val hasPort = tail.isNotEmpty() && tail.all(Char::isDigit)
        if (hasPort && tail.toInt() !in 1..65535) return null
        val host = if (hasPort) hostPort.substringBeforeLast(':') else hostPort
        if (host.isEmpty() || !host.all { it.isLetterOrDigit() || it == '.' || it == '-' }) return null
        return "$scheme://" + if (hasPort) hostPort else if (scheme == "https") host else "$host:$defaultPort"
    }

    sealed interface Wait {
        data object Waiting : Wait
        data object Expired : Wait
        /** [use]: what the admin made it ([UsePolicy]); null from a server before #90. */
        data class Paired(val panelId: String, val token: String, val discoverySecret: String, val use: String? = null) : Wait
    }

    fun parseWait(body: String): Wait {
        val o = Json.parseToJsonElement(body).jsonObject
        fun s(k: String) = o[k]?.jsonPrimitive?.content.orEmpty()
        return when (s("status")) {
            "paired" -> {
                if (s("token").isEmpty()) error("paired without a key")
                Wait.Paired(s("panel_id"), s("token"), s("discovery_secret"), UsePolicy.parse(o["use"]?.jsonPrimitive?.content))
            }
            "expired" -> Wait.Expired
            else -> Wait.Waiting
        }
    }

    fun spaced(code: String): String = code.replace(" ", "").let { if (it.length == 6) it.take(3) + " " + it.drop(3) else it }

    fun refusal(status: Int): String = when (status) {
        403 -> "The server only gives codes to screens on your home network."
        429 -> "Too many codes asked for. Trying again in a moment."
        404 -> "That server is too old to pair by code. Update it, or add the tablet from the admin."
        else -> "The server answered $status."
    }

    /** Keep what pairing handed over, as ProvisionActivity keeps it. */
    fun save(base: String, p: Wait.Paired) {
        Prefs.serverUrl = base
        Prefs.homeUrl = base
        if (p.panelId.isNotEmpty()) Prefs.panelId = p.panelId
        if (p.discoverySecret.isNotEmpty()) Prefs.discoverySecret = p.discoverySecret
        Prefs.panelToken = p.token
        // What the admin made it: a room's screen or someone's own app (#90). A server
        // from before says nothing, and then it is what the first screen chose.
        p.use?.let { Prefs.use = it }
        if (Prefs.use.isEmpty()) Prefs.use = UsePolicy.ROOM
    }
}

class PairException(val status: Int, message: String) : Exception(message)

class PairClient(private val base: String) {
    private val http = OkHttpClient.Builder()
        .connectTimeout(5, TimeUnit.SECONDS)
        .readTimeout(35, TimeUnit.SECONDS)
        .callTimeout(40, TimeUnit.SECONDS).build()
    private val jsonType = "application/json".toMediaType()

    data class Started(val pairId: String, val secret: String, val code: String)

    private suspend fun post(path: String, body: JsonObject): String = withContext(Dispatchers.IO) {
        http.newCall(Request.Builder().url("$base$path").post(body.toString().toRequestBody(jsonType)).build()).execute().use { r ->
            if (!r.isSuccessful) throw PairException(r.code, PairLogic.refusal(r.code))
            r.body?.string().orEmpty()
        }
    }

    /** [use]: what the first screen chose ([UsePolicy]), a hint the admin sees beside the code. */
    suspend fun start(label: String, use: String? = null): Started {
        val o = Json.parseToJsonElement(post("/api/pair/start", buildJsonObject {
            put("kind", "tablet"); put("label", label.take(60))
            use?.let { put("use", it) }
        })).jsonObject
        fun s(k: String) = o[k]?.jsonPrimitive?.content.orEmpty()
        return Started(s("pair_id"), s("secret"), s("code"))
    }

    suspend fun wait(st: Started): PairLogic.Wait =
        PairLogic.parseWait(post("/api/pair/wait", buildJsonObject { put("pair_id", st.pairId); put("secret", st.secret) }))

    suspend fun cancel(st: Started) {
        runCatching { post("/api/pair/cancel", buildJsonObject { put("pair_id", st.pairId); put("secret", st.secret) }) }
    }
}

data class FoundServer(val name: String, val base: String)

object PairFinder {
    private val SERVICES = listOf("_homeframe._tcp.", "_hadash._tcp.")

    suspend fun browse(ctx: Context, windowMs: Long = 5_000): List<FoundServer> {
        val nsd = ctx.getSystemService(Context.NSD_SERVICE) as NsdManager
        val found = linkedMapOf<String, FoundServer>()
        val listeners = SERVICES.map { service ->
            object : NsdManager.DiscoveryListener {
                @Suppress("DEPRECATION") // resolveService: the replacement needs API 34
                override fun onServiceFound(info: NsdServiceInfo) {
                    nsd.resolveService(info, object : NsdManager.ResolveListener {
                        override fun onServiceResolved(r: NsdServiceInfo) {
                            val host = r.host?.hostAddress ?: return
                            if (host.contains(':')) return
                            val base = Proof.baseUrl(host, r.port)
                            synchronized(found) { found.putIfAbsent(base, FoundServer(r.serviceName ?: host, base)) }
                        }
                        override fun onResolveFailed(i: NsdServiceInfo, code: Int) {}
                    })
                }
                override fun onDiscoveryStarted(type: String) {}
                override fun onDiscoveryStopped(type: String) {}
                override fun onServiceLost(info: NsdServiceInfo) {}
                override fun onStartDiscoveryFailed(type: String, code: Int) {}
                override fun onStopDiscoveryFailed(type: String, code: Int) {}
            }.also { l -> runCatching { nsd.discoverServices(service, NsdManager.PROTOCOL_DNS_SD, l) } }
        }
        val answered = try {
            delay(windowMs)
            synchronized(found) { found.values.toList() }
        } finally {
            listeners.forEach { runCatching { nsd.stopServiceDiscovery(it) } }
        }
        // Only servers this device can reach: an announcement can come from a server on
        // another network (the garage TV first offered a stopped staging server, 2026-12-01).
        return answered.filter { healthy(it.base) }
    }

    private val probe = OkHttpClient.Builder().callTimeout(3, TimeUnit.SECONDS).build()

    private suspend fun healthy(base: String): Boolean = withContext(Dispatchers.IO) {
        runCatching { probe.newCall(Request.Builder().url("$base/healthz").build()).execute().use { it.isSuccessful } }
            .getOrDefault(false)
    }
}
