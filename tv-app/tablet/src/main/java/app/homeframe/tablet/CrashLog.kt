package app.homeframe.tablet

import android.content.Context

/**
 * The app's crashes, written down as they happen (synchronously: the process is about to
 * die) so the next heartbeat can tell the server: a running total since the app was
 * installed and the last stack trace. The server keeps them for a problem report and says
 * them in Activity (backend system/crashes.py). A WebView renderer that crashed counts too:
 * the kiosk recovers from it, but it is still a crash.
 */
object CrashLog {
    @Volatile private var installed = false
    private fun prefs(ctx: Context) = ctx.getSharedPreferences("crashes", Context.MODE_PRIVATE)

    fun install(ctx: Context) {
        if (installed) return
        installed = true
        val app = ctx.applicationContext
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { t, e ->
            runCatching { record(app, e.stackTraceToString(), now = true) }
            previous?.uncaughtException(t, e)
        }
    }

    /** One more crash; [now] writes before returning (the process is dying). */
    fun record(ctx: Context, trace: String, now: Boolean = false) {
        val p = prefs(ctx)
        val edit = p.edit().putInt("count", p.getInt("count", 0) + 1)
            .putString("last", CrashText.trim(trace)).putLong("last_at", System.currentTimeMillis())
        if (now) edit.commit() else edit.apply()
    }

    fun count(ctx: Context): Int = prefs(ctx).getInt("count", 0)
    fun last(ctx: Context): String = prefs(ctx).getString("last", "").orEmpty()
}
