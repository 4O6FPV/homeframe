package app.homeframe.tablet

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
 * Setting the tablet up by a code, with no ADB (docs/ADD-A-SCREEN.md, "the pairing
 * protocol"; backend api/pairing.py): find the server (`_homeframe._tcp`, else the
 * legacy `_hadash._tcp`; then, for a server on another network where announcements
 * never arrive, the last server this device was paired to and the well-known names,
 * [PairLogic.candidates], #108), take a typed address, or scan the QR code on the
 * admin's Add a screen ([PairLogic.parseScan]); ask it for a code (`kind: tablet`),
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

    /** The name the server is reached at when nobody set one up ("homeframe.local"). */
    const val WELL_KNOWN = "homeframe"

    /**
     * Where to look after the announcements found nothing (#108), in order: the server this
     * device was last paired to, the well-known names ("homeframe.local", then "homeframe",
     * which the router's DNS answers on many home networks), then "homeframe.<domain>" for
     * each search domain the network's DHCP handed out. Each once.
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

    /** What the admin's QR code says: the server's address and the one-time invite. */
    data class Scanned(val base: String, val invite: String?)

    private val INVITE = Regex("^[A-Za-z0-9_-]{16,128}$")

    /**
     * The QR code on the admin's Add a screen (`http://192.0.2.10:8080/pair?invite=…`, #108)
     * as an address and an invite. Null for anything else: a code that is not a web address,
     * or one with something other than `/pair` in its path.
     */
    fun parseScan(text: String): Scanned? {
        val t = text.trim()
        if (!t.startsWith("http://", ignoreCase = true) && !t.startsWith("https://", ignoreCase = true)) return null
        val scheme = t.substringBefore("://")
        val rest = t.substringAfter("://")
        val hostPort = rest.substringBefore('/').substringBefore('?').substringBefore('#')
        val path = rest.drop(hostPort.length).substringBefore('?').substringBefore('#')
        if (path.trimEnd('/') !in listOf("", "/pair")) return null
        val base = normalise("$scheme://$hostPort") ?: return null
        val query = rest.substringAfter('?', "").substringBefore('#')
        val invite = query.split('&').firstOrNull { it.startsWith("invite=") }?.substringAfter('=')
            ?.let { java.net.URLDecoder.decode(it, "UTF-8") }?.takeIf { INVITE.matches(it) }
        return Scanned(base, invite)
    }

    /** What the app runs on, as the admin's suggested name says it ("Sam's phone"). */
    fun formFor(smallestWidthDp: Int): String = if (smallestWidthDp in 1 until 600) "phone" else "tablet"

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

    /** The code for a screen reader, a character at a time ("1 2 3 4 5 6"): never "one hundred twenty-three". */
    fun spoken(code: String): String = code.filterNot { it.isWhitespace() }.toList().joinToString(" ")

    fun refusal(status: Int): String = when (status) {
        403 -> "The server only gives codes to screens on your home network."
        429 -> "Too many codes asked for. Trying again in a moment."
        404 -> "That server is too old to pair by code. Update it, or add the tablet from the admin."
        else -> "The server answered $status."
    }

    /** Keep what pairing handed over, as ProvisionActivity keeps it. */
    fun save(base: String, p: Wait.Paired) {
        Prefs.serverUrl = base
        Prefs.lastServer = base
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

    data class Started(val pairId: String, val secret: String, val code: String, val invited: Boolean = false)

    private suspend fun post(path: String, body: JsonObject): String = withContext(Dispatchers.IO) {
        http.newCall(Request.Builder().url("$base$path").post(body.toString().toRequestBody(jsonType)).build()).execute().use { r ->
            if (!r.isSuccessful) throw PairException(r.code, PairLogic.refusal(r.code))
            r.body?.string().orEmpty()
        }
    }

    /**
     * [use]: what the first screen chose ([UsePolicy]), a hint the admin sees beside the code;
     * [form]: "phone" or "tablet", for the name the admin suggests; [invite]: from the admin's
     * QR code, so the admin's page offers this device at once (#108).
     */
    suspend fun start(label: String, use: String? = null, form: String? = null, invite: String? = null): Started {
        val o = Json.parseToJsonElement(post("/api/pair/start", buildJsonObject {
            put("kind", "tablet"); put("label", label.take(60))
            use?.let { put("use", it) }
            form?.let { put("form", it) }
            invite?.let { put("invite", it) }
        })).jsonObject
        fun s(k: String) = o[k]?.jsonPrimitive?.content.orEmpty()
        return Started(s("pair_id"), s("secret"), s("code"), s("invited") == "true")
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

    /**
     * When nothing announced itself (#108: a server on another network, where mDNS never
     * arrives): the first of [PairLogic.candidates] that answers as a Homeframe server. All
     * are asked at once, so the wait is one timeout, not one per name; the order decides.
     */
    suspend fun fallback(ctx: Context): FoundServer? = coroutineScope {
        val tries = PairLogic.candidates(Prefs.lastServer, PairLogic.searchDomains(domains(ctx)))
            .map { base -> base to async { isHomeframe(base) } }
        tries.firstOrNull { (_, answer) -> answer.await() }?.let { (base, _) ->
            tries.forEach { it.second.cancel() }
            FoundServer(base.substringAfter("://"), base)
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
