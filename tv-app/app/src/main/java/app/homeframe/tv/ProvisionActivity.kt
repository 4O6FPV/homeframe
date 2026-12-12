package app.homeframe.tv

import android.app.Activity
import android.content.Intent
import android.os.Bundle

/**
 * The deploy step hands over room and credentials, so nobody types on a remote:
 *   am start -n app.homeframe.tv/.ProvisionActivity --es room office --es hub_url ...
 *     --es tv_token ... --es ha_url ... --es ha_token ...
 * Tokens are stored encrypted and never logged.
 *
 * The manifest guards this activity with android.permission.DUMP, which the ADB shell holds
 * and an ordinary app cannot (as the tablet app's): another app on the TV must not be able to
 * point Homeframe, and its keys, at a server of its choosing. A TV without ADB is set up by
 * its code instead (Pairing.kt).
 */
class ProvisionActivity : Activity() {
    // The TV's language before Android 13, which has no per-app language (Language.kt)
    override fun attachBaseContext(base: android.content.Context) = super.attachBaseContext(AppLanguage.wrap(base))

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        // The demo house over ADB (`--ez demo true`, `--ez demo_clean true` for the store's
        // screenshots: no label, no Leave demo; `--ez demo false` to end it). The TV's own
        // set-up is kept underneath and comes back as it was.
        if (intent.hasExtra("demo")) {
            // (real set-up extras in the same intent are not taken: one or the other)
            val on = intent.getBooleanExtra("demo", false) && Demo.available(this)
            if (intent.getBooleanExtra("demo", false) && !on) android.util.Log.w("Demo", "this build has no demo house")
            val clean = on && intent.getBooleanExtra("demo_clean", false)
            // `--ez demo_guest true`: the demo as a Guest TV (no lists), for the crawl (#241)
            val guest = on && intent.getBooleanExtra("demo_guest", false)
            if (on != Prefs.demo || clean != Prefs.demoClean || guest != Prefs.demoGuest) {
                Prefs.demo = on
                Prefs.demoClean = clean
                Prefs.demoGuest = guest
                Demo.restart(this)
            }
            finish(); return
        }
        // A real set-up ends the demo: the server's own deploy brings the TV back from it.
        val ending = Prefs.demo && (intent.hasExtra("tv_token") || intent.hasExtra("hub_url"))
        if (ending) { Prefs.demo = false; Prefs.demoClean = false; Prefs.demoGuest = false }
        intent.getStringExtra("room")?.let { Prefs.room = it }
        intent.getStringExtra("hub_url")?.let { Prefs.hubUrl = it }
        intent.getStringExtra("tv_token")?.let { Prefs.tvToken = it }
        intent.getStringExtra("ha_url")?.let { Prefs.haUrl = it }
        intent.getStringExtra("ha_token")?.let { Prefs.haToken = it }
        intent.getStringExtra("keep_adb_wifi")?.let { Prefs.keepAdbWifi = it == "1" }
        PairState.changed.intValue++
        if (ending) { Demo.restart(this); return }
        // Reconnect in place. Stopping the service here killed the app on every deploy: the
        // fresh process had just asked for it (HomeframeApp), and a foreground service stopped
        // before it declares itself is a crash (2026-10-28).
        if (Prefs.provisioned) startForegroundService(Intent(this, HubService::class.java).setAction(HubService.RECONNECT))
        finish()
    }
}
