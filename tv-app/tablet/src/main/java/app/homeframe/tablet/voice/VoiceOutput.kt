/*
 * Ported from Ava (https://github.com/brownard/Ava), Copyright 2025 Brownard,
 * licensed under the Apache License, Version 2.0 (tv-app/third_party/ava/LICENSE).
 * Modified for Homeframe: the sounds' settings are plain lambdas; a [duckChanged]
 * hook lets the tablet duck its own sleep sound with the media player; replies and
 * announcements each play at their own level's gain (tablet SoundLevels); the wake
 * sound from a [Chime] loaded once.
 */
package app.homeframe.tablet.voice

interface VoiceOutput : AutoCloseable {
    fun playTTS(ttsUrl: String, onCompletion: () -> Unit = {})
    fun playAnnouncement(preannounceUrl: String = "", mediaUrl: String, onCompletion: () -> Unit = {})
    suspend fun playWakeSound(onCompletion: () -> Unit = {})
    /** [onCompletion] says whether the sound should be repeated. */
    suspend fun playTimerFinishedSound(onCompletion: (repeat: Boolean) -> Unit = {})
    suspend fun playErrorSound(onCompletion: () -> Unit = {})
    fun duck()
    fun unDuck()
    fun stopTTS()
}

/** A short sound loaded once and played at once (SoundPoolChime on the tablet). */
interface Chime : AutoCloseable {
    /** Plays at [gain] (0..1); [onCompletion] when it has been heard. False: not ready, nothing played. */
    fun play(gain: Float, onCompletion: () -> Unit): Boolean
}

/** Where the bundled sounds are (ExoPlayer reads `asset:///`). */
object VoiceSounds {
    const val WAKE = "asset:///sounds/wake_word_triggered.flac"
    /** [WAKE] as an asset path, for the [Chime]. */
    const val WAKE_ASSET = "sounds/wake_word_triggered.flac"
    const val TIMER_FINISHED = "asset:///sounds/timer_finished.flac"
    const val ERROR = "asset:///sounds/error.flac"
}

class VoiceOutputImpl(
    private val ttsPlayer: MediaPlayer,
    private val mediaPlayer: MediaPlayer,
    private val enableWakeSound: () -> Boolean = { true },
    private val wakeSound: () -> String = { VoiceSounds.WAKE },
    private val timerFinishedSound: () -> String = { VoiceSounds.TIMER_FINISHED },
    private val repeatTimerFinishedSound: () -> Boolean = { true },
    private val enableErrorSound: () -> Boolean = { false },
    private val errorSound: () -> String = { VoiceSounds.ERROR },
    volume: Float = 1.0f,
    muted: Boolean = false,
    private val duckMultiplier: Float = 0.5f,
    private val duckChanged: (Boolean) -> Unit = {},
    /** The replies level's gain (0..1) for replies and the satellite's own sounds (tablet SoundLevels). */
    private val repliesGain: () -> Float = { 1f },
    /** The announcements level's gain for announcements and the media player. */
    private val announcementsGain: () -> Float = { 1f },
    /** The wake sound ready to play; without it (or not loaded yet) the tts player plays it. */
    private val wakeChime: Chime? = null,
) : VoiceOutput, MediaPlayer by mediaPlayer {
    private var isDucked = false
    private var base = volume
    /** The tts player is playing the wake sound: a run starting must not rebuild it under it. */
    private var wakeSoundPlaying = false

    init {
        ttsPlayer.volume = volume * repliesGain()
        ttsPlayer.muted = muted
        mediaPlayer.volume = mediaGain()
        mediaPlayer.muted = muted
    }

    private fun mediaGain() = base * announcementsGain() * (if (isDucked) duckMultiplier else 1f)

    /** The tts player at [gain] for what it plays next. */
    private fun tts(gain: Float): MediaPlayer = ttsPlayer.also { it.volume = base * gain }

    override var volume
        get() = base
        set(value) {
            base = value
            ttsPlayer.volume = value * repliesGain()
            mediaPlayer.volume = mediaGain()
        }

    /** The levels changed: the media player now (it may be playing), the tts player as it next plays. */
    fun levelsChanged() {
        mediaPlayer.volume = mediaGain()
    }

    override var muted
        get() = ttsPlayer.muted
        set(value) {
            ttsPlayer.muted = value
            mediaPlayer.muted = value
        }

    override fun playTTS(ttsUrl: String, onCompletion: () -> Unit) = tts(repliesGain()).play(ttsUrl, onCompletion)

    override fun playAnnouncement(preannounceUrl: String, mediaUrl: String, onCompletion: () -> Unit) {
        val urls = if (preannounceUrl.isNotEmpty()) listOf(preannounceUrl, mediaUrl) else listOf(mediaUrl)
        tts(announcementsGain()).play(urls, onCompletion)
    }

    override suspend fun playWakeSound(onCompletion: () -> Unit) {
        if (!enableWakeSound()) return onCompletion()
        val gain = if (muted) 0f else base * repliesGain()
        if (wakeSound() == VoiceSounds.WAKE && wakeChime?.play(gain, onCompletion) == true) return
        wakeSoundPlaying = true
        tts(repliesGain()).play(wakeSound()) {
            wakeSoundPlaying = false
            onCompletion()
        }
    }

    override suspend fun playTimerFinishedSound(onCompletion: (repeat: Boolean) -> Unit) {
        val repeat = repeatTimerFinishedSound()
        tts(repliesGain()).play(timerFinishedSound()) { onCompletion(repeat) }
    }

    override suspend fun playErrorSound(onCompletion: () -> Unit) {
        if (enableErrorSound()) tts(repliesGain()).play(errorSound(), onCompletion) else onCompletion()
    }

    override fun duck() {
        if (!isDucked) duckChanged(true)
        isDucked = true
        mediaPlayer.volume = mediaGain()
        if (!wakeSoundPlaying) ttsPlayer.requestFocus()
    }

    override fun unDuck() {
        if (isDucked) duckChanged(false)
        isDucked = false
        mediaPlayer.volume = mediaGain()
    }

    override fun stopTTS() {
        wakeSoundPlaying = false
        ttsPlayer.stop()
    }

    override fun close() {
        wakeChime?.close()
        (ttsPlayer as? AutoCloseable)?.close()
        (mediaPlayer as? AutoCloseable)?.close()
    }
}
