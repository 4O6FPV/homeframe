package app.homeframe.tv

import android.content.Context
import android.content.Intent
import android.util.Log

/**
 * "Try a demo house" (docs/DEMO.md, "In the apps"): the whole app on a made-up house, with no
 * Homeframe server, no Home Assistant and nothing on the network. It is the first-run screen's
 * other way in, and Google Play's reviewers' (docs/store/DECLARATIONS.md).
 *
 * The house is assets/demo/house.json, made at build time from the in-browser demo's capture
 * (tools/demo/app_house.py, tv-app/scripts/demo-assets.sh), so the TV's demo and the web demo
 * are the same house. The app talks to it exactly as it talks to a server:
 *
 * - its socket goes to [DemoHub], an in-app hub that answers the config, Home Assistant's
 *   states and service calls (HaClient through the hub) and the TV's actions;
 * - its HTTP requests (pictures, the Plex rows, music mode) are answered by [DemoNet] for the
 *   demo's own address, [HUB], a name under `.invalid` that no network can resolve; any
 *   other request is refused before it leaves the app, so the demo makes no network call.
 *
 * The real set-up (if the TV had one) is kept untouched underneath (Prefs), and Leave demo
 * goes back to it, or to the pairing screen.
 */
object Demo {
    private const val TAG = "Demo"
    /** The in-app hub's address: `.invalid` is reserved never to resolve (RFC 6761). */
    const val HUB = "http://demo.homeframe.invalid"
    const val HOST = "demo.homeframe.invalid"
    const val ROOM = "living_room"
    const val TOKEN = "demo"
    const val ASSET = "demo/house.json"
    /** Home's Leave demo button (a quick action of the app's own, never the server's). */
    const val LEAVE_ACTION = "demo_leave"

    /** On, and this build has the house: a TV left in the demo by a build without it starts as it was. */
    val active: Boolean get() = runCatching { Prefs.demo }.getOrDefault(false) && built
    @Volatile private var hasHouse: Boolean? = null
    // learned once the app's context is there (a lookup before that is not remembered)
    private val built: Boolean get() = hasHouse ?: (runCatching { available(Repo.appContext) }.getOrNull()?.also { hasHouse = it } ?: false)
    /** Labeled "Demo", with Leave demo on Home (off only for the store's screenshots, over ADB). */
    val labelled: Boolean get() = active && !runCatching { Prefs.demoClean }.getOrDefault(false)

    @Volatile private var loaded: DemoHouse? = null

    /** The demo house, read from the app's assets once per demo. */
    fun house(ctx: Context): DemoHouse = loaded ?: synchronized(this) {
        loaded ?: DemoHouse(ctx.assets.open(ASSET).bufferedReader().use { it.readText() },
            imperial = DemoHouse.imperial(java.util.Locale.getDefault())).also { loaded = it }
    }

    /** Whether this build has the demo house in it (a release always has; a quick debug build may not). */
    fun available(ctx: Context): Boolean = runCatching { ctx.assets.open(ASSET).close(); true }.getOrDefault(false)

    /**
     * Into the demo: the app starts over, as leaving and the ADB switch do, so nothing a former
     * set-up left loaded (the cached config, Home Assistant's last states) shows in the demo
     * house; Home starts the in-app hub.
     */
    fun start(ctx: Context) {
        if (!available(ctx)) return
        Log.i(TAG, "demo house on")
        loaded = null
        Prefs.demo = true
        restart(ctx)
    }

    /** Something the demo house cannot do (it would leave the app): what would happen, said on screen. */
    fun wouldNow(what: String) {
        Repo.command(Command("", "show_alert", mapOf("key" to "demo-note", "kind" to "info", "seconds" to 6,
            "title" to "Demo house", "message" to "In a real home, $what.")))
    }

    /**
     * Out of the demo, back to the TV's own set-up (the pairing screen when it has none). The
     * process starts over, so nothing of the demo house stays in memory: the screens, their
     * caches and the in-app hub all go with it.
     */
    fun leave(ctx: Context) {
        Log.i(TAG, "demo house off")
        Prefs.demo = false
        Prefs.demoClean = false
        Prefs.demoGuest = false
        restart(ctx)
    }

    /** The app starts over on Home, in a new process, with what Prefs say now. */
    fun restart(ctx: Context) {
        Prefs.flush()       // what was just set (a set-up over ADB) is on disk before the process goes
        val app = ctx.applicationContext
        app.stopService(Intent(app, HubService::class.java))
        runCatching { app.startActivity(HomeActivity.open(app)) }
        android.os.Process.killProcess(android.os.Process.myPid())
    }
}
