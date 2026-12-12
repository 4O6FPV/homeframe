package app.homeframe.tv

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import android.net.wifi.WifiInfo
import android.net.wifi.WifiManager
import android.os.Build
import android.os.StatFs
import android.os.SystemClock
import java.io.File
import kotlinx.serialization.json.JsonObjectBuilder
import kotlinx.serialization.json.put

/**
 * The TV's vitals for the admin's Device health page (#123), sent with every heartbeat:
 * its Wi-Fi signal (a streaming box on weak Wi-Fi buffers and drops the server), whether
 * it is on Wi-Fi or a cable, the storage left (a full box stops installing updates), its
 * processor's temperature where the kernel lets an app read it, and how long since it
 * started.
 *
 * Each is null when Android would not say, and is then left out: the server reads a
 * missing reading as "not said", never as a fault. All are cheap reads, once a heartbeat.
 */
data class Vitals(
    val wifiRssiDbm: Int? = null,
    val network: String? = null,
    val storageFreeMb: Double? = null,
    val tempC: Double? = null,
    val uptimeS: Long? = null,
) {
    /** The heartbeat's keys (backend tv/tv_api.py, the heartbeat's state). */
    fun putInto(json: JsonObjectBuilder) {
        rssi(wifiRssiDbm)?.let { json.put("wifi_rssi_dbm", it) }
        network?.takeIf { it == WIFI || it == ETHERNET }?.let { json.put("network", it) }
        storageFreeMb?.takeIf { it >= 0 }?.let { json.put("storage_free_mb", Math.round(it * 10) / 10.0) }
        tempC?.let { json.put("temp_c", it) }
        uptimeS?.takeIf { it >= 0 }?.let { json.put("uptime_s", it) }
    }

    companion object {
        const val WIFI = "wifi"
        const val ETHERNET = "ethernet"

        /** A signal level Android can mean: -127 is its "no signal", 0 and above a driver's blank. */
        fun rssi(dbm: Int?): Int? = dbm?.takeIf { it in -126..-1 }

        /** Bytes free as MB, to a tenth. */
        fun megabytes(bytes: Long): Double = Math.round(bytes / 104_857.6) / 10.0

        /** A thermal zone's reading (thousandths of a degree on most boxes, degrees on some) as °C. */
        fun celsius(raw: String?): Double? {
            val value = raw?.trim()?.toLongOrNull() ?: return null
            val c = if (value > 1000 || value < -1000) value / 1000.0 else value.toDouble()
            return (Math.round(c * 10) / 10.0).takeIf { it in -40.0..150.0 }
        }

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
                // Many boxes keep this file from apps (SELinux): then it is simply not said.
                tempC = runCatching { celsius(File("/sys/class/thermal/thermal_zone0/temp").readText()) }.getOrNull(),
                uptimeS = SystemClock.elapsedRealtime() / 1000,
            )
        }
    }
}
