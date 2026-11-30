package app.homeframe.tablet

import android.content.Context
import android.net.nsd.NsdManager
import android.net.nsd.NsdServiceInfo
import android.util.Log
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.delay
import kotlinx.coroutines.withContext
import kotlinx.serialization.json.jsonObject
import okhttp3.OkHttpClient
import okhttp3.Request
import java.util.concurrent.TimeUnit

/**
 * Finding the server again after its address changed (agent/hadash_agent/discovery.py).
 *
 * Only when the current address has stopped answering: discovery never overrides a
 * working configuration. Browses `_homeframe._tcp` first, then the legacy
 * `_hadash._tcp`, and a candidate must prove the install's discovery secret over
 * the address we reached it at before the tablet hands it its token. No secret, no
 * browsing.
 */
object Discovery {
    private const val TAG = "HfDiscovery"
    private val SERVICES = listOf("_homeframe._tcp.", "_hadash._tcp.")
    private val http = OkHttpClient.Builder().callTimeout(5, TimeUnit.SECONDS).build()

    /** A proven base URL other than [current], or null to keep retrying the old one. */
    suspend fun find(ctx: Context, secret: String, current: String): String? {
        if (secret.isEmpty()) return null
        if (healthy(current)) return null
        for (service in SERVICES) {
            for (base in browse(ctx, service).distinct()) {
                if (base == current.trimEnd('/')) continue
                if (proves(base, secret)) return base
                Log.w(TAG, "a server answered but could not prove it is this install's")
            }
        }
        return null
    }

    private suspend fun healthy(base: String): Boolean = withContext(Dispatchers.IO) {
        runCatching {
            http.newCall(Request.Builder().url("$base/healthz").build()).execute().use { it.isSuccessful }
        }.getOrDefault(false)
    }

    private suspend fun proves(base: String, secret: String): Boolean = withContext(Dispatchers.IO) {
        runCatching {
            val nonce = Proof.newNonce()
            val body = http.newCall(Request.Builder().url("$base/api/agent/identity?nonce=$nonce").build())
                .execute().use { it.body?.string() }.orEmpty()
            val given = json.parseToJsonElement(body).jsonObject.str("proof")
            Proof.verify(secret, nonce, Proof.hostHeader(base), given)
        }.getOrDefault(false)
    }

    @Suppress("DEPRECATION") // resolveService: its replacement needs API 34; minSdk is 30
    private suspend fun browse(ctx: Context, service: String): List<String> {
        val nsd = ctx.getSystemService(Context.NSD_SERVICE) as NsdManager
        val found = mutableListOf<String>()
        val listener = object : NsdManager.DiscoveryListener {
            override fun onServiceFound(info: NsdServiceInfo) {
                nsd.resolveService(info, object : NsdManager.ResolveListener {
                    override fun onServiceResolved(r: NsdServiceInfo) {
                        val host = r.host?.hostAddress ?: return
                        if (host.contains(':')) return // IPv4 only, as the Pi agent
                        synchronized(found) { found += Proof.baseUrl(host, r.port) }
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
        runCatching { nsd.discoverServices(service, NsdManager.PROTOCOL_DNS_SD, listener) }.onFailure { return emptyList() }
        try {
            delay(6_000) // answers trickle in; then try what came
            return synchronized(found) { found.toList() }
        } finally {
            runCatching { nsd.stopServiceDiscovery(listener) }
        }
    }
}
