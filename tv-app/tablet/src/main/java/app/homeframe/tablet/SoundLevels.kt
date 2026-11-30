package app.homeframe.tablet

import kotlinx.serialization.json.JsonObject
import kotlin.math.pow

/**
 * How loud each kind of sound is on this tablet, 0..100 (backend models/panel.py
 * `TabletVolume`): `volume` in the agent config and in each `volume` directive. Null is
 * "not set": that sound stays as it was before levels (the media stream, full gain).
 *
 * - [replies]: Assist's spoken replies and the satellite's own sounds (the `tts` player).
 * - [announcements]: Home Assistant announcements, its media player (intercom clips
 *   played to this tablet), the spoken reply after an intercom message.
 * - [calls]: a live intercom call, on Android's call stream.
 * - [alarms]: an alarm's level when it comes without one; the alarm's own wins.
 *
 * The media stream is set to [master], the louder of replies and announcements, and the
 * quieter of the two is turned down under it on its player ([SoundMix]): each then sounds
 * as the media stream itself would at that level. Sleep sounds and the page's own sounds
 * play under that stream with their own gains.
 */
data class SoundLevels(
    val replies: Int? = null,
    val announcements: Int? = null,
    val calls: Int? = null,
    val alarms: Int? = null,
) {
    /** The media stream's level; null leaves the stream alone. */
    val master: Int? get() = listOfNotNull(replies, announcements).maxOrNull()

    fun repliesGain(): Float = SoundMix.gain(replies, master)
    fun announcementsGain(): Float = SoundMix.gain(announcements, master)

    companion object {
        fun from(o: JsonObject): SoundLevels = SoundLevels(
            replies = o.int("replies")?.coerceIn(0, 100),
            announcements = o.int("announcements")?.coerceIn(0, 100),
            calls = o.int("calls")?.coerceIn(0, 100),
            alarms = o.int("alarms")?.coerceIn(0, 100),
        )
    }
}

/** The pure arithmetic of [SoundLevels], for the tests. */
object SoundMix {
    /**
     * Roughly how loud a media stream at a percent of its steps is, in dB: AOSP's default
     * speaker curve (default_volume_tables.xml), linear between its points.
     */
    private val CURVE = listOf(1 to -56.2, 20 to -41.7, 60 to -21.4, 100 to 0.0)

    fun db(percent: Int): Double {
        val p = percent.coerceIn(1, 100)
        val (hi, i) = CURVE.withIndex().first { it.value.first >= p }.let { it.value to it.index }
        if (i == 0) return hi.second
        val lo = CURVE[i - 1]
        return lo.second + (hi.second - lo.second) * (p - lo.first) / (hi.first - lo.first)
    }

    /**
     * A player's gain (0..1) for [level] under a media stream set to [master]: the
     * difference of the two on the curve, so a level sounds as the stream would at it.
     * Not set (either null) is full gain, as before levels.
     */
    fun gain(level: Int?, master: Int?): Float {
        if (level == null || master == null) return 1f
        if (level <= 0 || master <= 0) return 0f
        if (level >= master) return 1f
        return 10.0.pow((db(level) - db(master)) / 20.0).toFloat().coerceIn(0f, 1f)
    }

    /** The call stream's index for a percent, never under the stream's own minimum. */
    fun callSteps(percent: Int, min: Int, max: Int): Int =
        AlarmVolumeRule.steps(percent, max).coerceIn(min.coerceAtMost(max), max)

    /** An alarm's end level: its own, else this screen's alarms level, else 80 (the server's default). */
    fun alarmPeak(own: Int?, screen: Int?): Int = (own ?: screen?.coerceAtLeast(10) ?: 80).coerceIn(10, 100)
}
