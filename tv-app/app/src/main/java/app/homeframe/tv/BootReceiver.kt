package app.homeframe.tv

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent

class BootReceiver : BroadcastReceiver() {
    override fun onReceive(context: Context, intent: Intent) {
        // exported for the system broadcasts; anything else sent here is ignored
        if (intent.action != Intent.ACTION_BOOT_COMPLETED && intent.action != Intent.ACTION_MY_PACKAGE_REPLACED) return
        // network ADB back on after a reboot (a socket check: off the main thread)
        val done = goAsync()
        Thread { try { AdbKeeper.ensure(context) } finally { done.finish() } }.start()
        if (Prefs.provisioned) context.startForegroundService(Intent(context, HubService::class.java))
    }
}
