package app.homeframe.tablet

import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioTrack
import android.media.MediaPlayer
import android.media.RingtoneManager
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import app.homeframe.tablet.speaker.SpeakerFocus

/**
 * The native ring's sound: the alarm's own sound from [SoundCache] (the one the page
 * would have played), else the tablet's alarm sound, else a generated beep; looping on
 * the alarm stream, so it sounds through Do Not Disturb's alarm exception and at the
 * alarm volume. Volume rises over the alarm's rise time to its volume ([AlarmVolume]), or
 * to this screen's alarms level when it came without one ([SoundLevels.alarms]).
 * Main thread only.
 */
class AlarmPlayer(private val ctx: Context) {
    private val main = Handler(Looper.getMainLooper())
    private var player: MediaPlayer? = null
    private var tone: AudioTrack? = null
    private var startedAt = 0L
    private var rampMs = AlarmVolume.RAMP_MS
    private var peak = 1f
    /** The alarm stream's level before we raised it from mute; put back on stop. */
    private var restoreStream: Int? = null

    private val attrs = AudioAttributes.Builder()
        .setUsage(AudioAttributes.USAGE_ALARM)
        .setContentType(AudioAttributes.CONTENT_TYPE_SONIFICATION)
        .build()

    private val ramp = object : Runnable {
        override fun run() {
            val elapsed = SystemClock.elapsedRealtime() - startedAt
            volume(AlarmVolume.at(elapsed, rampMs, peak))
            if (elapsed < rampMs) main.postDelayed(this, 1_000)
        }
    }

    fun start(ring: AlarmRing? = null) {
        if (player != null || tone != null) return
        SpeakerFocus.hold(SpeakerFocus.Hold.NATIVE_ALARM, true)
        rampMs = (ring?.riseSeconds ?: 60) * 1_000L
        // No ring at all (the page could not say which): the whole stream, as before.
        peak = (if (ring == null) 100 else SoundMix.alarmPeak(ring.volume, MediaVolume.levels.alarms)) / 100f
        val am = ctx.getSystemService(AudioManager::class.java)
        if (am != null) {
            val current = am.getStreamVolume(AudioManager.STREAM_ALARM)
            AlarmVolume.streamFloor(current, am.getStreamMaxVolume(AudioManager.STREAM_ALARM))?.let {
                runCatching { am.setStreamVolume(AudioManager.STREAM_ALARM, it, 0); restoreStream = current }
            }
        }
        player = ring?.let { SoundCache.file(ctx, it.sound) }?.let { looped(it.absolutePath) } ?: systemSound()
        if (player == null) tone = generatedTone()
        startedAt = SystemClock.elapsedRealtime()
        main.post(ramp)
    }

    fun stop() {
        SpeakerFocus.hold(SpeakerFocus.Hold.NATIVE_ALARM, false)
        main.removeCallbacks(ramp)
        player?.let { runCatching { it.stop() }; it.release() }
        player = null
        tone?.let { runCatching { it.stop() }; it.release() }
        tone = null
        restoreStream?.let { v ->
            runCatching { ctx.getSystemService(AudioManager::class.java)?.setStreamVolume(AudioManager.STREAM_ALARM, v, 0) }
        }
        restoreStream = null
    }

    private fun volume(v: Float) {
        player?.setVolume(v, v)
        tone?.setVolume(v)
    }

    /** The alarm's own sound, kept on the tablet; null when it will not play. */
    private fun looped(path: String): MediaPlayer? {
        val mp = MediaPlayer()
        return try {
            mp.setAudioAttributes(attrs)
            mp.setDataSource(path)
            mp.isLooping = true
            mp.setVolume(AlarmVolume.START, AlarmVolume.START)
            mp.prepare()
            mp.start()
            mp
        } catch (e: Exception) {
            Log.w(TAG, "the alarm's sound would not play (${e.javaClass.simpleName}); the tablet's own instead")
            mp.release()
            null
        }
    }

    private fun systemSound(): MediaPlayer? {
        val uri = RingtoneManager.getDefaultUri(RingtoneManager.TYPE_ALARM)
            ?: RingtoneManager.getDefaultUri(RingtoneManager.TYPE_RINGTONE) ?: return null
        val mp = MediaPlayer()
        return try {
            mp.setAudioAttributes(attrs)
            mp.setDataSource(ctx, uri)
            mp.isLooping = true
            mp.setVolume(AlarmVolume.START, AlarmVolume.START)
            mp.prepare()
            mp.start()
            mp
        } catch (e: Exception) {
            Log.w(TAG, "system alarm sound unavailable (${e.javaClass.simpleName}); beeping instead")
            mp.release()
            null
        }
    }

    private fun generatedTone(): AudioTrack? = try {
        val rate = 44_100
        val pcm = AlarmTone.samples(rate)
        AudioTrack.Builder()
            .setAudioAttributes(attrs)
            .setAudioFormat(
                AudioFormat.Builder().setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setSampleRate(rate).setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build(),
            )
            .setBufferSizeInBytes(pcm.size * 2)
            .setTransferMode(AudioTrack.MODE_STATIC)
            .build().apply {
                write(pcm, 0, pcm.size)
                setLoopPoints(0, pcm.size, -1)
                setVolume(AlarmVolume.START)
                play()
            }
    } catch (e: Exception) {
        Log.e(TAG, "no alarm sound at all (${e.javaClass.simpleName})")
        null
    }

    companion object { private const val TAG = "HfAlarm" }
}
