package app.homeframe.tv

import android.app.ActivityManager
import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.content.Context
import android.os.Build

/**
 * Homeframe is the launcher, so when its process dies with Homeframe on screen (a crash, a
 * force-stop, an update) Android shows whatever app is next in the stack, not Home: YouTube
 * sat on the screen during a rollout (2026-11-27). On the next start this puts Home back, but
 * only when Homeframe (or nothing, or a stock launcher) was in front when the process died and
 * nobody has opened another app since: someone who chose an app is never pulled out of it.
 *
 * When the process died comes from Android's own exit record; what was in front then, and what
 * came after, from usage events (GET_USAGE_STATS is granted at install, see TvActivity).
 */
object Comeback {
    /** An app coming to the front. */
    data class Resumed(val pkg: String, val at: Long)

    /** Android brings the next app forward itself within moments of the death; anything resumed
     *  later than this after it was somebody's choice. */
    const val SETTLE_MS = 5_000L
    /** A start this long after the death is not a restart of what was on screen. */
    const val STALE_MS = 10 * 60_000L

    private val STOCK_HOMES = setOf("com.google.android.apps.tv.launcherx", "com.google.android.tvlauncher", "com.google.android.leanbacklauncher")
    /** System surfaces that come and go over any app; they say nothing about what was chosen. */
    private val PASSING = setOf("com.android.systemui", "android")

    fun shouldReturnHome(own: String, diedAt: Long?, now: Long, events: List<Resumed>, ownInFront: Boolean, safeMode: Boolean): Boolean {
        if (ownInFront || safeMode || diedAt == null || now - diedAt !in 0..STALE_MS) return false
        val apps = events.filter { it.pkg !in PASSING }
        val before = apps.lastOrNull { it.at <= diedAt }?.pkg
        if (before != null && before != own && before !in STOCK_HOMES) return false
        // after the death: only what Android surfaced by itself, or Homeframe again
        return apps.none { it.at > diedAt + SETTLE_MS && it.pkg != own }
    }

    /** At the hub service's start (a restart after a crash, a sticky restart, an update). */
    fun check(ctx: Context) {
        // Exit records arrived in Android 11 (API 30): before that there is no "when it died".
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return
        runCatching {
            val am = ctx.getSystemService(ActivityManager::class.java)
            // the newest exit record before this process: when the last one died
            val diedAt = am.getHistoricalProcessExitReasons(ctx.packageName, 0, 1).firstOrNull()?.timestamp
            val now = System.currentTimeMillis()
            val usm = ctx.getSystemService(Context.USAGE_STATS_SERVICE) as UsageStatsManager
            // ends a year ahead for the boxes with a future-stamped interval (see TvActivity)
            val q = usm.queryEvents(now - 6 * 3600_000L, now + 366 * 24 * 3600_000L)
            val e = UsageEvents.Event()
            val events = mutableListOf<Resumed>()
            while (q.hasNextEvent()) {
                q.getNextEvent(e)
                if (e.eventType == UsageEvents.Event.ACTIVITY_RESUMED) events += Resumed(e.packageName, e.timeStamp)
            }
            val ownInFront = Repo.homeVisible.value || events.lastOrNull { it.pkg !in PASSING }?.pkg == ctx.packageName
            if (shouldReturnHome(ctx.packageName, diedAt, now, events, ownInFront, Watchdog.safeMode(ctx))) {
                HubService.instance?.hub?.event("comeback", "home again after a restart")
                ctx.startActivity(HomeActivity.open(ctx))
            }
        }
    }
}
