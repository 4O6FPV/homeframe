package app.homeframe.tv

/**
 * How long the TV waits between tries at the hub or Home Assistant, and how long
 * either may be gone before the home screen says so.
 *
 * It doubled to a minute with no jitter: a server restart (every deploy, ~15 s)
 * left the TVs reconnecting up to 30 s after it answered, and a Home Assistant
 * restart (~90 s) up to a minute; and every TV in the house retried in the same
 * second. Capped at [MAX_MS] with up to 30% jitter, the way the wall panels do
 * (frontend core/connection.js). And the amber "offline" lines waited for nothing:
 * every deploy flashed "TV hub offline" on every TV for the seconds it took
 * (resilience drill 2026-11-30). They now wait [OFFLINE_GRACE_MS].
 */
object Reconnect {
    const val INITIAL_MS = 2_000L
    const val MAX_MS = 15_000L
    const val OFFLINE_GRACE_MS = 15_000L

    /** The wait after [current], doubled and capped. */
    fun next(current: Long): Long = (current * 2).coerceIn(INITIAL_MS / 4, MAX_MS)

    /** [ms] plus up to 30% of it, from [random] in [0, 1). */
    fun jittered(ms: Long, random: Double = Math.random()): Long = ms + (ms * 0.3 * random.coerceIn(0.0, 1.0)).toLong()
}
