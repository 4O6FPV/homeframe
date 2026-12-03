package app.homeframe.tablet

import android.content.Context
import android.media.AudioManager
import android.os.Build
import app.homeframe.tablet.speaker.SpeakerFocus
import app.homeframe.tablet.voice.VoiceSatellite
import kotlin.math.roundToInt

/**
 * The tablet's media stream: what voice replies, sleep sounds and the page's own
 * sounds play at. Set by the server (`volume` directive, the louder of the replies and
 * announcements levels: [SoundLevels]) or Home Assistant (the voice satellite's media
 * player), reported in every heartbeat. A live call's stream is set from `calls` as it
 * starts ([callStarting]).
 *
 * The page rings an alarm on this stream too, so a stream turned down for the night
 * would make the alarm a whisper: while the server says an alarm rings here, the
 * stream goes to full (the page's own rise still sets how loud the alarm is), and
 * back to what it was when it stops — unless somebody changed it meanwhile.
 */
object MediaVolume {
    private var savedForAlarm: Int? = null
    private var raisedTo: Int? = null

    /** Each kind of sound's level as the server last said ([SoundLevels]); the players read their gains here. */
    @Volatile var levels = SoundLevels(); private set

    private fun am(ctx: Context) = ctx.getSystemService(AudioManager::class.java)

    /**
     * The served levels: from a `volume` directive ([force], a person just moved a
     * slider) or the agent config (after a restart, or a change missed while the socket
     * was down). The media stream goes to their [SoundLevels.master] when forced or when
     * that changed, so the volume keys or Home Assistant are not undone by every config
     * read; the voice players take their new gains at once.
     */
    @Synchronized
    fun follow(ctx: Context, next: SoundLevels, force: Boolean) {
        val before = levels
        levels = next
        val master = next.master
        if (master != null && (force || master != before.master)) {
            // A ringing alarm holds the stream at full: the new level is what it gives back.
            if (raisedTo != null) {
                am(ctx)?.let { savedForAlarm = AlarmVolumeRule.steps(master, it.getStreamMaxVolume(AudioManager.STREAM_MUSIC)) }
            } else {
                set(ctx, master)
            }
        }
        if (next != before) VoiceSatellite.levelsChanged()
    }

    /** A live call starts: the call stream to the `calls` level, when one is set. */
    fun callStarting(ctx: Context) {
        val percent = levels.calls ?: return
        val am = am(ctx) ?: return
        val stream = AudioManager.STREAM_VOICE_CALL
        val min = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.P) am.getStreamMinVolume(stream) else 1
        runCatching { am.setStreamVolume(stream, SoundMix.callSteps(percent, min, am.getStreamMaxVolume(stream)), 0) }
    }

    /** The call stream, 0..100, for the report. */
    fun callPercent(ctx: Context): Int? = am(ctx)?.let {
        val stream = AudioManager.STREAM_VOICE_CALL
        (it.getStreamVolume(stream) * 100f / it.getStreamMaxVolume(stream).coerceAtLeast(1)).roundToInt()
    }

    /** 0..100, or null without an audio service. */
    fun percent(ctx: Context): Int? = am(ctx)?.let {
        (it.getStreamVolume(AudioManager.STREAM_MUSIC) * 100f / it.getStreamMaxVolume(AudioManager.STREAM_MUSIC).coerceAtLeast(1)).roundToInt()
    }

    fun set(ctx: Context, percent: Int) {
        val am = am(ctx) ?: return
        val max = am.getStreamMaxVolume(AudioManager.STREAM_MUSIC)
        runCatching { am.setStreamVolume(AudioManager.STREAM_MUSIC, AlarmVolumeRule.steps(percent, max), 0) }
    }

    /** Whether an alarm rings here now (the served `alarms.ringing`), after every config. */
    @Synchronized
    fun alarmRinging(ctx: Context, ringing: Boolean) {
        // The speaker's music is silent while an alarm rings (it would be at full here).
        SpeakerFocus.hold(SpeakerFocus.Hold.ALARM, ringing)
        val am = am(ctx) ?: return
        val max = am.getStreamMaxVolume(AudioManager.STREAM_MUSIC)
        val now = am.getStreamVolume(AudioManager.STREAM_MUSIC)
        val plan = AlarmVolumeRule.next(ringing, now, max, savedForAlarm, raisedTo)
        plan.set?.let { runCatching { am.setStreamVolume(AudioManager.STREAM_MUSIC, it, 0) } }
        savedForAlarm = plan.saved
        raisedTo = plan.raised
    }
}

/** The pure half of [MediaVolume], for the tests. */
object AlarmVolumeRule {
    data class Plan(val set: Int?, val saved: Int?, val raised: Int?)

    fun steps(percent: Int, max: Int): Int = (percent.coerceIn(0, 100) * max / 100f).roundToInt().coerceIn(0, max)

    /**
     * Ringing and not yet raised: remember the level, go to full. Not ringing and
     * raised: put it back if it is still where we put it (a person who turned it
     * down mid-ring meant it). Anything else: leave it.
     */
    fun next(ringing: Boolean, current: Int, max: Int, saved: Int?, raised: Int?): Plan = when {
        ringing && raised == null -> if (current >= max) Plan(null, null, null) else Plan(max, current, max)
        !ringing && raised != null -> Plan(if (current == raised) saved else null, null, null)
        else -> Plan(null, saved, raised)
    }
}
