package app.homeframe.tv

import android.content.ActivityNotFoundException
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import android.net.Uri
import android.provider.Settings
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.*
import androidx.compose.runtime.*
import androidx.compose.ui.Modifier
import androidx.compose.ui.focus.FocusRequester
import androidx.compose.ui.focus.focusRequester
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp

/**
 * "Display over other apps" (SYSTEM_ALERT_WINDOW), which pop-up alerts, message banners and
 * the server's "bring Homeframe forward" commands need while another app is in front (#88).
 * The direct build is given it over ADB at deploy; a store install has only the TV's own
 * settings, so this explains it and opens the page.
 *
 * What Android TV offers (checked 2026-12, AOSP TvSettings android11-release to
 * android14-release): Settings → Apps → Special app access → Display over other apps, a list
 * of the apps that ask, each with a switch. Its activity (`SystemAlertActivity`) answers
 * ACTION_MANAGE_OVERLAY_PERMISSION with and without a `package:` address, but always opens the
 * whole list, never one app's switch, so the screen says to pick Homeframe in it. Android 10
 * and older TV settings have no page for it, and some makers' TVs leave it out: then nothing
 * resolves, and the screen says so instead of offering a button that goes nowhere.
 */
object OverlayAccess {
    private const val TV_SETTINGS = "com.android.tv.settings"
    private const val TV_PAGE = "com.android.tv.settings.device.apps.specialaccess.SystemAlertActivity"

    /** Where Back and Done lead: Settings when it was opened there, Home after pairing. */
    var returnTo = "settings"

    fun granted(ctx: Context): Boolean = Settings.canDrawOverlays(ctx)

    /** The ways to the page, best first: Android's own action (with this app, then without), then TV Settings' activity. */
    private fun candidates(ctx: Context): List<Intent> = listOf(
        Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION, Uri.parse("package:${ctx.packageName}")),
        Intent(Settings.ACTION_MANAGE_OVERLAY_PERMISSION),
        Intent().setComponent(ComponentName(TV_SETTINGS, TV_PAGE)),
    )

    /** The first way to the page this TV has, or null when it has none. */
    fun page(ctx: Context): Intent? = candidates(ctx).firstOrNull {
        runCatching { ctx.packageManager.resolveActivity(it, PackageManager.MATCH_DEFAULT_ONLY) != null }.getOrDefault(false)
    }

    /** Opens the page; false when no way to it worked (the screen then says the TV lacks it). */
    fun open(ctx: Context): Boolean {
        for (intent in candidates(ctx)) {
            val ok = try {
                ctx.startActivity(intent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)); true
            } catch (e: ActivityNotFoundException) { false } catch (e: SecurityException) { false }
            if (ok) return true
        }
        return false
    }

    /** Pairing just finished and the TV still can't draw over other apps: true once. */
    fun takePrompt(ctx: Context): Boolean {
        if (Demo.active || !Prefs.overlayPrompt) return false
        Prefs.overlayPrompt = false
        returnTo = "home"
        return !granted(ctx)
    }
}

/**
 * Settings → Alerts over other apps, and once after pairing: what the permission is for, what
 * works without it, and the way to the TV's page (or that this TV has none).
 */
@Composable
fun OverlayScreen(look: Look, activity: HomeActivity) {
    val ctx = LocalContext.current
    // read again whenever the window comes back (Back from the TV's settings page)
    val back by Repo.windowFocused.collectAsState()
    val granted = remember(back) { OverlayAccess.granted(ctx) }
    val page = remember(back) { OverlayAccess.page(ctx) }
    var failed by remember { mutableStateOf(false) }
    val first = remember { FocusRequester() }
    androidx.activity.compose.BackHandler { activity.screen.value = OverlayAccess.returnTo }
    Box(Modifier.fillMaxSize().background(look.veil(.72f)).padding(SAFE_X, SAFE_Y), contentAlignment = androidx.compose.ui.Alignment.CenterStart) {
        Column(Modifier.widthIn(max = 1100.dp).glass(look).padding(40.dp, 32.dp)) {
            T("Alerts over other apps", 40, look.text, FontWeight.Medium)
            Spacer(Modifier.height(10.dp))
            T(if (granted) "✓  Allowed on this TV" else "Not allowed yet", 24, if (granted) look.accentText else look.sub)
            Spacer(Modifier.height(22.dp))
            T("While you watch another app, Homeframe can show the doorbell, a camera, a timer or a message " +
                "on top of it, and bring a camera or Home forward when the house asks. Android calls this " +
                "\"Display over other apps\", and only the TV's settings can turn it on.", 22, look.text, maxLines = 4)
            Spacer(Modifier.height(14.dp))
            T("Without it, Homeframe's own screens work as usual: Home, the weather, lights, music and cameras, " +
                "and alerts show whenever Homeframe is on screen. Only what would appear over another app is left out.",
                22, look.sub, maxLines = 4)
            Spacer(Modifier.height(22.dp))
            when {
                granted -> Unit
                page != null && !failed -> T("In the list that opens, choose Homeframe and turn it on, then press Back to come here. " +
                    "(Settings → Apps → Special app access → Display over other apps.)", 22, look.text, maxLines = 3)
                else -> T("This TV's settings have no \"Display over other apps\" page, so Homeframe can't ask for it here. " +
                    "A computer on the same network can turn it on over ADB: " +
                    "adb shell appops set ${ctx.packageName} SYSTEM_ALERT_WINDOW allow", 22, look.text, maxLines = 4)
            }
            Spacer(Modifier.height(28.dp))
            Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
                if (!granted && page != null && !failed) {
                    HeroButton("Open the setting", look, Modifier.focusRequester(first), primary = true) {
                        if (!OverlayAccess.open(ctx)) failed = true
                    }
                    HeroButton("Not now", look) { activity.screen.value = OverlayAccess.returnTo }
                } else {
                    HeroButton(if (granted) "Done" else "OK", look, Modifier.focusRequester(first), primary = true) {
                        activity.screen.value = OverlayAccess.returnTo
                    }
                }
            }
        }
    }
    // and again once the window is back from the TV's page: its first frames have no highlight
    LaunchedEffect(granted, failed, back) { kotlinx.coroutines.delay(150); runCatching { first.requestFocus() } }
}
