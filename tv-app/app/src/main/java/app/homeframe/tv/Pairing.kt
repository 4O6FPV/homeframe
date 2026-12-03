package app.homeframe.tv

import android.content.Context
import android.net.ConnectivityManager
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.async
import kotlinx.coroutines.coroutineScope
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
 * Setting the TV up by a code, with nothing typed on the remote and no ADB
 * (docs/ADD-A-SCREEN.md, "the pairing protocol"; backend api/pairing.py).
 *
 * The TV finds the server on the network (`_homeframe._tcp`, else the legacy
 * `_hadash._tcp`; then, for a server on another network where announcements never
 * arrive, the last server it was paired to and the well-known names,
 * [PairLogic.candidates], #108) or is given its address, asks it for a code (`kind: tv`),
 * shows the code, and waits. Somebody types the code in the admin (Screens →
 * Add a screen → Enter the code on the screen) and picks the TV's room; the
 * waiting call then answers once with everything the ADB deploy used to hand
 * over (ProvisionActivity). The start's secret is kept in memory only and
 * nothing here is logged.
 *
 * ADB provisioning stays: it is the power user's path, and the server's.
 */
object PairLogic {
    /** The server's admin port when an address is typed without one (docs/INSTALL.md). */
    const val DEFAULT_PORT = 8080
    /** The TV port when the server's announcement does not say (backend settings). */
    const val DEFAULT_TV_PORT = 8520

    /**
     * What somebody typed, as a base URL: "192.168.0.5" → "http://192.168.0.5:8080",
     * "homeframe.local:9000/" → "http://homeframe.local:9000". Null for nothing usable.
     */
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
        val hasPort = hostPort.substringAfterLast(':', "").let { it.isNotEmpty() && it.all(Char::isDigit) } &&
            !hostPort.startsWith("[")
        val port = if (hasPort) hostPort.substringAfterLast(':').toIntOrNull() else null
        if (port != null && port !in 1..65535) return null
        val host = if (hasPort) hostPort.substringBeforeLast(':') else hostPort
        if (host.isEmpty() || !host.all { it.isLetterOrDigit() || it == '.' || it == '-' || it == '[' || it == ']' || it == ':' }) return null
        val withPort = if (hasPort) hostPort else if (scheme == "https") host else "$host:$defaultPort"
        return "$scheme://$withPort"
    }

    /** The hub (TV port) address: the server's own answer, else the paired host on the TV port. */
    fun hubUrl(given: String, base: String, tvPort: Int?): String {
        if (given.isNotBlank()) return given.trimEnd('/')
        val scheme = base.substringBefore("://")
        val host = base.substringAfter("://").substringBefore('/').let { hp ->
            if (hp.startsWith("[")) hp.substringBefore("]") + "]" else hp.substringBeforeLast(':', hp)
        }
        return "$scheme://$host:${tvPort ?: DEFAULT_TV_PORT}"
    }

    /** The name the server is reached at when nobody set one up ("homeframe.local"). */
    const val WELL_KNOWN = "homeframe"

    /**
     * Where to look after the announcements found nothing (#108), in order: the server this
     * TV was last paired to, the well-known names ("homeframe.local", then "homeframe", which
     * the router's DNS answers on many home networks), then "homeframe.<domain>" for each
     * search domain the network's DHCP handed out. Each once.
     */
    fun candidates(last: String, domains: List<String>): List<String> {
        val out = linkedSetOf<String>()
        normalise(last)?.let(out::add)
        out += "http://$WELL_KNOWN.local:$DEFAULT_PORT"
        out += "http://$WELL_KNOWN:$DEFAULT_PORT"
        for (d in domains) if (d != "local") out += "http://$WELL_KNOWN.$d:$DEFAULT_PORT"
        return out.toList()
    }

    /** The network's DNS search domains, as Android gives them ("lan home.arpa"): valid names only. */
    fun searchDomains(raw: String?): List<String> = raw.orEmpty().split(' ', ',', ';', '\n', '\t')
        .map { it.trim().trim('.').lowercase() }
        .filter { d -> d.isNotEmpty() && d.length <= 200 && d.all { it.isLetterOrDigit() || it == '.' || it == '-' } }
        .distinct()

    /** A `/healthz` answer that is a Homeframe server's (backend api/health.py), not any web server's. */
    fun isHomeframe(body: String): Boolean = runCatching {
        val o = Json.parseToJsonElement(body).jsonObject
        o["status"]?.jsonPrimitive?.content == "ok" && "setup_complete" in o && "version" in o
    }.getOrDefault(false)

    sealed interface Wait {
        data object Waiting : Wait
        data object Expired : Wait
        data class Paired(val delivery: Delivery) : Wait
    }

    data class Delivery(
        val tvId: String, val room: String, val token: String,
        val hubUrl: String, val haUrl: String, val haToken: String, val discoverySecret: String,
    )

    fun parseWait(body: String): Wait {
        val o = Json.parseToJsonElement(body).jsonObject
        fun s(k: String) = o[k]?.jsonPrimitive?.content.orEmpty()
        return when (s("status")) {
            "paired" -> {
                if (s("room").isEmpty() || s("token").isEmpty()) error("paired without a room or key")
                Wait.Paired(Delivery(s("tv_id"), s("room"), s("token"), s("hub_url"), s("ha_url"), s("ha_token"), s("discovery_secret")))
            }
            "expired" -> Wait.Expired
            else -> Wait.Waiting
        }
    }

    /** "ABCDEF" → "ABC DEF": read across a room in two halves (the server's own `shown`). */
    fun spaced(code: String): String = code.replace(" ", "").let { if (it.length == 6) it.take(3) + " " + it.drop(3) else it }

    /** A sentence for a refused start (403: not the home network; 429: too many). */
    fun refusal(status: Int): String = when (status) {
        403 -> "The server only gives codes to screens on your home network."
        429 -> "Too many codes asked for. Trying again in a moment."
        404 -> "That server is too old to pair by code. Update it, or set the TV up from the admin."
        else -> "The server answered $status."
    }
}

class PairException(val status: Int, message: String) : Exception(message)

/** The device's three calls (backend api/pairing.py), on [base] (the admin port). */
class PairClient(private val base: String) {
    private val http = OkHttpClient.Builder()
        .connectTimeout(5, TimeUnit.SECONDS)
        .readTimeout(35, TimeUnit.SECONDS)      // the server holds a wait up to 25 s
        .callTimeout(40, TimeUnit.SECONDS).addInterceptor(DemoNet).build()
    private val jsonType = "application/json".toMediaType()

    data class Started(val pairId: String, val secret: String, val code: String, val expiresIn: Int)

    private suspend fun post(path: String, body: JsonObject): String = withContext(Dispatchers.IO) {
        http.newCall(Request.Builder().url("$base$path").post(body.toString().toRequestBody(jsonType)).build()).execute().use { r ->
            if (!r.isSuccessful) throw PairException(r.code, PairLogic.refusal(r.code))
            r.body?.string().orEmpty()
        }
    }

    suspend fun start(label: String): Started {
        val o = Json.parseToJsonElement(post("/api/pair/start", buildJsonObject {
            put("kind", "tv"); put("label", label.take(60))
        })).jsonObject
        fun s(k: String) = o[k]?.jsonPrimitive?.content.orEmpty()
        return Started(s("pair_id"), s("secret"), s("code"), s("expires_in").toIntOrNull() ?: 600)
    }

    suspend fun wait(st: Started): PairLogic.Wait =
        PairLogic.parseWait(post("/api/pair/wait", buildJsonObject { put("pair_id", st.pairId); put("secret", st.secret) }))

    suspend fun cancel(st: Started) {
        runCatching { post("/api/pair/cancel", buildJsonObject { put("pair_id", st.pairId); put("secret", st.secret) }) }
    }
}

/** A Homeframe server answering on the network: its name, admin address and TV port. */
data class FoundServer(val name: String, val base: String, val tvPort: Int?)

object PairFinder {
    private val SERVICES = listOf("_homeframe._tcp.", "_hadash._tcp.")

    /** Every server that answers within [windowMs], IPv4, one entry per address. */
    @Suppress("DEPRECATION") // resolveService: the replacement needs API 34; these TVs run 11+
    suspend fun browse(ctx: Context, windowMs: Long = 5_000): List<FoundServer> {
        val nsd = ctx.getSystemService(Context.NSD_SERVICE) as NsdManager
        val found = linkedMapOf<String, FoundServer>()
        val listeners = SERVICES.map { service ->
            object : NsdManager.DiscoveryListener {
                override fun onServiceFound(info: NsdServiceInfo) {
                    nsd.resolveService(info, object : NsdManager.ResolveListener {
                        override fun onServiceResolved(r: NsdServiceInfo) {
                            val host = r.host?.hostAddress ?: return
                            if (host.contains(':')) return
                            val tvPort = r.attributes["tv_port"]?.let { String(it).toIntOrNull() }
                            val base = "http://$host:${r.port}"
                            synchronized(found) { found.putIfAbsent(base, FoundServer(r.serviceName ?: host, base, tvPort)) }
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

    private val probe = OkHttpClient.Builder().callTimeout(3, TimeUnit.SECONDS).addInterceptor(DemoNet).build()

    private suspend fun healthy(base: String): Boolean = withContext(Dispatchers.IO) {
        runCatching { probe.newCall(Request.Builder().url("$base/healthz").build()).execute().use { it.isSuccessful } }
            .getOrDefault(false)
    }

    /**
     * When nothing announced itself (#108: a server on another network, where mDNS never
     * arrives): the first of [PairLogic.candidates] that answers as a Homeframe server. All
     * are asked at once, so the wait is one timeout, not one per name; the order decides.
     */
    suspend fun fallback(ctx: Context): FoundServer? = coroutineScope {
        val tries = PairLogic.candidates(Prefs.pairServer, PairLogic.searchDomains(domains(ctx)))
            .map { base -> base to async { isHomeframe(base) } }
        tries.firstOrNull { (_, answer) -> answer.await() }?.let { (base, _) ->
            tries.forEach { it.second.cancel() }
            FoundServer(base.substringAfter("://"), base, null)
        }
    }

    private fun domains(ctx: Context): String? = runCatching {
        val cm = ctx.getSystemService(ConnectivityManager::class.java)
        cm?.getLinkProperties(cm.activeNetwork)?.domains
    }.getOrNull()

    private suspend fun isHomeframe(base: String): Boolean = withContext(Dispatchers.IO) {
        runCatching {
            probe.newCall(Request.Builder().url("$base/healthz").build()).execute().use {
                it.isSuccessful && PairLogic.isHomeframe(it.body?.string().orEmpty())
            }
        }.getOrDefault(false)
    }
}
