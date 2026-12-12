package app.homeframe.tablet

import android.content.Context
import android.os.Build

/**
 * Amazon's Fire OS (#91): a fork of Android on Fire tablets, with Amazon's services where
 * Google's would be. This app uses no Google service, so the same build runs there; what
 * differs is said here once, and asked at runtime.
 *
 * - A Fire tablet is made by Amazon (`Build.MANUFACTURER`); a Fire TV says so with the
 *   `amazon.hardware.fire_tv` feature.
 * - The Amazon Appstore signs what it hands out with its own key, so an install from it can
 *   never take the server's ADB update or the app's own (SelfUpdate), exactly as one from
 *   Google Play cannot: the report says `amazon` ([distribution]) whichever build was
 *   uploaded there, and the server then offers neither.
 * - Fire tablets keep Amazon's home screen: the access screen says so instead of offering
 *   a switch that does nothing ([AccessPanel]), and lockdown reports `none`.
 *
 * docs/store/AMAZON.md has the audit this follows.
 */
object FireOs {
    private const val FIRE_TV_FEATURE = "amazon.hardware.fire_tv"

    fun isFireOs(ctx: Context): Boolean = FireOsLogic.fireOs(
        Build.MANUFACTURER,
        runCatching { ctx.packageManager.hasSystemFeature(FIRE_TV_FEATURE) }.getOrDefault(false),
    )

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

    /** `direct`, `play` or `amazon`: who updates this install (the report's `distribution`). */
    fun distribution(ctx: Context): String = cached
        ?: FireOsLogic.distribution(BuildConfig.DISTRIBUTION, installer(ctx)).also { cached = it }

    /** The installer never changes while the app runs (an update restarts it): asked once. */
    @Volatile private var cached: String? = null

    /** A store keeps this install up to date: ADB updates and the ADB keeper are not for it. */
    fun fromStore(ctx: Context): Boolean = distribution(ctx) != "direct"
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
