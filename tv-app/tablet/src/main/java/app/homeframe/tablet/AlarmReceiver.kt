package app.homeframe.tablet

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.util.Log

/**
 * An alarm's time came (or a Snooze/Dismiss on the ring's notification). The page gets
 * [AlarmPolicy.PAGE_GRACE_MS] to ring it; then we ask the page, and ring natively unless
 * it says it is ringing this alarm. The wait runs inside the broadcast (goAsync, under a
 * wake lock), well inside the minute a background broadcast may take.
 */
class AlarmReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val ctx = context.applicationContext
        Prefs.init(ctx)
        when (intent.action) {
            ACTION_RING -> ring(ctx, intent)
            ACTION_SNOOZE -> AlarmRinging.snooze(ctx)
            ACTION_DISMISS -> AlarmRinging.dismiss(ctx)
        }
    }

    private fun ring(ctx: Context, intent: Intent) {
        val ring = AlarmRing.parse(intent.getStringExtra(EXTRA_RING)) ?: return
        AlarmScheduler.fired(ctx, ring)
        val now = System.currentTimeMillis()
        if (AlarmPolicy.tooLate(ring.at, now)) {
            Log.i(TAG, "alarm delivered too late to ring; skipped")
            return
        }
        val pending = goAsync()
        val wake = ctx.getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "homeframe:alarm-wait")
        wake.acquire(AlarmPolicy.PAGE_GRACE_MS + AlarmPolicy.ASK_TIMEOUT_MS + 10_000)
        Handler(Looper.getMainLooper()).postDelayed({
            AlarmPage.ask { answer ->
                try {
                    if (AlarmPolicy.nativeShouldRing(ring.id, answer)) {
                        Log.i(TAG, "page is not ringing the alarm; ringing natively")
                        AlarmRinging.start(ctx, ring)
                    } else {
                        Log.i(TAG, "page is ringing the alarm")
                    }
                } finally {
                    if (wake.isHeld) wake.release()
                    pending.finish()
                }
            }
        }, AlarmPolicy.askDelay(ring.at, now))
    }

    companion object {
        private const val TAG = "HfAlarm"
        const val ACTION_RING = "app.homeframe.tablet.ALARM_RING"
        const val ACTION_SNOOZE = "app.homeframe.tablet.ALARM_SNOOZE"
        const val ACTION_DISMISS = "app.homeframe.tablet.ALARM_DISMISS"
        const val EXTRA_RING = "ring"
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
