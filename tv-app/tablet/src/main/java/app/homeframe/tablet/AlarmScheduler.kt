package app.homeframe.tablet

import android.app.AlarmManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.util.Log

/**
 * Keeps AlarmManager in step with the served rings and, past what those cover, the
 * rings worked out from the alarms' rules ([AlarmPlan] and [AlarmRules] decide, this
 * carries it out). Each ring is an alarm clock (setAlarmClock): exact, delivered through doze,
 * and shown as the system's alarm icon, so the tablet itself says an alarm is set.
 * Without exact alarms (refused "Alarms and reminders") each ring is a window that ends
 * at the ring plus a backup at it ([AlarmTiming]). State lives in [Prefs], because the
 * receiver and the service may run in a fresh process.
 */
object AlarmScheduler {
    private const val TAG = "HfAlarm"

    /**
     * With rules and nothing changed, the time of the last reply is written (and the plan
     * looked at again) only this often: the line between served rings and rule rings
     * ([AlarmRules]) need not move every heartbeat, and a tablet's storage is not written
     * twice a minute for it. Within [AlarmRules.EDGE_MS], so no ring falls between.
     */
    private const val SYNCED_EVERY_MS = 3 * 60_000L

    /** The served block on a config or heartbeat reply; only a change touches AlarmManager. */
    @Synchronized
    fun served(ctx: Context, cfg: AlarmsConfig) {
        Prefs.init(ctx)
        val now = System.currentTimeMillis()
        val changed = AlarmsConfig.parse(Prefs.alarms) != cfg
        val moved = cfg.rules != null && (changed || now - Prefs.alarmsSyncedAt !in 0..SYNCED_EVERY_MS)
        if (moved) Prefs.alarmsSyncedAt = now
        // Every reply, not only a change: a sound that failed to download is tried again.
        // The rules' rings too, so a tablet that goes offline has their sounds already.
        SoundCache.keep(ctx, AlarmRules.expected(cfg, Prefs.alarmsSyncedAt, now))
        if (changed) Prefs.alarms = cfg.toJson().toString()
        if (changed || moved) sync(ctx)
    }

    /** The rings last served, for the agent's config before the server has answered. */
    fun stored(ctx: Context): AlarmsConfig? {
        Prefs.init(ctx)
        return AlarmsConfig.parse(Prefs.alarms)
    }

    /**
     * The rings set in AlarmManager right now (served, still due, and snoozes), for the
     * offline face's next alarm ([OfflineFace]): these ring whether the server answers or not.
     */
    @Synchronized
    fun scheduled(ctx: Context): List<AlarmRing> {
        Prefs.init(ctx)
        return AlarmRing.parseList(Prefs.alarmsScheduled)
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
        val pageSnoozes = AlarmPlan.pruneSnoozes(AlarmRing.parseList(Prefs.alarmPageSnoozes), fired, now)
        val served = AlarmsConfig.parse(Prefs.alarms)
        val scheduled = AlarmRing.parseList(Prefs.alarmsScheduled)
        // The server's rings as far as its list reaches, then the alarms' rules (#151):
        // every ring that goes off, every boot and every clock change comes through here,
        // so an offline tablet always has its next rings set.
        val server = AlarmRules.expected(served, Prefs.alarmsSyncedAt, now) +
            AlarmPlan.stillDue(scheduled, served?.ringing, fired, now)
        val wanted = AlarmPlan.wanted(server, snoozes + pageSnoozes, fired, now)
        val diff = AlarmPlan.diff(scheduled, wanted, everything)
        val am = ctx.getSystemService(AlarmManager::class.java) ?: return
        diff.cancel.forEach { key -> cancel(ctx, am, key) }
        diff.schedule.forEach { set(ctx, am, it) }
        // Only what changed: with rules this runs every few minutes, mostly to find nothing new.
        if (Prefs.alarmsFired != fired) Prefs.alarmsFired = fired
        AlarmRing.listToJson(snoozes).let { if (Prefs.alarmSnoozes != it) Prefs.alarmSnoozes = it }
        AlarmRing.listToJson(pageSnoozes).let { if (Prefs.alarmPageSnoozes != it) Prefs.alarmPageSnoozes = it }
        AlarmRing.listToJson(wanted).let { if (Prefs.alarmsScheduled != it) Prefs.alarmsScheduled = it }
        if (diff.schedule.isNotEmpty() || diff.cancel.isNotEmpty()) {
            Log.i(TAG, "alarms: ${wanted.size} set (${diff.schedule.size} new, ${diff.cancel.size} cancelled)")
        }
    }

    /**
     * Someone's personal app now (#90): a wall's alarms are not a phone's. Every ring set
     * here is canceled and the served list forgotten; as a room's screen again, the
     * server serves them back.
     */
    @Synchronized
    fun clear(ctx: Context) {
        Prefs.init(ctx)
        val am = ctx.getSystemService(AlarmManager::class.java) ?: return
        AlarmRing.parseList(Prefs.alarmsScheduled).forEach { cancel(ctx, am, it.key) }
        Prefs.alarms = ""
        Prefs.alarmsScheduled = ""
        Prefs.alarmsSyncedAt = 0
    }

    /**
     * A ring went off: it must not be set again from a list that still names it. False
     * when it had already gone off: without exact alarms a ring has two alarms (the
     * window before it and the backup at it), and only the first may ring it.
     */
    @Synchronized
    fun fired(ctx: Context, ring: AlarmRing): Boolean {
        Prefs.init(ctx)
        if (ring.key in Prefs.alarmsFired) return false
        Prefs.alarmsFired = Prefs.alarmsFired + ring.key
        sync(ctx)
        return true
    }

    /**
     * The page's offline snoozes ([AlarmPolicy.pageSnoozes]), read every heartbeat: set as
     * our own, and taken out again when the page drops one (sent to the server, or
     * dismissed after all). Only a change touches AlarmManager.
     */
    @Synchronized
    fun pageSnoozes(ctx: Context, rings: List<AlarmRing>) {
        Prefs.init(ctx)
        if (AlarmRing.parseList(Prefs.alarmPageSnoozes) == rings) return
        Prefs.alarmPageSnoozes = AlarmRing.listToJson(rings)
        Log.i(TAG, "the page holds ${rings.size} snooze(s) the server has not heard of")
        sync(ctx)
    }

    /** Whether this ring is still among those set (not deleted, moved or already rung meanwhile). */
    @Synchronized
    fun isSet(ctx: Context, ring: AlarmRing): Boolean {
        Prefs.init(ctx)
        return AlarmRing.parseList(Prefs.alarmsScheduled).any { it.key == ring.key }
    }

    /** Snooze pressed here: ring again in snooze_minutes whatever the server hears. */
    @Synchronized
    fun snooze(ctx: Context, ring: AlarmRing) {
        Prefs.init(ctx)
        val again = AlarmPlan.snoozed(ring, System.currentTimeMillis())
        Prefs.alarmSnoozes = AlarmRing.listToJson(AlarmRing.parseList(Prefs.alarmSnoozes) + again)
        sync(ctx)
    }

    /**
     * Whether this tablet may set exact alarms. The direct build holds USE_EXACT_ALARM
     * (Android 13 and later, never revoked); the Play build asks for "Alarms and
     * reminders", which Android 14 and later leave off until the user allows it.
     */
    fun exactAllowed(ctx: Context): Boolean {
        val am = ctx.getSystemService(AlarmManager::class.java) ?: return false
        return Build.VERSION.SDK_INT < Build.VERSION_CODES.S || am.canScheduleExactAlarms()
    }

    private fun set(ctx: Context, am: AlarmManager, ring: AlarmRing) {
        val op = operation(ctx, ring.key, ring, PendingIntent.FLAG_UPDATE_CURRENT, early = false) ?: return
        try {
            if (exactAllowed(ctx)) {
                operation(ctx, ring.key, null, PendingIntent.FLAG_NO_CREATE, early = true)?.let { am.cancel(it); it.cancel() }
                am.setAlarmClock(AlarmManager.AlarmClockInfo(ring.at, showIntent(ctx)), op)
            } else {
                // Inexact alarms come minutes late (#86): wake in the ten minutes before the
                // ring and wait for the minute in the app (AlarmWait), with an
                // allow-while-idle alarm at the ring in case the app is gone by then.
                Log.w(TAG, "exact alarms not allowed; ringing from a window before the time")
                val early = operation(ctx, ring.key, ring, PendingIntent.FLAG_UPDATE_CURRENT, early = true) ?: return
                val now = System.currentTimeMillis()
                am.setWindow(AlarmManager.RTC_WAKEUP, AlarmTiming.windowStart(ring.at, now), AlarmTiming.WINDOW_MS, early)
                am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, ring.at, op)
                // Sooner than the window: Android may deliver it after the ring, so the app
                // waits for the minute itself as long as it runs.
                if (ring.at - now <= AlarmTiming.WINDOW_MS) AlarmWait.hold(ctx, ring, AlarmTiming.waitMs(ring.at, now))
            }
        } catch (e: SecurityException) {
            Log.w(TAG, "alarm not set (${e.javaClass.simpleName})")
        }
    }

    private fun cancel(ctx: Context, am: AlarmManager, key: String) {
        for (early in listOf(false, true)) {
            val op = operation(ctx, key, null, PendingIntent.FLAG_NO_CREATE, early) ?: continue
            am.cancel(op)
            op.cancel()
        }
    }

    /**
     * The broadcast for one ring. Its data URI carries the ring's key, which is what makes
     * two rings two PendingIntents (extras do not count); the ring itself rides as an extra.
     * [early] is the window before the ring when exact alarms are not allowed: its own
     * PendingIntent, so it and the backup at the ring are two alarms.
     */
    private fun operation(ctx: Context, key: String, ring: AlarmRing?, flag: Int, early: Boolean): PendingIntent? {
        val intent = Intent(ctx, AlarmReceiver::class.java)
            .setAction(if (early) AlarmReceiver.ACTION_EARLY else AlarmReceiver.ACTION_RING)
            .setData(Uri.Builder().scheme("homeframe-alarm").authority(if (early) "early" else "ring").appendPath(key).build())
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
