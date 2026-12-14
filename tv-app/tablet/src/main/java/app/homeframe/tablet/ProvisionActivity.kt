package app.homeframe.tablet

import android.app.Activity
import android.content.Intent
import android.os.Bundle
import android.webkit.WebView

/**
 * The server hands the tablet its settings over ADB, so nobody types a token:
 *
 *   am start -n app.homeframe.tablet/.ProvisionActivity --es server_url http://<server>:8080 \
 *     --es panel_token <token> --es discovery_secret <secret> --es panel_id <id> [--es exit_pin <pin>]
 *
 * The voice satellite on trial, for a server that does not serve `voice` yet (once it
 * does, the server decides and this is not heard; docs/TABLET-APP.md, Voice satellite):
 *
 *   am start -n app.homeframe.tablet/.ProvisionActivity --es voice_trial on|off
 *
 * The tablet as a speaker on trial, likewise for a server that does not serve `speaker`
 * yet: `on` finds Music Assistant on the network, an address dials that one:
 *
 *   am start -n app.homeframe.tablet/.ProvisionActivity --es speaker_trial on|off|ws://<host>:8927/sendspin
 *
 * The access screen (camera, microphone and the special access, each with what it is
 * for) on a tablet that is already set up, to review or change them:
 *
 *   am start -n app.homeframe.tablet/.ProvisionActivity --ez access true
 *
 * Chrome DevTools on the board's WebView, for the frame probes (off in a release build
 * until this; docs/TABLET-APP.md):
 *
 *   am start -n app.homeframe.tablet/.ProvisionActivity --es webview_debug on|off
 *
 * Someone's own app instead of a room's screen (or back), as the first screen's choice
 * makes it; scripts/tiles-webview.sh sets up both to run the tiles' sandbox in each:
 *
 *   am start -n app.homeframe.tablet/.ProvisionActivity --es use personal|room
 *
 * And, from ADB, out of lockdown for maintenance (the same window the hidden exit opens):
 *
 *   am start -n app.homeframe.tablet/.ProvisionActivity --ez maintenance true
 *
 * The manifest guards this activity with android.permission.DUMP, which the ADB shell
 * holds and an ordinary app cannot: another app on the tablet must not be able to
 * point the panel, and its token, at a server of its choosing. Nothing is logged.
 */
class ProvisionActivity : Activity() {
    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        Prefs.init(this)
        val changed = apply(intent)
        val maintenance = intent.getBooleanExtra("maintenance", false)
        if (maintenance) Lockdown.beginMaintenance(this)
        val access = intent.getBooleanExtra("access", false)
        if (Prefs.provisioned) {
            if (changed && Prefs.use != UsePolicy.PERSONAL) startForegroundService(Intent(this, AgentService::class.java).setAction(AgentService.RECONNECT))
            // The kiosk drops lock task itself: only the locked task can leave it.
            startActivity(
                Intent(this, KioskActivity::class.java)
                    .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_REORDER_TO_FRONT)
                    .putExtra(KioskActivity.EXTRA_HOME, !maintenance && !access)
                    .putExtra(KioskActivity.EXTRA_ACCESS, access),
            )
        }
        finish()
    }

    private fun apply(i: Intent): Boolean {
        var changed = false
        i.getStringExtra("server_url")?.takeIf { it.startsWith("http://") || it.startsWith("https://") }?.let {
            Prefs.serverUrl = it; Prefs.homeUrl = it; changed = true
        }
        i.getStringExtra("panel_token")?.takeIf { it.isNotBlank() }?.let { Prefs.panelToken = it; changed = true }
        // a real set-up ends the demo house (Demo.kt)
        if (changed) Prefs.demo = false
        // Set up over ADB: a screen for a room, as it always was (#90), unless chosen otherwise.
        if (changed && Prefs.use.isEmpty()) Prefs.use = UsePolicy.ROOM
        UsePolicy.parse(i.getStringExtra("use"))?.let {
            if (it == UsePolicy.PERSONAL) Personal.becomePersonal(this) else Personal.becomeRoom(this)
            changed = true
        }
        i.getStringExtra("discovery_secret")?.let { Prefs.discoverySecret = it }
        i.getStringExtra("panel_id")?.let { Prefs.panelId = it }
        i.getStringExtra("exit_pin")?.let { Prefs.exitPin = it }
        // Read again at once: the service's sync follows the voice config.
        i.getStringExtra("voice_trial")?.let { Prefs.voiceTrial = it == "on"; changed = true }
        i.getStringExtra("speaker_trial")?.let { Prefs.speakerTrial = if (it == "off") "" else it; changed = true }
        i.getStringExtra("webview_debug")?.let {
            Prefs.webViewDebug = it == "on"
            // The switch is the whole process's: set now, not only when the next WebView is made.
            WebView.setWebContentsDebuggingEnabled(Policy.webViewDebugging(BuildConfig.DEBUG, Prefs.webViewDebug))
        }
        return changed
    }
}
