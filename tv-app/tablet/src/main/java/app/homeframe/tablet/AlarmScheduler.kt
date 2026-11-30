package app.homeframe.tablet

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.util.Log

/**
 * Keeps AlarmManager in step with the served rings ([AlarmPlan] decides, this carries
 * it out). Each ring is an alarm clock (setAlarmClock): exact, delivered through doze,
 * and shown as the system's alarm icon, so the tablet itself says an alarm is set.
 * State lives in [Prefs], because the receiver and the service may run in a fresh process.
 */
object AlarmScheduler {
    private const val TAG = "HfAlarm"

    /** The served block on a config or heartbeat reply; only a change touches AlarmManager. */
    @Synchronized
    fun served(ctx: Context, cfg: AlarmsConfig) {
        Prefs.init(ctx)
        // Every reply, not only a change: a sound that failed to download is tried again.
        SoundCache.keep(ctx, cfg.upcoming)
        if (AlarmsConfig.parse(Prefs.alarms) == cfg) return
        Prefs.alarms = cfg.toJson().toString()
        sync(ctx)
    }

    /** The rings last served, for the agent's config before the server has answered. */
    fun stored(ctx: Context): AlarmsConfig? {
        Prefs.init(ctx)
        return AlarmsConfig.parse(Prefs.alarms)
    }

    /**
     * Sets what is wanted and cancels what is not. [everything] after a boot, an update or
     * a fresh start of the agent: AlarmManager may have forgotten our alarms (a reboot or
     * a force-stop clears them), and setting one again is harmless.
     */
    @Synchronized
    fun sync(ctx: Context, everything: Boolean = false) {
        Prefs.init(ctx)
        val now = System.currentTimeMillis()
        val fired = AlarmPlan.pruneFired(Prefs.alarmsFired, now)
        val snoozes = AlarmPlan.pruneSnoozes(AlarmRing.parseList(Prefs.alarmSnoozes), fired, now)
        val server = AlarmsConfig.parse(Prefs.alarms)?.upcoming.orEmpty()
        val wanted = AlarmPlan.wanted(server, snoozes, fired, now)
        val diff = AlarmPlan.diff(AlarmRing.parseList(Prefs.alarmsScheduled), wanted, everything)
        val am = ctx.getSystemService(AlarmManager::class.java) ?: return
        diff.cancel.forEach { key -> cancel(ctx, am, key) }
        diff.schedule.forEach { set(ctx, am, it) }
        Prefs.alarmsFired = fired
        Prefs.alarmSnoozes = AlarmRing.listToJson(snoozes)
        Prefs.alarmsScheduled = AlarmRing.listToJson(wanted)
        if (diff.schedule.isNotEmpty() || diff.cancel.isNotEmpty()) {
            Log.i(TAG, "alarms: ${wanted.size} set (${diff.schedule.size} new, ${diff.cancel.size} cancelled)")
        }
    }

    /** A ring went off: it must not be set again from a list that still names it. */
    @Synchronized
    fun fired(ctx: Context, ring: AlarmRing) {
        Prefs.init(ctx)
        Prefs.alarmsFired = Prefs.alarmsFired + ring.key
        sync(ctx)
    }

    /** Snooze pressed here: ring again in snooze_minutes whatever the server hears. */
    @Synchronized
    fun snooze(ctx: Context, ring: AlarmRing) {
        Prefs.init(ctx)
        val again = AlarmPlan.snoozed(ring, System.currentTimeMillis())
        Prefs.alarmSnoozes = AlarmRing.listToJson(AlarmRing.parseList(Prefs.alarmSnoozes) + again)
        sync(ctx)
    }

    private fun set(ctx: Context, am: AlarmManager, ring: AlarmRing) {
        val op = operation(ctx, ring.key, ring, PendingIntent.FLAG_UPDATE_CURRENT) ?: return
        try {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S && !am.canScheduleExactAlarms()) {
                // Only on Android 12/12L with SCHEDULE_EXACT_ALARM revoked (USE_EXACT_ALARM
                // covers 13 and later): late is better than never.
                Log.w(TAG, "exact alarms not allowed; setting an inexact one")
                am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, ring.at, op)
            } else {
                am.setAlarmClock(AlarmManager.AlarmClockInfo(ring.at, showIntent(ctx)), op)
            }
        } catch (e: SecurityException) {
            Log.w(TAG, "alarm not set (${e.javaClass.simpleName})")
        }
    }

    private fun cancel(ctx: Context, am: AlarmManager, key: String) {
        val op = operation(ctx, key, null, PendingIntent.FLAG_NO_CREATE) ?: return
        am.cancel(op)
        op.cancel()
    }

    /**
     * The broadcast for one ring. Its data URI carries the ring's key, which is what makes
     * two rings two PendingIntents (extras do not count); the ring itself rides as an extra.
     */
    private fun operation(ctx: Context, key: String, ring: AlarmRing?, flag: Int): PendingIntent? {
        val intent = Intent(ctx, AlarmReceiver::class.java)
            .setAction(AlarmReceiver.ACTION_RING)
            .setData(Uri.Builder().scheme("homeframe-alarm").authority("ring").appendPath(key).build())
        ring?.let { intent.putExtra(AlarmReceiver.EXTRA_RING, it.toJson().toString()) }
        return PendingIntent.getBroadcast(ctx, 0, intent, flag or PendingIntent.FLAG_IMMUTABLE)
    }

    /** Where the system's alarm icon leads: the panel. */
    private fun showIntent(ctx: Context): PendingIntent =
        PendingIntent.getActivity(
            ctx, 0, Intent(ctx, KioskActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE,
        )
}
