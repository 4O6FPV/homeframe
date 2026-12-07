package app.homeframe.tablet

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

/**
 * After a boot or an update: the alarms set again, the agent back up, and the kiosk in
 * front when it is the home app or owner. After the clock or the time zone was set, or
 * exact alarms were allowed: only the alarms set again, since the rings worked out from
 * the alarms' rules ([AlarmRules]) are counted from the time now.
 */
class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        val alarmsOnly = intent.action == EXACT_ALARM_PERMISSION_CHANGED ||
            intent.action == Intent.ACTION_TIME_CHANGED || intent.action == Intent.ACTION_TIMEZONE_CHANGED
        if (intent.action != Intent.ACTION_BOOT_COMPLETED && intent.action != Intent.ACTION_MY_PACKAGE_REPLACED && !alarmsOnly) return
        Prefs.init(context)
        if (!Prefs.provisioned) return
        // Someone's personal app (#90): no alarms, no agent, nothing in front; only the
        // inbox poll, which Android keeps across a reboot, and the widget.
        if (Prefs.use == UsePolicy.PERSONAL) {
            if (alarmsOnly) return
            PersonalJob.schedule(context)
            NextEventWidget.update(context)
            return
        }
        // A reboot empties AlarmManager: the stored rings go back in before any network.
        AlarmScheduler.sync(context, everything = true)
        if (alarmsOnly) return
        context.startForegroundService(Intent(context, AgentService::class.java))
        if (Lockdown.mode(context) != LockdownMode.NONE) Panel.bringToFront(context)
    }

    companion object {
        /** AlarmManager.ACTION_SCHEDULE_EXACT_ALARM_PERMISSION_STATE_CHANGED (API 31): sent on 12/12L only, when exact alarms are granted back. */
        private const val EXACT_ALARM_PERMISSION_CHANGED = "android.app.action.SCHEDULE_EXACT_ALARM_PERMISSION_STATE_CHANGED"
    }
}
