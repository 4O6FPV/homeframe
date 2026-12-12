package app.homeframe.tablet

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.wifi.WifiInfo
import android.net.wifi.WifiManager
import android.os.Build
import android.os.StatFs
import android.os.SystemClock
import kotlinx.serialization.json.JsonObjectBuilder
import kotlinx.serialization.json.put

/**
 * The tablet's vitals for the admin's Device health page (#123): its Wi-Fi signal and
 * how it is on the network, the storage left for the app, and how long since the tablet
 * started. The battery and its temperature already travel in [DeviceState].
 *
 * Each is null when Android would not say (no Wi-Fi, a driver's -127 "no signal"), and
 * is then left out of the report: the server reads a missing reading as "not said".
 * All four are cheap system calls, made once per report.
 */
data class Vitals(
    val wifiRssiDbm: Int? = null,
    val network: String? = null,
    val storageFreeMb: Double? = null,
    val uptimeS: Long? = null,
) {
    /** The report's keys (backend api/agent.py `AgentReport`). */
    fun putInto(json: JsonObjectBuilder) {
        rssi(wifiRssiDbm)?.let { json.put("wifi_rssi_dbm", it) }
        network?.takeIf { it == WIFI || it == ETHERNET }?.let { json.put("network", it) }
        storageFreeMb?.takeIf { it >= 0 }?.let { json.put("disk_free_mb", Math.round(it * 10) / 10.0) }
        uptimeS?.takeIf { it >= 0 }?.let { json.put("uptime_s", it) }
    }

    companion object {
        const val WIFI = "wifi"
        const val ETHERNET = "ethernet"

        /** A signal level Android can mean: -127 is its "no signal", 0 and above a driver's blank. */
        fun rssi(dbm: Int?): Int? = dbm?.takeIf { it in -126..-1 }

        /** Bytes free as MB, to a tenth. */
        fun megabytes(bytes: Long): Double = Math.round(bytes / 104_857.6) / 10.0

        /** The Wi-Fi signal: from the network's own info on Android 10 and later, from WifiManager on Android 9. */
        private fun wifiRssi(ctx: Context, caps: NetworkCapabilities?): Int? =
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.Q) {
                (caps?.transportInfo as? WifiInfo)?.rssi
            } else {
                @Suppress("DEPRECATION")
                runCatching { ctx.applicationContext.getSystemService(WifiManager::class.java)?.connectionInfo?.rssi }.getOrNull()
            }

        fun read(ctx: Context): Vitals {
            val caps = runCatching {
                val cm = ctx.getSystemService(ConnectivityManager::class.java)
                cm?.getNetworkCapabilities(cm.activeNetwork)
            }.getOrNull()
            val network = when {
                caps == null -> null
                caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) -> WIFI
                caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET) -> ETHERNET
                else -> null
            }
            val rssi = if (network == WIFI) wifiRssi(ctx, caps) else null
            return Vitals(
                wifiRssiDbm = rssi(rssi),
                network = network,
                storageFreeMb = runCatching { megabytes(StatFs(ctx.filesDir.path).availableBytes) }.getOrNull(),
                uptimeS = SystemClock.elapsedRealtime() / 1000,
            )
        }
    }
}
