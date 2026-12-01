package app.homeframe.tv

import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.util.Log
import kotlinx.coroutines.*
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.OkHttpClient
import okhttp3.Request
import java.security.SecureRandom
import java.util.concurrent.TimeUnit
import javax.crypto.Mac
import javax.crypto.spec.SecretKeySpec

/**
 * Finding the screens server again after its address changed.
 *
 * The server announces itself as `_homeframe._tcp` and, for screens installed
 * before the project was renamed from hadash, `_hadash._tcp`, with its TV port
 * in the TXT record (backend/homeframe/announce.py). This app still browses the
 * legacy name, which every server announces; moving it to `_homeframe._tcp`
 * belongs with the applicationId migration (tv-app/README.md). Only when the saved address has stopped
 * answering does the TV look, and a server it finds must prove it holds the
 * install's discovery secret — HMAC-SHA256(secret, nonce + "\n" + the address
 * the TV reached it at), the same proof the Pi agents check — before the TV
 * moves to it and hands it its token. Nobody has to give the server a fixed
 * IP or know what one is.
 */
object Discovery {
    private const val TAG = "Discovery"
    private const val SERVICE = "_hadash._tcp." // legacy name, still announced; see above
    private val http = OkHttpClient.Builder().callTimeout(5, TimeUnit.SECONDS).addInterceptor(DemoNet).build()

    /** The proof a real server gives for [nonce] when reached at [host] ("ip:port"). */
    fun expectedProof(secret: String, nonce: String, host: String): String {
        val mac = Mac.getInstance("HmacSHA256")
        mac.init(SecretKeySpec(secret.toByteArray(), "HmacSHA256"))
        return mac.doFinal("$nonce\n$host".toByteArray()).joinToString("") { "%02x".format(it) }
    }

    fun newNonce(): String = ByteArray(16).also { SecureRandom().nextBytes(it) }.joinToString("") { "%02x".format(it) }

    /** A base URL from what the announcement says: the TV port when given, else the main one. */
    fun baseUrl(host: String, port: Int, tvPort: String?): String =
        "http://$host:${tvPort?.toIntOrNull() ?: port}"

    /** Look for the server for up to [windowMs]; a proven base URL, or null. */
    suspend fun find(ctx: Context, secret: String, windowMs: Long = 15_000): String? {
        if (secret.isEmpty()) return null
        val candidates = withTimeoutOrNull(windowMs) { browse(ctx) } ?: emptyList()
        for (base in candidates.distinct()) {
            if (proves(base, secret)) return base
            Log.w(TAG, "$base answered but could not prove it is this house's server")
        }
        return null
    }

    private suspend fun proves(base: String, secret: String): Boolean = withContext(Dispatchers.IO) {
        runCatching {
            val nonce = newNonce()
            val host = base.removePrefix("http://").removePrefix("https://")
            val body = http.newCall(Request.Builder().url("$base/api/tv/identity?nonce=$nonce").build())
                .execute().use { it.body?.string() }.orEmpty()
            val got = json.parseToJsonElement(body).jsonObject["proof"]?.jsonPrimitive?.content.orEmpty()
            got.isNotEmpty() &&
                java.security.MessageDigest.isEqual(got.toByteArray(), expectedProof(secret, nonce, host).toByteArray())
        }.getOrDefault(false)
    }

    @Suppress("DEPRECATION") // resolveService: the replacement needs API 34; these TVs run 11+
    private suspend fun browse(ctx: Context): List<String> = coroutineScope {
        val nsd = ctx.getSystemService(Context.NSD_SERVICE) as NsdManager
        val found = mutableListOf<String>()
        val listener = object : NsdManager.DiscoveryListener {
            override fun onServiceFound(info: NsdServiceInfo) {
                nsd.resolveService(info, object : NsdManager.ResolveListener {
                    override fun onServiceResolved(r: NsdServiceInfo) {
                        val host = r.host?.hostAddress ?: return
                        val tvPort = r.attributes["tv_port"]?.let { String(it) }
                        synchronized(found) { found += baseUrl(host, r.port, tvPort) }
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
        nsd.discoverServices(SERVICE, NsdManager.PROTOCOL_DNS_SD, listener)
        try {
            // Answers trickle in; give them a few seconds, then try what came.
            delay(6_000)
            synchronized(found) { found.toList() }
        } finally {
            runCatching { nsd.stopServiceDiscovery(listener) }
        }
    }
}
