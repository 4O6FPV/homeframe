package app.homeframe.tablet

/** What the app does to the glass and the page; produced by [ScreenController], carried out by the kiosk. */
sealed interface Action {
    data object PowerOn : Action
    data object PowerOff : Action
    /** [rampMs]: walk there over that long, not at once (a followed level, [BrightnessRamp]). */
    data class SetBrightness(val percent: Int, val rampMs: Int = 0) : Action
    /** The levels when the server sent them ([MediaVolume.follow]), else the media stream alone. */
    data class SetVolume(val percent: Int?, val levels: SoundLevels? = null) : Action
    data class Navigate(val url: String) : Action
    data object Reload : Action
    data object Screenshot : Action
    data class Tap(val x: Double, val y: Double) : Action
    data object Pong : Action
}

/**
 * The Pi agent's screen bookkeeping (agent/hadash_agent/service.py `on_directive` and
 * `_apply`), without the Pi's local schedule: a tablet follows the server's directives
 * and a local touch, nothing else.
 *
 * `applied` is the last target: [AWAKE], `off`, or a resting face the page wears
 * ([PAGE_MODES]). `powered` is the backlight. They are separate for the reason the Pi
 * learned: the scheduler sends `screen_power on` beside every resting face, and reading
 * that as a person waking the panel put the kitchen on "awake" with the wall resting.
 */
class ScreenController(private val serverUrl: () -> String) {
    var applied: String = AWAKE; private set
    var powered: Boolean = true; private set
    var brightness: Int = DAY_BRIGHTNESS; private set

    @Synchronized fun handle(d: Directive): List<Action> = when (d) {
        is Directive.ScreenPower -> when {
            !d.on -> apply("off")
            applied in PAGE_MODES -> if (powered) emptyList() else { powered = true; listOf(Action.PowerOn) }
            else -> apply(AWAKE)
        }
        is Directive.Screensaver -> if (!d.on) apply(AWAKE) else apply(if (d.mode in PAGE_MODES) d.mode!! else "black")
        is Directive.Brightness -> { brightness = d.percent; listOf(Action.SetBrightness(d.percent, d.rampMs)) }
        is Directive.Volume -> listOf(Action.SetVolume(d.percent, d.levels))
        is Directive.Navigate -> listOf(Action.Navigate(Urls.absolute(serverUrl(), d.url)))
        Directive.Reload -> listOf(Action.Reload)
        Directive.Screenshot -> listOf(Action.Screenshot)
        is Directive.RemoteTap -> listOf(Action.Tap(d.x, d.y))
        Directive.Ping -> listOf(Action.Pong)
        Directive.Reconfigure -> emptyList() // the service's: it fetches the config again
        is Directive.CameraPresence -> emptyList() // the service's: the camera's
        is Directive.IntercomCall -> emptyList() // the service's: Intercom.kt
        is Directive.Use -> emptyList() // the service's: the personal app (#90)
        is Directive.SpeakerDuck -> emptyList() // the service's: the speaker's music (#85)
        is Directive.Ignored -> emptyList()
    }

    /** A person touched the glass: wake locally first, tell the server in the next report (FR-P-2). */
    @Synchronized fun onTouch(): List<Action> = apply(AWAKE)

    /**
     * An alarm rings on the page: a screen the server had turned off comes on (#86). A
     * resting face stays as it is; the page draws its ring over it.
     */
    @Synchronized fun onAlarm(): List<Action> = if (powered) emptyList() else apply(AWAKE)

    /** The three states Home Assistant can act on, as the Pi reports them. */
    @Synchronized fun reportedState(): String = when {
        !powered -> "off"
        applied in PAGE_MODES -> "screensaver"
        else -> "on"
    }

    private fun apply(target: String): List<Action> {
        if (target == applied && (target == "off") == !powered) return emptyList()
        applied = target
        return when (target) {
            AWAKE -> { powered = true; brightness = DAY_BRIGHTNESS; listOf(Action.PowerOn, Action.SetBrightness(DAY_BRIGHTNESS)) }
            "off" -> { powered = false; listOf(Action.PowerOff) }
            // A resting face: the page draws it, the backlight stays lit.
            else -> if (powered) emptyList() else { powered = true; listOf(Action.PowerOn) }
        }
    }

    companion object {
        const val AWAKE = "awake"
        const val DAY_BRIGHTNESS = 100
        /** The resting faces the server can ask the page to wear (agent service.py PAGE_MODES). */
        val PAGE_MODES = setOf("ambient", "clock", "black", "night", "photos")
    }
}
