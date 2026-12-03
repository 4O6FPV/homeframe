package app.homeframe.tablet

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.os.SystemClock
import android.util.Log
import kotlinx.coroutines.launch
import java.util.concurrent.atomic.AtomicReference

/**
 * An alarm's time came (or a Snooze/Dismiss on the ring's notification). [AlarmDue]
 * decides who rings it: the page, or the tablet itself. Without exact alarms the
 * window before the ring arrives first ([ACTION_EARLY]) and [AlarmWait] waits for the
 * minute in the app.
 */
class AlarmReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val ctx = context.applicationContext
        Prefs.init(ctx)
        when (intent.action) {
            ACTION_RING -> AlarmRing.parse(intent.getStringExtra(EXTRA_RING))?.let { AlarmDue.due(ctx, it, goAsync()) }
            ACTION_EARLY -> AlarmRing.parse(intent.getStringExtra(EXTRA_RING))?.let { ring ->
                val wait = AlarmTiming.waitMs(ring.at, System.currentTimeMillis())
                if (wait == 0L) AlarmDue.due(ctx, ring, goAsync()) else AlarmWait.hold(ctx, ring, wait)
            }
            ACTION_SNOOZE -> AlarmRinging.snooze(ctx)
            ACTION_DISMISS -> AlarmRinging.dismiss(ctx)
        }
    }

    companion object {
        const val ACTION_RING = "app.homeframe.tablet.ALARM_RING"
        /** The window before a ring, when exact alarms are not allowed ([AlarmTiming]). */
        const val ACTION_EARLY = "app.homeframe.tablet.ALARM_EARLY"
        const val ACTION_SNOOZE = "app.homeframe.tablet.ALARM_SNOOZE"
        const val ACTION_DISMISS = "app.homeframe.tablet.ALARM_DISMISS"
        const val EXTRA_RING = "ring"
    }
}

/**
 * A ring that is due: the page rings it if it can, else the tablet does. From the
 * alarm time the page is asked every second ([AlarmPolicy.who]); with the server away
 * (no recent heartbeat, or no answer to a probe now) the tablet rings at once, since the
 * page only rings what the server says rings. When the page has it, the glass is
 * still woken for it: the page rings behind a sleeping screen otherwise (#86).
 * Main thread.
 */
object AlarmDue {
    private const val TAG = "HfAlarm"
    private val main = Handler(Looper.getMainLooper())

    /** [pending] is the broadcast's, finished once decided; null when the app waited for the minute itself. */
    fun due(ctx: Context, ring: AlarmRing, pending: BroadcastReceiver.PendingResult?) {
        if (!AlarmScheduler.fired(ctx, ring)) {
            Log.i(TAG, "alarm already rung by its other alarm; skipped")
            pending?.finish()
            return
        }
        if (AlarmPolicy.tooLate(ring.at, System.currentTimeMillis())) {
            Log.i(TAG, "alarm delivered too late to ring; skipped")
            pending?.finish()
            return
        }
        val wake = ctx.getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "homeframe:alarm-due")
        wake.acquire(AlarmPolicy.PAGE_GRACE_MS + AlarmPolicy.ASK_TIMEOUT_MS + 10_000)
        val started = SystemClock.elapsedRealtime()
        val recentlyUp = ServerReach.recentlyUp()
        // Is the server there now? Only worth asking when it was a moment ago.
        val probe = AtomicReference<Boolean?>(null)
        if (recentlyUp) AlarmActions.scope.launch { probe.set(AlarmActions.client().fetchConfig() != null) }

        fun finish() {
            if (wake.isHeld) wake.release()
            pending?.finish()
        }

        fun step() {
            AlarmPage.ask { answer ->
                val waited = SystemClock.elapsedRealtime() - started
                val pageRings = !AlarmPolicy.nativeShouldRing(ring.id, answer)
                when (AlarmPolicy.who(pageRings, waited, recentlyUp, probe.get())) {
                    AlarmPolicy.Who.PAGE -> {
                        Log.i(TAG, "page is ringing the alarm (after ${waited} ms); waking the screen for it")
                        Panel.wakeForAlarm(ctx)
                        finish()
                    }
                    AlarmPolicy.Who.NATIVE -> {
                        val why = if (!recentlyUp || probe.get() != true) "server away" else "page silent"
                        Log.i(TAG, "page is not ringing the alarm ($why, after ${waited} ms); ringing natively")
                        AlarmRinging.start(ctx, ring)
                        finish()
                    }
                    AlarmPolicy.Who.WAIT -> main.postDelayed({ step() }, AlarmPolicy.PAGE_ASK_EVERY_MS)
                }
            }
        }
        main.post { step() }
    }
}

/**
 * Without exact alarms the window before a ring arrives up to ten minutes early: the
 * app waits for the minute itself, under a wake lock so the wait is not stretched by
 * sleep. The backup alarm at the ring covers an app killed meanwhile. Main thread.
 */
object AlarmWait {
    private const val TAG = "HfAlarm"
    private val main = Handler(Looper.getMainLooper())
    private val waiting = mutableSetOf<String>()

    fun hold(ctx: Context, ring: AlarmRing, waitMs: Long) {
        main.post {
            if (!waiting.add(ring.key)) return@post
            val wake = ctx.getSystemService(PowerManager::class.java)
                .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "homeframe:alarm-wait")
            wake.acquire(waitMs + 60_000)
            Log.i(TAG, "alarm window came ${waitMs / 1000} s early; waiting for the minute")
            main.postDelayed({
                waiting.remove(ring.key)
                if (wake.isHeld) wake.release()
                // Taken out meanwhile (deleted, moved, answered on another screen): not rung.
                if (AlarmScheduler.isSet(ctx, ring)) AlarmDue.due(ctx, ring, null)
                else Log.i(TAG, "alarm taken out while waiting; not rung")
            }, waitMs)
        }
    }
}

/** Asks the kiosk's page which alarms it is ringing. On the main thread; null when there is no answer. */
object AlarmPage {
    private val main = Handler(Looper.getMainLooper())

    fun ask(done: (String?) -> Unit) {
        val host = Panel.host ?: return done(null)
        var answered = false
        val timeout = Runnable { if (!answered) { answered = true; done(null) } }
        main.postDelayed(timeout, AlarmPolicy.ASK_TIMEOUT_MS)
        host.alarmRinging { v ->
            if (!answered) {
                answered = true
                main.removeCallbacks(timeout)
                done(v)
            }
        }
    }
}
