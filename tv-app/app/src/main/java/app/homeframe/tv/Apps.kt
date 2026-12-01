package app.homeframe.tv

import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.graphics.Bitmap
import android.graphics.Canvas
import android.graphics.PorterDuff
import android.graphics.PorterDuffColorFilter
import android.graphics.drawable.AdaptiveIconDrawable
import android.graphics.drawable.Drawable
import android.net.Uri
import androidx.core.graphics.drawable.toBitmap

data class AppInfo(val pkg: String, val label: String, val component: ComponentName)

/** Installed TV apps, their artwork, and launching (incl. straight into a Plex title). */
object Apps {
    const val PLEX = "com.plexapp.android"
    private val cache = HashMap<String, Bitmap?>()

    fun list(ctx: Context): List<AppInfo> {
        val pm = ctx.packageManager
        val seen = LinkedHashMap<String, AppInfo>()
        for (cat in listOf(Intent.CATEGORY_LEANBACK_LAUNCHER, Intent.CATEGORY_LAUNCHER)) {
            val q = Intent(Intent.ACTION_MAIN).addCategory(cat)
            for (ri in pm.queryIntentActivities(q, 0)) {
                val pkg = ri.activityInfo.packageName
                if (pkg == ctx.packageName || pkg in seen) continue
                seen[pkg] = AppInfo(pkg, ri.loadLabel(pm).toString(), ComponentName(pkg, ri.activityInfo.name))
            }
        }
        return seen.values.sortedBy { it.label.lowercase() }
    }

    fun launch(ctx: Context, pkg: String): Boolean {
        val pm = ctx.packageManager
        val intent = pm.getLeanbackLaunchIntentForPackage(pkg) ?: pm.getLaunchIntentForPackage(pkg) ?: return false
        ctx.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        return true
    }

    /** Open a Plex item's page directly (VERIFY on each box; falls back to opening Plex). */
    /**
     * Play a Plex library item via plex://watch/video?uri=<item uri>. From a cold start Plex
     * hasn't found the server yet and shows "Can't reach server"; sending the same link again
     * once it's up works. So: send it, watch Plex's media session, and resend once if playback
     * hasn't started after a few seconds.
     */
    fun openPlex(ctx: Context, machineId: String, ratingKey: String, title: String = "", retry: Boolean = true) {
        // the demo house's films are made up: say what would happen instead (Demo.kt)
        if (Demo.active) {
            Repo.command(Command("", "show_alert", mapOf("key" to "demo-plex", "kind" to "info", "seconds" to 6,
                "title" to "Demo house", "message" to "In a real home, ${title.ifBlank { "this" }} would start playing in Plex now.")))
            return
        }
        val app = ctx.applicationContext
        val item = "server://$machineId/com.plexapp.plugins.library/library/metadata/$ratingKey"
        val watch = Intent(Intent.ACTION_VIEW, Uri.parse("plex://watch/video?uri=" + Uri.encode(item)))
            .setPackage(PLEX).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
        if (runCatching { app.startActivity(watch) }.isFailure) { launch(ctx, PLEX); return }
        val main = android.os.Handler(android.os.Looper.getMainLooper())
        if (!Sessions.canRead(app)) {
            // no session access: fall back to "was Plex just in use?"
            if (!recentlyUsed(app, PLEX, 15)) main.postDelayed({ runCatching { app.startActivity(watch) } }, 9000)
            return
        }
        // Started = Plex's session is playing *this* title (a leftover paused session from
        // something else doesn't count). Resend at ~8 s and ~16 s if not.
        fun playingIt(): Boolean {
            if (!Sessions.started(Sessions.state(app, PLEX))) return false
            val now = Sessions.title(app, PLEX) ?: return title.isEmpty()
            return title.isEmpty() || now.equals(title, ignoreCase = true)
        }
        // Not playing the right title after ~8 s (cold start: "Can't reach server")? Send it again,
        // once more at ~16 s. Trailers don't publish playback, so they're sent once (retry=false).
        if (!retry) return
        var tries = 0
        val check = object : Runnable {
            override fun run() {
                if (playingIt()) return
                tries++
                if (tries == 8 || tries == 16) runCatching { app.startActivity(watch) }
                if (tries < 20) main.postDelayed(this, 1000)
            }
        }
        main.postDelayed(check, 1000)
    }

    /** Was [pkg] in the foreground in the last [minutes]? Needs the usage-stats appop (granted at install). */
    fun recentlyUsed(ctx: Context, pkg: String, minutes: Int): Boolean = runCatching {
        val usm = ctx.getSystemService(Context.USAGE_STATS_SERVICE) as android.app.usage.UsageStatsManager
        val now = System.currentTimeMillis()
        val ev = usm.queryEvents(now - minutes * 60_000L, now)
        val e = android.app.usage.UsageEvents.Event()
        var seen = false
        while (ev.hasNextEvent()) { ev.getNextEvent(e); if (e.packageName == pkg) { seen = true; break } }
        seen
    }.getOrDefault(false)

    /** The app's TV banner (16:9), or null. */
    fun banner(ctx: Context, pkg: String): Bitmap? = cache.getOrPut("b:$pkg") {
        val pm = ctx.packageManager
        val d: Drawable? = runCatching {
            pm.getLeanbackLaunchIntentForPackage(pkg)?.component?.let { pm.getActivityBanner(it) }
                ?: pm.getApplicationBanner(pkg)
        }.getOrNull()
        d?.toBitmap(320, 180)
    }

    fun icon(ctx: Context, pkg: String): Bitmap? = cache.getOrPut("i:$pkg") {
        runCatching { ctx.packageManager.getApplicationIcon(pkg).toBitmap(192, 192) }.getOrNull()
    }

    fun label(ctx: Context, pkg: String): String = labels.getOrPut(pkg) {
        runCatching { ctx.packageManager.getApplicationLabel(ctx.packageManager.getApplicationInfo(pkg, 0)).toString() }
            .getOrDefault(pkg.substringAfterLast('.'))
    }
    private val labels = HashMap<String, String>()

    /** A single-colour glyph from the adaptive icon's foreground, tinted to the theme (null if not adaptive). */
    fun glyph(ctx: Context, pkg: String, color: Int): Bitmap? = cache.getOrPut("g:$pkg:$color") {
        val d = runCatching { ctx.packageManager.getApplicationIcon(pkg) }.getOrNull() ?: return@getOrPut null
        val fg = (d as? AdaptiveIconDrawable)?.foreground ?: return@getOrPut null
        val bmp = Bitmap.createBitmap(192, 192, Bitmap.Config.ARGB_8888)
        val c = Canvas(bmp)
        fg.mutate().apply { setBounds(-48, -48, 240, 240); colorFilter = PorterDuffColorFilter(color, PorterDuff.Mode.SRC_IN) }.draw(c)
        bmp
    }

    fun isInstalled(ctx: Context, pkg: String) =
        runCatching { ctx.packageManager.getPackageInfo(pkg, 0); true }.getOrDefault(false)

    /** The stock launcher, for the "Google TV Home" tile (works while it's enabled: Method A). */
    /** Google TV (Streamer), Android TV (Shield), older Android TV. */
    private val STOCK_HOMES = listOf("com.google.android.apps.tv.launcherx", "com.google.android.tvlauncher", "com.google.android.leanbacklauncher")

    fun stockHome(ctx: Context): ComponentName? {
        val q = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_HOME)
        return ctx.packageManager.queryIntentActivities(q, PackageManager.MATCH_ALL)
            .map { ComponentName(it.activityInfo.packageName, it.activityInfo.name) }
            .filter { it.packageName != ctx.packageName }
            .let { homes -> STOCK_HOMES.firstNotNullOfOrNull { p -> homes.firstOrNull { it.packageName == p } } ?: homes.firstOrNull {
                // never the setup wizard, which also answers HOME
                it.packageName.startsWith("com.google.android") && "setup" !in it.packageName && "tungsten" !in it.packageName } }
    }
}
