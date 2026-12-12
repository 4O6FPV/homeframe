package app.homeframe.tv

import android.content.Context
import android.content.SharedPreferences
import androidx.security.crypto.EncryptedSharedPreferences
import androidx.security.crypto.MasterKey

/** Room, hub and HA connection details (tokens encrypted with the Android Keystore), plus caches. */
object Prefs {
    private lateinit var secure: SharedPreferences
    private lateinit var plain: SharedPreferences

    fun init(ctx: Context) {
        val key = MasterKey.Builder(ctx).setKeyScheme(MasterKey.KeyScheme.AES256_GCM).build()
        secure = EncryptedSharedPreferences.create(ctx, "homeframe_secure", key,
            EncryptedSharedPreferences.PrefKeyEncryptionScheme.AES256_SIV,
            EncryptedSharedPreferences.PrefValueEncryptionScheme.AES256_GCM)
        plain = ctx.getSharedPreferences("homeframe", Context.MODE_PRIVATE)
    }

    /**
     * "Try a demo house" (Demo.kt): the app runs on its own in-app hub, with nothing on the
     * network. The real set-up below is kept as it was and comes back on Leave demo; while
     * the demo runs, the room, addresses and keys read as the demo's.
     */
    var demo: Boolean
        get() = plain.getBoolean("demo", false)
        // written through: the app starts over in a new process right after (Demo.restart)
        set(v) { plain.edit().putBoolean("demo", v).commit() }
    /** The demo without its label and Leave demo button: for the store's screenshots (ADB only). */
    var demoClean: Boolean
        get() = plain.getBoolean("demo_clean", false)
        // written through: the app starts over in a new process right after (Demo.restart)
        set(v) { plain.edit().putBoolean("demo_clean", v).commit() }
    /** The demo as a Guest TV would see it (ADB only, `--ez demo_guest true`: tools/tvcrawl's lists scenario). */
    var demoGuest: Boolean
        get() = plain.getBoolean("demo_guest", false)
        set(v) { plain.edit().putBoolean("demo_guest", v).commit() }

    var room: String
        get() = if (Demo.active) Demo.ROOM else plain.getString("room", "") ?: ""
        set(v) = plain.edit().putString("room", v).apply()
    var hubUrl: String
        get() = if (Demo.active) Demo.HUB else plain.getString("hub_url", "") ?: ""
        set(v) = plain.edit().putString("hub_url", v.trimEnd('/')).apply()
    /** Empty in the demo: Home Assistant is the in-app hub's, through its socket (HaClient's proxy). */
    var haUrl: String
        get() = if (Demo.active) "" else plain.getString("ha_url", "") ?: ""
        set(v) = plain.edit().putString("ha_url", v.trimEnd('/')).apply()
    var tvToken: String
        get() = if (Demo.active) Demo.TOKEN else secure.getString("tv_token", "") ?: ""
        // written through before ProvisionActivity finishes: a process killed just after
        // must not come back on the token it had
        set(v) { secure.edit().putString("tv_token", v).commit() }
    /** The install's discovery secret: what a server found on the network must prove (Discovery.kt). */
    var discoverySecret: String
        get() = secure.getString("discovery_secret", "") ?: ""
        set(v) = secure.edit().putString("discovery_secret", v).apply()
    var haToken: String
        get() = if (Demo.active) "" else secure.getString("ha_token", "") ?: ""
        set(v) = secure.edit().putString("ha_token", v).apply()

    /** Last config bundle from the hub, so the TV draws itself with the hub down. */
    var cachedBundle: String
        get() = if (Demo.active) "" else plain.getString("bundle", "") ?: ""
        // the demo's config is never kept: Leave demo comes back to the house's own
        set(v) { if (!demo) plain.edit().putString("bundle", v).apply() }
    // the demo house's backgrounds are counted apart: Leave demo comes back to the TV's own
    var wallpaperIndex: Int
        get() = plain.getInt(if (Demo.active) "demo_wallpaper_index" else "wallpaper_index", 0)
        set(v) = plain.edit().putInt(if (Demo.active) "demo_wallpaper_index" else "wallpaper_index", v).apply()

    /**
     * The admin address this TV was last paired at (not the TV port): the first place the
     * setup screen looks when nothing announces itself (#108, PairFinder.fallback).
     */
    var pairServer: String
        get() = plain.getString("pair_server", "") ?: ""
        set(v) = plain.edit().putString("pair_server", v.trimEnd('/')).apply()

    /** Set by the hub for Google TV Streamers only: keep wireless debugging (and ADB 5555) on. */
    var keepAdbWifi: Boolean
        get() = plain.getBoolean("keep_adb_wifi", false)
        set(v) = plain.edit().putBoolean("keep_adb_wifi", v).apply()

    /** Pairing just finished on a TV that may not draw over other apps: Home shows OverlayAccess once. */
    var overlayPrompt: Boolean
        get() = plain.getBoolean("overlay_prompt", false)
        set(v) = plain.edit().putBoolean("overlay_prompt", v).apply()

    /** The TV has a set-up of its own under the demo (Leave demo goes back to it). */
    val realSetUp get() = plain.getString("room", "").orEmpty().isNotEmpty() && plain.getString("hub_url", "").orEmpty().isNotEmpty()

    /** Every apply() so far on disk (a commit waits for the writes queued before it): before the process ends. */
    fun flush() { plain.edit().commit(); secure.edit().commit() }

    val provisioned get() = Demo.active || (room.isNotEmpty() && hubUrl.isNotEmpty() && tvToken.isNotEmpty())
}
