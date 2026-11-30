package app.homeframe.tablet

import android.content.Context
import android.media.AudioAttributes
import android.media.MediaPlayer
import android.os.Handler
import android.os.Looper
import android.util.Log
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.longOrNull

/**
 * `sleep_sound` in the agent config (backend alarms/sleep_sounds.py): rain, a fan, the
 * sea, through the night. [until] is when it is silent; it fades over the
 * [fadeSeconds] before that.
 */
data class SleepSoundConfig(
    val playing: Boolean = false,
    val sound: String = "",
    val volume: Int = 40,
    val until: Long? = null,
    val fadeSeconds: Int = 8,
) {
    companion object {
        fun from(o: JsonObject): SleepSoundConfig {
            val sound = o.str("sound")?.takeIf { AlarmRing.SOUND_ID.matches(it) }
            return SleepSoundConfig(
                playing = (o.bool("playing") ?: false) && sound != null,
                sound = sound.orEmpty(),
                volume = o.int("volume")?.coerceIn(1, 100) ?: 40,
                until = (o["until"] as? JsonPrimitive)?.longOrNull,
                fadeSeconds = o.int("fade_seconds")?.coerceIn(0, 600) ?: 8,
            )
        }
    }
}

/** How loud the sleep sound is now (0..1): its volume, fading out to silence at `until`. Pure, for the tests. */
object SleepFade {
    fun level(cfg: SleepSoundConfig, now: Long): Float {
        if (!cfg.playing) return 0f
        val full = cfg.volume / 100f
        val until = cfg.until ?: return full
        val left = until - now
        if (left <= 0) return 0f
        val fadeMs = cfg.fadeSeconds * 1_000L
        if (fadeMs <= 0 || left >= fadeMs) return full
        val t = left.toFloat() / fadeMs
        // Squared, as the alarm's rise: heard evenly as it goes.
        return full * t * t
    }
}

/**
 * Plays the served sleep sound, looped, on the media stream. Its file is kept by
 * [SoundCache] like an alarm's, so the night does not depend on the network after the
 * first loop. A stop (from the server, or the timer) fades out rather than cuts.
 */
object SleepPlayer {
    private const val TAG = "HfSleep"
    private const val TICK_MS = 1_000L
    private val main = Handler(Looper.getMainLooper())
    private var player: MediaPlayer? = null
    private var playingSound: String? = null
    @Volatile private var wanted = SleepSoundConfig()
    private var app: Context? = null
    /** A stop fading out: from this level to nothing over [FADE_OUT_MS]. */
    private var stoppingFrom: Float? = null
    private var stoppingAt = 0L
    private const val FADE_OUT_MS = 6_000L

    private val tick = object : Runnable {
        override fun run() {
            step()
            if (player != null) main.postDelayed(this, TICK_MS)
        }
    }

    /** The served config, after every config or report reply. */
    fun follow(ctx: Context, cfg: SleepSoundConfig?) {
        app = ctx.applicationContext
        wanted = cfg ?: SleepSoundConfig()
        main.post { step() }
    }

    /** Under the voice satellite while it listens or speaks: this much of the level. */
    const val DUCKED = 0.15f
    @Volatile private var ducked = false

    /** The voice satellite is listening or speaking (true) or done (false). */
    fun duck(on: Boolean) {
        if (on == ducked) return
        ducked = on
        main.post { step() }
    }

    private fun gain(v: Float) = if (ducked) v * DUCKED else v

    /** The sound in use, so [SoundCache] keeps its file. */
    fun current(): String? = wanted.sound.takeIf { wanted.playing }

    private fun step() {
        val ctx = app ?: return
        val now = System.currentTimeMillis()
        val target = SleepFade.level(wanted, now)
        val p = player
        if (target > 0f && wanted.sound != playingSound) {
            release()
            start(ctx, wanted.sound)
            return
        }
        if (p == null) return
        if (target > 0f) {
            stoppingFrom = null
            p.setVolume(gain(target), gain(target))
            return
        }
        // Wanted silent: fade out what is playing, then let it go.
        val from = stoppingFrom ?: run { stoppingFrom = currentLevel; stoppingAt = now; currentLevel }
        val left = 1f - (now - stoppingAt).toFloat() / FADE_OUT_MS
        if (left <= 0f || from <= 0f) { release(); return }
        val v = from * left * left
        p.setVolume(gain(v), gain(v))
        currentLevel = v
    }

    private var currentLevel = 0f

    private fun start(ctx: Context, sound: String) {
        playingSound = sound
        SoundCache.ensure(ctx, sound) { file ->
            main.post {
                if (wanted.sound != sound || !wanted.playing || player != null) return@post
                if (file == null) { Log.w(TAG, "no file for $sound"); playingSound = null; return@post }
                val mp = MediaPlayer()
                try {
                    mp.setAudioAttributes(
                        AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_MEDIA)
                            .setContentType(AudioAttributes.CONTENT_TYPE_MUSIC).build(),
                    )
                    mp.setDataSource(file.absolutePath)
                    mp.isLooping = true
                    val v = SleepFade.level(wanted, System.currentTimeMillis())
                    mp.setVolume(gain(v), gain(v))
                    currentLevel = v
                    mp.prepare()
                    mp.start()
                    player = mp
                    main.removeCallbacks(tick)
                    main.postDelayed(tick, TICK_MS)
                    Log.i(TAG, "sleep sound $sound playing")
                } catch (e: Exception) {
                    Log.w(TAG, "sleep sound $sound would not play (${e.javaClass.simpleName})")
                    mp.release()
                    playingSound = null
                }
            }
        }
    }

    private fun release() {
        main.removeCallbacks(tick)
        player?.let { runCatching { it.stop() }; it.release() }
        player = null
        playingSound = null
        stoppingFrom = null
        currentLevel = 0f
    }
}
