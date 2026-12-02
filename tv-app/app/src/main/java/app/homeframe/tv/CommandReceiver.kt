package app.homeframe.tv

import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.util.Base64
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/**
 * A command handed over by the server through ADB, when the TV did not answer it over its
 * socket (backend tv/acks.py):
 *   am broadcast -n app.homeframe.tv/.CommandReceiver --es command_b64 <base64 of the command JSON>
 * It runs as if it had come over the socket, through the same gate (ScreenCommands), and once
 * only: a command the TV already had is answered again instead.
 *
 * Guarded by android.permission.DUMP in the manifest, as ProvisionActivity is: the ADB shell
 * holds it and no ordinary app does, so another app on the TV cannot send Homeframe commands.
 */
class CommandReceiver : BroadcastReceiver() {
    override fun onReceive(ctx: Context, intent: Intent) {
        val raw = intent.getStringExtra("command_b64") ?: return
        val obj = runCatching {
            json.parseToJsonElement(String(Base64.decode(raw, Base64.DEFAULT), Charsets.UTF_8)).jsonObject
        }.getOrNull() ?: return
        val c = Command(obj["id"]?.jsonPrimitive?.contentOrNull.orEmpty(), obj["action"]?.jsonPrimitive?.contentOrNull.orEmpty(),
            obj["data"]?.let { runCatching { it.jsonObject.toPlain() }.getOrNull() } ?: emptyMap())
        if (c.action.isEmpty()) return
        if (HubService.instance == null) {
            // the service collects commands; started first (it was not running), the command a moment later
            if (Prefs.provisioned) runCatching { ctx.startForegroundService(Intent(ctx, HubService::class.java)) }
            android.os.Handler(android.os.Looper.getMainLooper()).postDelayed({ deliver(c) }, 2_000)
        } else deliver(c)
    }

    private fun deliver(c: Command) {
        if (!Repo.command(c)) HubService.instance?.answerAgain(c.id)
    }
}
