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

    var room: String
        get() = plain.getString("room", "") ?: ""
        set(v) = plain.edit().putString("room", v).apply()
    var hubUrl: String
        get() = plain.getString("hub_url", "") ?: ""
        set(v) = plain.edit().putString("hub_url", v.trimEnd('/')).apply()
    var haUrl: String
        get() = plain.getString("ha_url", "") ?: ""
        set(v) = plain.edit().putString("ha_url", v.trimEnd('/')).apply()
    var tvToken: String
        get() = secure.getString("tv_token", "") ?: ""
        // written through before ProvisionActivity finishes: a process killed just after
        // must not come back on the token it had
        set(v) { secure.edit().putString("tv_token", v).commit() }
    /** The install's discovery secret: what a server found on the network must prove (Discovery.kt). */
    var discoverySecret: String
        get() = secure.getString("discovery_secret", "") ?: ""
        set(v) = secure.edit().putString("discovery_secret", v).apply()
    var haToken: String
        get() = secure.getString("ha_token", "") ?: ""
        set(v) = secure.edit().putString("ha_token", v).apply()

    /** Last config bundle from the hub, so the TV draws itself with the hub down. */
    var cachedBundle: String
        get() = plain.getString("bundle", "") ?: ""
        set(v) = plain.edit().putString("bundle", v).apply()
    var wallpaperIndex: Int
        get() = plain.getInt("wallpaper_index", 0)
        set(v) = plain.edit().putInt("wallpaper_index", v).apply()

    /** Set by the hub for Google TV Streamers only: keep wireless debugging (and ADB 5555) on. */
    var keepAdbWifi: Boolean
        get() = plain.getBoolean("keep_adb_wifi", false)
        set(v) = plain.edit().putBoolean("keep_adb_wifi", v).apply()

    val provisioned get() = room.isNotEmpty() && hubUrl.isNotEmpty() && tvToken.isNotEmpty()
}
