package app.homeframe.tablet

import android.content.Context
import android.widget.LinearLayout

/**
 * The Google Play build: Play updates the app, so there is no self-update here at all
 * (#111; Play's policy on apps that update themselves). The direct build's SelfUpdate
 * (src/direct) downloads and installs from the server; this one has the same calls and
 * does nothing, and the Play manifest has no REQUEST_INSTALL_PACKAGES.
 */
@Suppress("UNUSED_PARAMETER")
object SelfUpdate {
    suspend fun afterPoll(ctx: Context) {}
    fun resumed(a: PersonalSettingsActivity) {}
    fun paused() {}
    fun settings(a: PersonalSettingsActivity, box: LinearLayout) {}
}
