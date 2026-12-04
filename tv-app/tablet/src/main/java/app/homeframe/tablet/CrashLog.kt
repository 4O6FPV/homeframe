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
            // Whether the kiosk was in front as it died: the next start brings it back (Comeback).
            val front = runCatching { Panel.foreground }.getOrDefault(false)
            runCatching { record(app, e.stackTraceToString(), now = true, front = front) }
            previous?.uncaughtException(t, e)
        }
    }

    /**
     * One more crash; [now] writes before returning (the process is dying). [front]: the
     * kiosk was in front as the process died ([takeFrontAt]); null leaves that as it was
     * (a renderer crash does not end the process).
     */
    fun record(ctx: Context, trace: String, now: Boolean = false, front: Boolean? = null) {
        val p = prefs(ctx)
        val at = System.currentTimeMillis()
        val edit = p.edit().putInt("count", p.getInt("count", 0) + 1)
            .putString("last", CrashText.trim(trace)).putLong("last_at", at)
        front?.let { edit.putLong("front_at", if (it) at else 0L) }
        if (now) edit.commit() else edit.apply()
    }

    /**
     * When the process last died of a crash with the kiosk in front (epoch ms), or 0;
     * read once: it is cleared, so one crash brings the kiosk back at most once.
     */
    fun takeFrontAt(ctx: Context): Long {
        val p = prefs(ctx)
        val at = p.getLong("front_at", 0L)
        if (at != 0L) p.edit().remove("front_at").apply()
        return at
    }

    fun count(ctx: Context): Int = prefs(ctx).getInt("count", 0)
    fun last(ctx: Context): String = prefs(ctx).getString("last", "").orEmpty()
}
