/*
 * Ported from Ava (https://github.com/brownard/Ava), Copyright 2025 Brownard,
 * licensed under the Apache License, Version 2.0 (tv-app/third_party/ava/LICENSE).
 * Modified for Homeframe: packages, the stubs' shapes (no Media3 or Timber).
 */
package app.homeframe.tablet.voice

import kotlinx.coroutines.test.runTest
import org.junit.Test
import org.junit.Assert.assertEquals

class VoiceOutputTest {
    fun createVoiceOutput(
        ttsPlayer: MediaPlayer = StubMediaPlayer(),
        mediaPlayer: MediaPlayer = StubMediaPlayer(),
        volume: Float = 1f,
        muted: Boolean = false,
        duckMultiplier: Float = 1f
    ) = VoiceOutputImpl(
        ttsPlayer = ttsPlayer,
        mediaPlayer = mediaPlayer,
        enableWakeSound = { false },
        wakeSound = { "" },
        timerFinishedSound = { "" },
        repeatTimerFinishedSound = { true },
        enableErrorSound = { true },
        errorSound = { "" },
        volume = volume,
        muted = muted,
        duckMultiplier = duckMultiplier
    )

    @Test
    fun should_set_initial_volume() {
        val ttsPlayer = StubMediaPlayer()
        val mediaPlayer = StubMediaPlayer()
        val volume = 0.5f
        createVoiceOutput(
            ttsPlayer = ttsPlayer,
            mediaPlayer = mediaPlayer,
            volume = volume
        )

        assert(ttsPlayer.volume == volume)
        assert(mediaPlayer.volume == volume)
    }

    @Test
    fun should_set_initial_muted_state() {
        val ttsPlayer = StubMediaPlayer()
        val mediaPlayer = StubMediaPlayer()
        val muted = true
        createVoiceOutput(
            ttsPlayer = ttsPlayer,
            mediaPlayer = mediaPlayer,
            muted = muted
        )

        assert(ttsPlayer.muted)
        assert(mediaPlayer.muted)
    }

    @Test
    fun should_set_volume() = runTest {
        val ttsPlayer = StubMediaPlayer()
        val mediaPlayer = StubMediaPlayer()
        val voiceOutput = createVoiceOutput(
            ttsPlayer = ttsPlayer,
            mediaPlayer = mediaPlayer
        )
        val volume = 0.5f

        voiceOutput.volume = volume

        assert(ttsPlayer.volume == volume)
        assert(mediaPlayer.volume == volume)
    }

    @Test
    fun should_set_muted() = runTest {
        val ttsPlayer = StubMediaPlayer()
        val mediaPlayer = StubMediaPlayer()
        val voiceOutput = createVoiceOutput(
            ttsPlayer = ttsPlayer,
            mediaPlayer = mediaPlayer
        )

        voiceOutput.muted = true

        assert(ttsPlayer.muted)
        assert(mediaPlayer.muted)
    }

    @Test
    fun should_duck_media_player() {
        val ttsPlayer = StubMediaPlayer()
        val mediaPlayer = StubMediaPlayer()
        val volume = 0.8f
        val duckMultiplier = 0.5f
        val voiceOutput = createVoiceOutput(
            ttsPlayer = ttsPlayer,
            mediaPlayer = mediaPlayer,
            volume = volume,
            duckMultiplier = duckMultiplier
        )

        voiceOutput.duck()

        assert(ttsPlayer.volume == volume)
        assert(mediaPlayer.volume == volume * duckMultiplier)

        voiceOutput.unDuck()

        assert(ttsPlayer.volume == volume)
        assert(mediaPlayer.volume == volume)
    }

    @Test
    fun should_not_play_empty_preannounce_sound() = runTest {
        val playedUrls = mutableListOf<String>()
        val voiceOutput = createVoiceOutput(
            ttsPlayer = object : StubMediaPlayer() {
                override fun play(mediaUris: Iterable<String>, onCompletion: () -> Unit) {
                    playedUrls.addAll(mediaUris)
                }
            }
        )
        voiceOutput.playAnnouncement(preannounceUrl = "", mediaUrl = "media")
        assertEquals(listOf("media"), playedUrls)
    }

    // Homeframe: replies and announcements each at their own level's gain.
    @Test
    fun replies_and_announcements_play_at_their_own_gains() = runTest {
        val heard = mutableListOf<Pair<String, Float>>()
        val ttsPlayer = object : StubMediaPlayer() {
            override fun play(mediaUris: Iterable<String>, onCompletion: () -> Unit) {
                heard.add(mediaUris.last() to volume)
            }
        }
        val mediaPlayer = StubMediaPlayer()
        var announcements = 0.5f
        val voiceOutput = VoiceOutputImpl(
            ttsPlayer = ttsPlayer,
            mediaPlayer = mediaPlayer,
            volume = 0.8f,
            duckMultiplier = 0.5f,
            repliesGain = { 0.25f },
            announcementsGain = { announcements },
        )
        voiceOutput.playTTS("reply")
        voiceOutput.playAnnouncement(mediaUrl = "announcement")
        assertEquals(listOf("reply" to 0.2f, "announcement" to 0.4f), heard)
        assertEquals(0.4f, mediaPlayer.volume, 1e-6f)
        voiceOutput.duck()
        assertEquals(0.2f, mediaPlayer.volume, 1e-6f)
        voiceOutput.unDuck()
        announcements = 1f
        voiceOutput.levelsChanged()
        assertEquals(0.8f, mediaPlayer.volume, 1e-6f)
    }

    private class FakeChime(var ready: Boolean = true) : Chime {
        val gains = mutableListOf<Float>()
        var onCompletion: (() -> Unit)? = null
        override fun play(gain: Float, onCompletion: () -> Unit): Boolean {
            if (!ready) return false
            gains.add(gain)
            this.onCompletion = onCompletion
            return true
        }
        override fun close() {}
    }

    private class CountingPlayer : StubMediaPlayer() {
        val played = mutableListOf<String>()
        var focusRequests = 0
        var onCompletion: (() -> Unit)? = null
        override fun requestFocus() { focusRequests++ }
        override fun play(mediaUris: Iterable<String>, onCompletion: () -> Unit) {
            played.addAll(mediaUris)
            this.onCompletion = onCompletion
        }
    }

    private fun withChime(tts: MediaPlayer, chime: Chime?, repliesGain: Float = 1f) = VoiceOutputImpl(
        ttsPlayer = tts,
        mediaPlayer = StubMediaPlayer(),
        enableWakeSound = { true },
        repliesGain = { repliesGain },
        wakeChime = chime,
    )

    @Test
    fun should_play_the_wake_sound_from_the_chime_at_the_replies_level() = runTest {
        val tts = CountingPlayer()
        val chime = FakeChime()
        var done = false
        withChime(tts, chime, repliesGain = 0.5f).playWakeSound { done = true }

        assertEquals(listOf(0.5f), chime.gains)
        assertEquals(emptyList<String>(), tts.played)
        chime.onCompletion!!()
        assertEquals(true, done)
    }

    @Test
    fun should_play_the_wake_sound_on_the_tts_player_until_the_chime_is_loaded() = runTest {
        val tts = CountingPlayer()
        var done = false
        val output = withChime(tts, FakeChime(ready = false))
        output.playWakeSound { done = true }

        assertEquals(listOf(VoiceSounds.WAKE), tts.played)
        // A run starting meanwhile must not rebuild the player under the sound
        output.duck()
        assertEquals(0, tts.focusRequests)

        tts.onCompletion!!()
        assertEquals(true, done)
        output.unDuck()
        output.duck()
        assertEquals(1, tts.focusRequests)
    }
}
