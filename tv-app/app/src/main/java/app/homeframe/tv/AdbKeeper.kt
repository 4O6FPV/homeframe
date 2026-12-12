package app.homeframe.tv

import android.content.Context
import android.content.pm.PackageManager
import android.provider.Settings
import java.net.InetSocketAddress
import java.net.Socket

/**
 * The Streamers can come up after a boot with network ADB on port 5555 closed, which cuts off
 * the hub (installs, rollback) and HA's ADB integration; switching wireless debugging on opens
 * it again (verified 2026-10-27). Needs WRITE_SECURE_SETTINGS, granted over adb by the hub.
 *
 * Only when 5555 is really closed, and at most once per boot: on a Wi-Fi network the box has
 * not been told to trust, switching the setting on makes Android ask "Allow wireless debugging
 * on this network?" and switch it straight back off. The keeper used to switch it on whenever
 * it read off, every 5 minutes, while the hub was connected on 5555 the whole time: the garage
 * Streamer showed that question all day (2026-11-26).
 */
object AdbKeeper {
    private const val KEY = "adb_wifi_enabled"
    private const val PORT = 5555

    /** Never in a store install (Google Play, the Amazon Appstore): the store updates it, and switching ADB on is not a store app's to do. */
    fun allowed(ctx: Context) = !FireOs.fromStore(ctx) && ctx.checkSelfPermission(android.Manifest.permission.WRITE_SECURE_SETTINGS) == PackageManager.PERMISSION_GRANTED

    fun enabled(ctx: Context) = Settings.Global.getInt(ctx.contentResolver, KEY, 0) == 1

    /** Whether to switch wireless debugging on now. */
    fun shouldEnable(keep: Boolean, allowed: Boolean, enabled: Boolean, portOpen: Boolean, boot: Int, triedBoot: Int): Boolean =
        keep && allowed && !enabled && !portOpen && boot != triedBoot

    /** adbd answering on 5555 (a connect and close; adbd logs and drops it). Not on the main thread. */
    private fun portOpen(): Boolean = runCatching {
        Socket().use { it.connect(InetSocketAddress("127.0.0.1", PORT), 1000) }; true
    }.getOrDefault(false)

    /** Off the main thread (a socket connect). */
    fun ensure(ctx: Context) {
        // Only where the hub asked for it (Google TV Streamers). On a Shield, switching on
        // wireless debugging replaced its classic network ADB on 5555 and cut off the hub and
        // HA's ADB integration (2026-10-27).
        if (!Prefs.keepAdbWifi || !allowed(ctx) || enabled(ctx)) return
        val boot = Settings.Global.getInt(ctx.contentResolver, Settings.Global.BOOT_COUNT, 0)
        val prefs = ctx.getSharedPreferences("adb_keeper", Context.MODE_PRIVATE)
        if (!shouldEnable(true, true, false, portOpen(), boot, prefs.getInt("tried_boot", -2))) return
        prefs.edit().putInt("tried_boot", boot).apply()
        runCatching { Settings.Global.putInt(ctx.contentResolver, KEY, 1) }
    }
}
