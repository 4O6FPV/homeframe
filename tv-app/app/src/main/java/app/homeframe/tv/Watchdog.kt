package app.homeframe.tv

import android.content.Context

/**
 * Crash safety for a home screen. Every crash is written down (synchronously, the process is
 * about to die); three within 10 minutes puts Homeframe in safe mode for 10 minutes: the Home
 * button opens the TV's own launcher instead of crash-looping. The hub sees the count and the
 * last stack trace in the heartbeat.
 */
object Watchdog {
    private const val WINDOW = 10 * 60_000L
    private const val LIMIT = 3
    private fun prefs(ctx: Context) = ctx.getSharedPreferences("watchdog", Context.MODE_PRIVATE)

    fun install(ctx: Context) {
        val app = ctx.applicationContext
        val previous = Thread.getDefaultUncaughtExceptionHandler()
        Thread.setDefaultUncaughtExceptionHandler { t, e ->
            runCatching {
                val now = System.currentTimeMillis()
                val times = (crashTimes(app) + now).filter { now - it < WINDOW }
                prefs(app).edit().putString("times", times.joinToString(","))
                    .putString("last", e.stackTraceToString().take(3000)).putLong("last_at", now).commit()
            }
            previous?.uncaughtException(t, e)
        }
    }

    fun crashTimes(ctx: Context): List<Long> =
        prefs(ctx).getString("times", "").orEmpty().split(',').mapNotNull { it.toLongOrNull() }

    fun recentCrashes(ctx: Context): Int { val now = System.currentTimeMillis(); return crashTimes(ctx).count { now - it < WINDOW } }
    fun safeMode(ctx: Context) = recentCrashes(ctx) >= LIMIT
    fun lastCrash(ctx: Context): String = prefs(ctx).getString("last", "").orEmpty()
    fun reset(ctx: Context) = prefs(ctx).edit().remove("times").apply()
}
