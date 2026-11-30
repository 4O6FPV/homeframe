package app.homeframe.tablet

import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.content.Context
import android.content.Intent
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.os.PowerManager
import android.util.Log
import kotlinx.coroutines.launch

/**
 * The native ring, process-wide: the sound, the wake lock, the notification and the
 * checks on the page belong here rather than to [AlarmActivity], so the ring carries on
 * if the activity is closed or recreated, and the Snooze/Dismiss on the notification work
 * without it. Main thread only.
 */
// Only the application context is ever held here (start() takes it), which lives as long as the process.
@SuppressLint("StaticFieldLeak")
object AlarmRinging {
    private const val TAG = "HfAlarm"
    private const val CHANNEL = "alarm"
    private const val NOTIFICATION_ID = 7

    private val main = Handler(Looper.getMainLooper())
    @Volatile var current: AlarmRing? = null; private set
    val active: Boolean get() = current != null
    /** The activity: closes when nothing rings any more, shows the next ring when one waits. */
    var onChanged: (() -> Unit)? = null
    /** Rings that came while another rang, in order ([AlarmPolicy.arrive]). */
    private var waiting: List<AlarmRing> = emptyList()
    private var player: AlarmPlayer? = null
    private var wake: PowerManager.WakeLock? = null
    private var appContext: Context? = null

    /** Looks at the page every few seconds: once it rings the same alarm, it has it (network back). */
    private val poll = object : Runnable {
        override fun run() {
            val ring = current ?: return
            AlarmPage.ask { answer ->
                if (current != ring) return@ask
                if (AlarmPolicy.pageWins(ring.id, answer)) {
                    Log.i(TAG, "page took over the ring; native stops")
                    stop()
                } else {
                    main.postDelayed(this, AlarmPolicy.POLL_MS)
                }
            }
        }
    }

    /**
     * Asks the server every ten seconds whether this alarm still rings here (contract
     * v1.1): snoozed or dismissed on another panel or on the page means native stops.
     * Off the main thread for the request; the answer comes back to it.
     */
    private val serverPoll = object : Runnable {
        override fun run() {
            val ring = current ?: return
            val self = this
            AlarmActions.scope.launch {
                val cfg = AlarmActions.client().fetchConfig()
                main.post {
                    if (current != ring) return@post
                    if (AlarmPolicy.serverEnded(ring.id, cfg)) {
                        Log.i(TAG, "server says the alarm no longer rings here; native stops")
                        stop()
                    } else {
                        main.postDelayed(self, AlarmPolicy.SERVER_POLL_MS)
                    }
                }
            }
        }
    }

    /** Thirty minutes and nobody came: stop, as the server's own ring times out. */
    private val limit = Runnable {
        Log.i(TAG, "alarm rang for 30 minutes; stopping")
        stop()
    }

    fun start(ctx: Context, incoming: AlarmRing) {
        val app = ctx.applicationContext
        appContext = app
        val (ring, queue) = AlarmPolicy.arrive(current, waiting, incoming)
        waiting = queue
        if (ring != incoming) {
            Log.i(TAG, "another alarm rings; this one waits its turn")
            return
        }
        current = ring
        // A partial wake lock keeps the sound and the timers going; the activity's own
        // flags turn the screen on and keep it on while it is in front.
        wake = app.getSystemService(PowerManager::class.java)
            .newWakeLock(PowerManager.PARTIAL_WAKE_LOCK, "homeframe:alarm")
            .apply { acquire(AlarmPolicy.RING_LIMIT_MS + 60_000) }
        player = AlarmPlayer(app).also { it.start(ring) }
        main.removeCallbacks(limit)
        main.postDelayed(limit, AlarmPolicy.RING_LIMIT_MS)
        main.removeCallbacks(poll)
        main.postDelayed(poll, AlarmPolicy.POLL_MS)
        main.removeCallbacks(serverPoll)
        main.postDelayed(serverPoll, AlarmPolicy.SERVER_POLL_MS)
        notify(app, ring)
        onChanged?.invoke()
        // SYSTEM_ALERT_WINDOW lets us start the activity from the background directly; the
        // notification's full-screen intent is the second way in, for a locked screen.
        runCatching {
            app.startActivity(Intent(app, AlarmActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP))
        }.onFailure { Log.w(TAG, "alarm screen not started (${it.javaClass.simpleName})") }
    }

    fun snooze(ctx: Context) {
        val ring = current ?: return
        AlarmScheduler.snooze(ctx, ring)
        AlarmActions.send(ctx, ring.id, AlarmQueue.SNOOZE)
        stop()
    }

    fun dismiss(ctx: Context) {
        val ring = current ?: return
        AlarmActions.send(ctx, ring.id, AlarmQueue.DISMISS)
        stop()
    }

    /**
     * Ends this ring here, then rings the next one waiting, if any. The server's own state
     * is left to the presses (or its time-out).
     */
    fun stop() {
        main.removeCallbacks(poll)
        main.removeCallbacks(serverPoll)
        main.removeCallbacks(limit)
        stopSound()
        current = null
        val (next, rest) = AlarmPolicy.next(waiting, System.currentTimeMillis())
        waiting = rest
        val app = appContext
        if (next != null && app != null) {
            start(app, next)
        } else {
            app?.getSystemService(NotificationManager::class.java)?.cancel(NOTIFICATION_ID)
            onChanged?.invoke()
        }
    }

    private fun stopSound() {
        player?.stop()
        player = null
        wake?.let { if (it.isHeld) it.release() }
        wake = null
    }

    /**
     * The alarm notification. Android 14 and later want a full-screen intent for an alarm
     * over a locked screen, and grant it only while canUseFullScreenIntent() says so;
     * without it the notification is a heads-up and the direct start does the work.
     */
    private fun notify(ctx: Context, ring: AlarmRing) {
        val nm = ctx.getSystemService(NotificationManager::class.java) ?: return
        nm.createNotificationChannel(
            NotificationChannel(CHANNEL, "Alarms", NotificationManager.IMPORTANCE_HIGH).apply {
                // The player makes the sound, rising; the channel's own would be a second, flat one.
                setSound(null, null)
                enableVibration(false)
            },
        )
        val screen = PendingIntent.getActivity(
            ctx, 0, Intent(ctx, AlarmActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val b = Notification.Builder(ctx, CHANNEL)
            .setSmallIcon(R.drawable.ic_notification)
            .setContentTitle(ring.label.ifBlank { ctx.getString(R.string.alarm_title) })
            .setCategory(Notification.CATEGORY_ALARM)
            .setOngoing(true)
            .setContentIntent(screen)
            .addAction(Notification.Action.Builder(null, ctx.getString(R.string.alarm_snooze_short), action(ctx, AlarmReceiver.ACTION_SNOOZE)).build())
            .addAction(Notification.Action.Builder(null, ctx.getString(R.string.alarm_dismiss), action(ctx, AlarmReceiver.ACTION_DISMISS)).build())
        val fullScreenAllowed = Build.VERSION.SDK_INT < Build.VERSION_CODES.UPSIDE_DOWN_CAKE || nm.canUseFullScreenIntent()
        if (fullScreenAllowed) b.setFullScreenIntent(screen, true) else Log.w(TAG, "full-screen intent not allowed; relying on the direct start")
        runCatching { nm.notify(NOTIFICATION_ID, b.build()) }
    }

    private fun action(ctx: Context, what: String): PendingIntent = PendingIntent.getBroadcast(
        ctx, what.hashCode(), Intent(ctx, AlarmReceiver::class.java).setAction(what), PendingIntent.FLAG_IMMUTABLE,
    )
}
