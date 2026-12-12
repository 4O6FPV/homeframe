package app.homeframe.tablet

import android.app.ActivityManager
import android.content.Context
import android.os.Build

/**
 * The app's restarts, counted as they happen, for the heartbeat (`restarts`,
 * `last_restart`): a running total per kind since the app was installed ([RestartKind])
 * and the last one's kind, reason and time. A wall that quietly restarts its page every
 * hour looks fine at a glance; these say it does. Kept like [CrashLog]: in their own
 * preferences, which survive the process.
 */
object RestartLog {
    /** This process's start was counted (once per process, whatever starts it again). */
    @Volatile private var processCounted = false

    private fun prefs(ctx: Context) = ctx.getSharedPreferences("restarts", Context.MODE_PRIVATE)

    /** One more restart of [kind] ([RestartKind]), for [reason] (cut to what the report carries). */
    @Synchronized
    fun record(ctx: Context, kind: String, reason: String) {
        val p = prefs(ctx)
        p.edit()
            .putInt(kind, p.getInt(kind, 0) + 1)
            .putString(LAST_KIND, kind)
            .putString(LAST_REASON, reason.take(RestartKind.MAX_REASON))
            .putLong(LAST_AT, System.currentTimeMillis() / 1000)
            .apply()
    }

    /**
     * The process started: counted once per process (the agent service may be made again
     * within one). The reason is why the process before it ended, as Android kept it
     * (ApplicationExitInfo): a crash, low memory, an update, a force stop.
     */
    @Synchronized
    fun processStarted(ctx: Context) {
        if (processCounted) return
        processCounted = true
        val app = ctx.applicationContext
        record(app, RestartKind.APP, lastExit(app))
    }

    private fun lastExit(ctx: Context): String = runCatching {
        // Android keeps exit records from 11 (API 30); before that a start is just a start.
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return@runCatching "started"
        val am = ctx.getSystemService(ActivityManager::class.java)
        val info = am?.getHistoricalProcessExitReasons(ctx.packageName, 0, 1)?.firstOrNull()
            ?: return@runCatching "first start"
        val why = RestartKind.exitReason(info.reason)
        val said = info.description?.takeIf { it.isNotBlank() }
        if (said != null) "after $why: $said" else "after $why"
    }.getOrDefault("started")

    /** The running totals, only kinds that happened. */
    fun counts(ctx: Context): Map<String, Int> {
        val p = prefs(ctx)
        return RestartKind.ALL.associateWith { p.getInt(it, 0) }.filterValues { it > 0 }
    }

    fun last(ctx: Context): LastRestart? {
        val p = prefs(ctx)
        val kind = p.getString(LAST_KIND, null) ?: return null
        val at = p.getLong(LAST_AT, 0)
        if (at <= 0) return null
        return LastRestart(kind, p.getString(LAST_REASON, "").orEmpty(), at)
    }

    /** When the kiosk was brought back after a crash ([Comeback]), within the last hour. */
    fun comebacks(ctx: Context, nowMs: Long): List<Long> =
        prefs(ctx).getString(COMEBACKS, "").orEmpty().split(',')
            .mapNotNull { it.toLongOrNull() }.filter { nowMs - it in 0 until Comeback.HOUR_MS }

    @Synchronized
    fun cameBack(ctx: Context, nowMs: Long) {
        val kept = comebacks(ctx, nowMs) + nowMs
        prefs(ctx).edit().putString(COMEBACKS, kept.joinToString(",")).apply()
    }

    private const val LAST_KIND = "last_kind"
    private const val LAST_REASON = "last_reason"
    private const val LAST_AT = "last_at"
    private const val COMEBACKS = "comebacks"
}
