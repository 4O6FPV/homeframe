package app.homeframe.tv

import android.app.ActivityManager
import android.content.Context
import android.os.Build
import kotlinx.serialization.json.JsonObjectBuilder
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * The app's restarts as the heartbeat carries them (#213), in the tablet app's shape
 * (tablet Logic.kt `RestartKind`, backend models/panel.py `RESTART_KINDS`): `restarts`, a
 * running total since the app was installed, and `last_restart`, the last one's reason and
 * time. [Watchdog] only knows the crashes of the last ten minutes; a TV whose app is
 * stopped and started again every night looks fine without these.
 */
data class Restarts(val app: Int, val lastReason: String = "", val lastAt: Long = 0) {
    /** The heartbeat's keys (backend tv/tv_api.py). Nothing counted yet: nothing said. */
    fun putInto(json: JsonObjectBuilder) {
        if (app <= 0) return
        json.put("restarts", buildJsonObject { put(APP, app) })
        if (lastAt > 0) json.put("last_restart", buildJsonObject {
            put("kind", APP)
            put("reason", lastReason.take(MAX_REASON))
            put("at", lastAt)
        })
    }

    companion object {
        /** The one kind a TV has: the app's process starting again. */
        const val APP = "app"
        /** A restart's reason as the report carries it. */
        const val MAX_REASON = 200

        /**
         * ApplicationExitInfo.REASON_* (stable ints, API 30 and later) as words: why the
         * process before this one ended. The tablet app's words (RestartKind.exitReason).
         */
        fun exitReason(code: Int): String = when (code) {
            1 -> "exited"
            2 -> "signaled"
            3 -> "low memory"
            4 -> "crash"
            5 -> "native crash"
            6 -> "not responding"
            7 -> "failed to start"
            8 -> "permission changed"
            9 -> "too many resources"
            10 -> "stopped by the user"
            11 -> "stopped by the user"
            12 -> "a dependency died"
            13 -> "killed by the system"
            14 -> "frozen by the system"
            15 -> "package state changed"
            16 -> "updated"
            else -> "unknown"
        }

        /** The reason of a start: why the process before it ended, with what Android added. */
        fun reason(code: Int?, said: String?): String {
            if (code == null) return "first start"
            val why = exitReason(code)
            val more = said?.trim()?.takeIf { it.isNotEmpty() }
            return (if (more != null) "after $why: $more" else "after $why").take(MAX_REASON)
        }
    }
}

/**
 * The restarts, counted as they happen and kept in their own preferences, which survive the
 * process (the tablet app's RestartLog). One per process: [processStarted] is called from
 * the application's onCreate.
 */
object RestartLog {
    @Volatile private var processCounted = false

    private fun prefs(ctx: Context) = ctx.getSharedPreferences("restarts", Context.MODE_PRIVATE)

    /**
     * The app is about to end its own process because it was asked to (the Restart command):
     * the next start says so ("after asked") rather than "after signaled", which the server
     * would count as the app failing (#217). Written before the process dies.
     */
    fun asked(ctx: Context) {
        runCatching { prefs(ctx).edit().putBoolean(ASKED, true).commit() }
    }

    @Synchronized
    fun processStarted(ctx: Context) {
        if (processCounted) return
        processCounted = true
        runCatching {
            val p = prefs(ctx)
            val wasAsked = p.getBoolean(ASKED, false)
            p.edit()
                .putInt(Restarts.APP, p.getInt(Restarts.APP, 0) + 1)
                .putString(LAST_REASON, if (wasAsked) "after asked: restart" else lastExit(ctx))
                .putBoolean(ASKED, false)
                .putLong(LAST_AT, System.currentTimeMillis() / 1000)
                .apply()
        }
    }

    private fun lastExit(ctx: Context): String = runCatching {
        // Android keeps exit records from 11 (API 30); before that a start is just a start.
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.R) return@runCatching "started"
        val info = ctx.getSystemService(ActivityManager::class.java)
            ?.getHistoricalProcessExitReasons(ctx.packageName, 0, 1)?.firstOrNull()
        Restarts.reason(info?.reason, info?.description)
    }.getOrDefault("started")

    fun read(ctx: Context): Restarts {
        val p = prefs(ctx)
        return Restarts(p.getInt(Restarts.APP, 0), p.getString(LAST_REASON, "").orEmpty(), p.getLong(LAST_AT, 0))
    }

    private const val ASKED = "asked"
    private const val LAST_REASON = "last_reason"
    private const val LAST_AT = "last_at"
}
