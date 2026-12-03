package app.homeframe.tablet.speaker

/**
 * What else on the tablet is speaking, and how loud the speaker's music may be under
 * it (docs/TABLET-APP.md, "The tablet as a speaker"). Music keeps its place on the
 * server's timeline throughout (it stays in sync with the other speakers); only its
 * loudness here changes:
 *
 * - the voice satellite listening, thinking or replying, Home Assistant playing
 *   something on the media player (an announcement, a chime, a link), and the page's
 *   message chime (the server says when: [duckFor]): [DUCKED];
 * - an intercom call or message, and an alarm ringing: silent.
 *
 * The sleep sound, the wake sound and the page's other sounds (a kitchen timer's
 * chime) play over it as they are.
 */
object SpeakerFocus {
    const val DUCKED = 0.2f

    enum class Hold(val level: Float) { VOICE(DUCKED), MEDIA(DUCKED), INTERCOM(0f), ALARM(0f), NATIVE_ALARM(0f) }

    private val holds = java.util.concurrent.ConcurrentHashMap.newKeySet<Hold>()
    @Volatile private var duckedUntilNs = 0L

    fun hold(what: Hold, on: Boolean) {
        if (on) holds.add(what) else holds.remove(what)
    }

    /** Ducked for a while: the page's message chime (the server's `speaker_duck`). */
    fun duckFor(ms: Long) {
        duckedUntilNs = System.nanoTime() + ms * 1_000_000L
    }

    /** The music's gain now (0..1). */
    fun level(): Float = level(holds.toSet()).let { if (System.nanoTime() < duckedUntilNs) minOf(it, DUCKED) else it }

    fun level(active: Set<Hold>): Float = active.minOfOrNull { it.level } ?: 1f

    fun active(): Set<Hold> = holds.toSet()
}
