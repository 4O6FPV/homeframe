package app.homeframe.tv

import kotlinx.coroutines.flow.MutableStateFlow

/**
 * Commands that put one of Homeframe's screens in front of whatever is on, without Android in
 * the way (unit-tested): whether one waits for what is playing, and which of our activities
 * must be in front before the TV tells the server it was shown (docs/ADD-A-TV.md, "When
 * something else is on").
 *
 * The rule while another app plays (the user-active gate):
 * - a command that would take the screen away ([YANKS]) waits, unless it says `force`;
 * - except the morning screen when nobody has touched the remote for [UNATTENDED_MS]
 *   (`unattended_minutes` in the command's data overrides it): the video was left on
 *   overnight, so it is paused (not resumed later) and the brief comes up. With the remote
 *   used in that time somebody is watching, and the brief waits;
 * - a TV whose key service is off never sees a key, so a playing video counts as unattended.
 *
 * Alerts, cameras and apps are not in [YANKS]: they come up over anything, as they always have.
 */
object ScreenCommands {
    /** Commands that take the screen over: they wait while something plays. */
    val YANKS = setOf("go_home", "show_morning", "show_night", "show_weather", "start_screensaver",
        "show_calendar", "show_lists")
    /** ...except these, which pause playback nobody is watching. */
    val PAUSE_UNATTENDED = setOf("show_morning")
    /** No key on the remote for this long: nobody is watching what plays. */
    const val UNATTENDED_MS = 30 * 60_000L
    /** How long an activity may take to come to the front before the TV says it did not. */
    const val SHOWN_WITHIN_MS = 5_000L

    enum class Gate { RUN, PAUSE_THEN_RUN, HOLD }

    fun forced(data: Map<String, Any?>) = data["force"] == true || data["force"] == "true"

    fun unattendedMs(data: Map<String, Any?>): Long =
        ((data["unattended_minutes"] as? Number)?.toLong() ?: data["unattended_minutes"]?.toString()?.toLongOrNull())
            ?.takeIf { it >= 0 }?.times(60_000) ?: UNATTENDED_MS

    /** What to do with [action] now: [playing] whether some app's media plays, [lastKeyAt] the
     *  last key on the remote in any app (0: none since the app started). */
    fun gate(action: String, data: Map<String, Any?>, playing: Boolean, lastKeyAt: Long, now: Long): Gate = when {
        action !in YANKS || forced(data) || !playing -> Gate.RUN
        action in PAUSE_UNATTENDED && now - lastKeyAt >= unattendedMs(data) -> Gate.PAUSE_THEN_RUN
        else -> Gate.HOLD
    }

    /** Why a command waits, for the server's log (minutes since the remote was used). */
    fun heldWhy(pkg: String, lastKeyAt: Long, now: Long): String =
        if (lastKeyAt <= 0L) "$pkg is playing" else "$pkg is playing; remote used ${(now - lastKeyAt) / 60_000} min ago"

    /** Which of our activities must be in front once [action] has run (null: nothing to check). */
    fun expectedActivity(action: String): String? = when (action) {
        "go_home", "show_morning", "show_night", "show_weather", "search", "show_calendar", "show_lists" -> "HomeActivity"
        "show_cameras", "show_camera" -> "CamerasActivity"
        "start_screensaver" -> "SlideshowActivity"
        else -> null
    }

    /** The home screen's screen name an action opens (HomeActivity's `screen` extra). */
    fun screenFor(action: String): String? = when (action) {
        "show_weather" -> "weather"; "search" -> "search"; "show_night" -> "night"; "show_morning" -> "morning"
        "show_calendar" -> "calendar"; "show_lists" -> "lists"
        else -> null
    }
}

/** Which of our activities is resumed now (simple class name; null: none of ours). */
object Front {
    val resumed = MutableStateFlow<String?>(null)
}
