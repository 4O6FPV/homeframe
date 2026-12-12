package app.homeframe.tablet

import android.Manifest
import android.content.Context
import android.content.pm.PackageManager
import android.provider.Settings

/**
 * Tablets switch Wireless debugging off at a restart (some also when the Wi-Fi drops), and
 * with it the server's way to update the app. Switching it back on is all it takes: the
 * server's key stays paired, and the server finds the new port itself
 * (backend panels/android.py `_target`). Needs WRITE_SECURE_SETTINGS, granted over adb at
 * install; without it this does nothing.
 */
object AdbKeeper {
    private const val KEY = "adb_wifi_enabled"

    fun ensure(ctx: Context) {
        // Never in a store install (Google Play, the Amazon Appstore): the store updates it, not ADB.
        if (FireOs.fromStore(ctx)) return
        if (ctx.checkSelfPermission(Manifest.permission.WRITE_SECURE_SETTINGS) != PackageManager.PERMISSION_GRANTED) return
        val resolver = ctx.contentResolver
        if (Settings.Global.getInt(resolver, KEY, 0) == 1) return
        runCatching { Settings.Global.putInt(resolver, KEY, 1) }
    }
}
