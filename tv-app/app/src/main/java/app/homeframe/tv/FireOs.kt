package app.homeframe.tv

import android.content.Context
import android.os.Build
import android.provider.Settings

/**
 * Amazon's Fire OS (#91): a fork of Android on Fire TV sticks, Fire TV sets and Fire tablets,
 * with Amazon's services where Google's would be. This app uses no Google service, so the
 * same build runs there; what differs is said here once, and asked at runtime.
 *
 * - A Fire TV says so with the `amazon.hardware.fire_tv` feature (Amazon's own advice over
 *   reading the model: other makers' sets carry Fire OS too).
 * - The Amazon Appstore signs what it hands out with its own key, so an install from it can
 *   never take the server's ADB update, exactly as one from Google Play cannot: it is told
 *   to the server as `amazon` ([distribution]) whichever build was uploaded there.
 * - Fire TV's settings have no "Display over other apps" page (OverlayAccess shows the ADB
 *   command instead) and never let another app be the home screen. The server is told both
 *   (`overlay`, `fire_os` in the hello), so the admin's Device health page says what this
 *   TV leaves out.
 *
 * docs/store/AMAZON.md has the audit this follows.
 */
object FireOs {
    private const val FIRE_TV_FEATURE = "amazon.hardware.fire_tv"

    fun isFireTv(ctx: Context): Boolean =
        runCatching { ctx.packageManager.hasSystemFeature(FIRE_TV_FEATURE) }.getOrDefault(false)

    fun isFireOs(ctx: Context): Boolean = FireOsLogic.fireOs(Build.MANUFACTURER, isFireTv(ctx))

    /** The app that installed this one, as Android recorded it; null for ADB and file installs. */
    private fun installer(ctx: Context): String? =
        runCatching {
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                ctx.packageManager.getInstallSourceInfo(ctx.packageName).installingPackageName
            } else {
                // Fire OS 7 (Android 9): the older call, which says the same.
                @Suppress("DEPRECATION")
                ctx.packageManager.getInstallerPackageName(ctx.packageName)
            }
        }.getOrNull()

    /** `direct`, `play` or `amazon`: who updates this install (the hello's `distribution`). */
    fun distribution(ctx: Context): String = cached
        ?: FireOsLogic.distribution(BuildConfig.DISTRIBUTION, installer(ctx)).also { cached = it }

    /** The installer never changes while the app runs (an update restarts it): asked once. */
    @Volatile private var cached: String? = null

    /** A store keeps this install up to date: the server's ADB update and the ADB keeper are not for it. */
    fun fromStore(ctx: Context): Boolean = distribution(ctx) != "direct"

    /** Whether alerts can show over another app right now (the hello's `overlay`). */
    fun overlay(ctx: Context): Boolean = runCatching { Settings.canDrawOverlays(ctx) }.getOrDefault(false)
}

/** The decisions of [FireOs], free of Android so they can be unit-tested. */
object FireOsLogic {
    /** The Amazon Appstore's own app, the installer of everything it hands out. */
    const val AMAZON_APPSTORE = "com.amazon.venezia"

    fun fireOs(manufacturer: String?, fireTvFeature: Boolean): Boolean =
        fireTvFeature || manufacturer.equals("Amazon", ignoreCase = true)

    /**
     * An install the Amazon Appstore made is `amazon` whatever the build's flavor (Amazon signs
     * it again, so nothing but the Appstore can update it); anything else is as built.
     */
    fun distribution(flavor: String, installer: String?): String =
        if (installer == AMAZON_APPSTORE) "amazon" else flavor
}
