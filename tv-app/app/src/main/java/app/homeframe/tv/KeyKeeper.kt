package app.homeframe.tv

import android.content.Context
import android.provider.Settings

/**
 * Keeps the remote's key service (KeyService: volume and mute to music mode's room, the sleep
 * keys) bound. On the Shields (Android 11) an accessibility service whose process dies (a crash,
 * a force-stop, a restart) is marked crashed and never bound again until its setting changes:
 * both Shields sat with it dead after a day of updates, so the bedroom's sleep key and music
 * mode's volume keys did nothing (2026-11-27). Writing the setting again rebinds it, as the hub
 * does after an install (tv/adb.py accessibility); this needs WRITE_SECURE_SETTINGS, which the
 * hub grants. Only touches it when the service is enabled here and still not connected.
 */
object KeyKeeper {
    /** Set by KeyService while it is connected (this process). */
    @Volatile var connected = false

    fun service(ctx: Context) = "${ctx.packageName}/${KeyService::class.java.name}"

    /** The setting with our service re-listed (others kept), or null when it isn't ours to fix. */
    fun relisted(setting: String?, ours: String, connected: Boolean): String? {
        if (connected) return null
        val list = setting.orEmpty().split(':').filter { it.isNotBlank() && it != "null" }
        if (ours !in list) return null          // not enabled for this TV: never turned on from here
        return (list.filter { it != ours } + ours).joinToString(":")
    }

    /** Off the main thread. */
    fun ensure(ctx: Context) {
        if (!AdbKeeper.allowed(ctx)) return
        val r = ctx.contentResolver
        val cur = Settings.Secure.getString(r, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES)
        val again = relisted(cur, service(ctx), connected) ?: return
        runCatching {
            Settings.Secure.putString(r, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES, "")
            Settings.Secure.putString(r, Settings.Secure.ENABLED_ACCESSIBILITY_SERVICES, again)
            Settings.Secure.putInt(r, Settings.Secure.ACCESSIBILITY_ENABLED, 1)
            HubService.instance?.hub?.event("key_service", "rebound the remote's key service")
        }
    }
}
