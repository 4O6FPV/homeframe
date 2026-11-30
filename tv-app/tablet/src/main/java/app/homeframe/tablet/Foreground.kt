package app.homeframe.tablet

import android.app.usage.UsageEvents
import android.app.usage.UsageStatsManager
import android.content.Context

/**
 * Which app is in front, from usage events (the server grants usage access over adb at
 * install, appops GET_USAGE_STATS). The watchdog asks so it never covers a system prompt.
 * `null` without the grant: the watchdog then behaves as it always did.
 */
object Foreground {
    data class App(val packageName: String)

    private const val LOOKBACK_MS = 6L * 60 * 60 * 1000

    fun app(ctx: Context): App? = runCatching {
        val usm = ctx.getSystemService(UsageStatsManager::class.java) ?: return null
        val now = System.currentTimeMillis()
        val events = usm.queryEvents(now - LOOKBACK_MS, now)
        val event = UsageEvents.Event()
        var last: String? = null
        while (events.hasNextEvent()) {
            events.getNextEvent(event)
            if (event.eventType == UsageEvents.Event.ACTIVITY_RESUMED) last = event.packageName
        }
        last?.let { App(it) }
    }.getOrNull()
}
