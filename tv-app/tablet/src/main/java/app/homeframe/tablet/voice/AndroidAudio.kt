/*
 * Ported from Ava (https://github.com/brownard/Ava), Copyright 2025 Brownard,
 * licensed under the Apache License, Version 2.0 (tv-app/third_party/ava/LICENSE).
 * Modified for Homeframe: the AudioRecord microphone without the audio mode and
 * speakerphone settings; the Media3 player without audio focus (see
 * [Media3MediaPlayer]); Timber replaced by VLog.
 */
package app.homeframe.tablet.voice

import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioFormat
import android.media.AudioRecord
import android.media.MediaRecorder
import androidx.annotation.OptIn
import androidx.media3.common.AudioAttributes
import androidx.media3.common.MediaItem
import androidx.media3.common.PlaybackException
import androidx.media3.common.Player
import androidx.media3.common.util.UnstableApi
import androidx.media3.datasource.DefaultDataSource
import androidx.media3.datasource.DefaultHttpDataSource
import androidx.media3.exoplayer.ExoPlayer
import androidx.media3.exoplayer.source.DefaultMediaSourceFactory
import app.homeframe.esphomeproto.api.MediaPlayerState
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.nio.ByteBuffer

/** The tablet's microphone for speech: 16 kHz mono, Android's voice-recognition tuning. */
class AudioRecordMicrophone(
    private val audioSource: Int = MediaRecorder.AudioSource.VOICE_RECOGNITION,
    private val sampleRateInHz: Int = 16_000,
) : Microphone {
    private val channelConfig = AudioFormat.CHANNEL_IN_MONO
    private val audioFormat = AudioFormat.ENCODING_PCM_16BIT
    private val bufferSize = AudioRecord.getMinBufferSize(sampleRateInHz, channelConfig, audioFormat)
    private val buffer = ByteBuffer.allocateDirect(bufferSize)
    private var audioRecord: AudioRecord? = null

    @SuppressLint("MissingPermission") // granted over adb at install; checked by the satellite before it starts
    override fun start() {
        audioRecord = AudioRecord(audioSource, sampleRateInHz, channelConfig, audioFormat, bufferSize * 2).apply {
            if (state != AudioRecord.STATE_INITIALIZED) {
                release()
                error("the microphone would not open")
            }
            startRecording()
        }
    }

    override fun read(): ByteBuffer {
        val record = audioRecord ?: error("microphone not started")
        val read = record.read(buffer, bufferSize)
        check(read >= 0) { "microphone read failed ($read)" }
        // AudioRecord.read ignores the buffer's position and limit.
        buffer.position(0)
        buffer.limit(read)
        return buffer
    }

    override fun stop() {
        audioRecord?.let {
            runCatching { it.stop() }
            it.release()
        }
        audioRecord = null
    }

    override fun close() = stop()
}

private const val HTTP_TIMEOUT_MS = 30_000

/**
 * A Media3 player for [usage] (assistant replies, or media). Home Assistant streams
 * replies as they are spoken, which can be slow: the HTTP timeouts are long so the
 * player does not reconnect and start the reply again (Ava's finding).
 */
@OptIn(UnstableApi::class)
fun Context.media3MediaPlayer(usage: Int, contentType: Int): Media3MediaPlayer = Media3MediaPlayer {
    ExoPlayer.Builder(this)
        .setAudioAttributes(AudioAttributes.Builder().setUsage(usage).setContentType(contentType).build(), false)
        .setMediaSourceFactory(
            DefaultMediaSourceFactory(
                DefaultDataSource.Factory(
                    this,
                    DefaultHttpDataSource.Factory().setConnectTimeoutMs(HTTP_TIMEOUT_MS).setReadTimeoutMs(HTTP_TIMEOUT_MS),
                ),
            ),
        )
        .build()
}

/**
 * Plays URLs in turn. No audio focus is asked for: on a wall tablet the only other
 * sounds are the app's own, and the alarm must never be ducked or paused by a reply
 * (it plays on the alarm stream with no focus of its own); the sleep sound is ducked
 * by name instead (VoiceSatellite). Main thread only, as ExoPlayer is.
 */
@OptIn(UnstableApi::class)
class Media3MediaPlayer(private val playerBuilder: () -> Player) : MediaPlayer, AutoCloseable {
    private var player: Player? = null
    private var isPlayerInit = false

    private val _state = MutableStateFlow(MediaPlayerState.MEDIA_PLAYER_STATE_IDLE)
    override val state = _state.asStateFlow()

    private val isPlaying: Boolean get() = player?.isPlaying ?: false
    private val isPaused: Boolean
        get() = player?.let { !it.isPlaying && it.playbackState != Player.STATE_IDLE && it.playbackState != Player.STATE_ENDED } ?: false

    private var _volume = 1.0f
    override var volume: Float
        get() = _volume
        set(value) {
            _volume = value
            player?.volume = gain
        }

    private var _muted = false
    override var muted
        get() = _muted
        set(value) {
            _muted = value
            player?.volume = gain
        }

    private val gain: Float get() = if (_muted) 0f else _volume

    private fun init() {
        close()
        player = playerBuilder().apply { volume = gain }
        isPlayerInit = true
    }

    /** Builds the player early, so a reply starts without the build's delay. */
    override fun requestFocus() = init()

    override fun play(mediaUris: Iterable<String>, onCompletion: () -> Unit) {
        if (!isPlayerInit) init()
        // A fresh player next time.
        isPlayerInit = false
        val p = player ?: return onCompletion()
        p.addListener(listener(onCompletion))
        runCatching {
            for (uri in mediaUris) if (uri.isNotEmpty()) p.addMediaItem(MediaItem.fromUri(uri))
            p.playWhenReady = true
            p.prepare()
        }.onFailure {
            VLog.e("media would not play", it)
            onCompletion()
            close()
        }
    }

    override fun setPaused(paused: Boolean) {
        if (paused && isPlaying) player?.pause()
        else if (!paused && isPaused) player?.play()
    }

    override fun stop() = close()

    private fun listener(onCompletion: () -> Unit) = object : Player.Listener {
        private var done = false

        override fun onPlaybackStateChanged(playbackState: Int) {
            // An error also comes back to idle.
            if ((playbackState == Player.STATE_ENDED || playbackState == Player.STATE_IDLE) && !done) {
                done = true
                onCompletion()
                close()
            }
        }

        override fun onIsPlayingChanged(isPlaying: Boolean) {
            _state.value = when {
                isPlaying -> MediaPlayerState.MEDIA_PLAYER_STATE_PLAYING
                isPaused -> MediaPlayerState.MEDIA_PLAYER_STATE_PAUSED
                else -> MediaPlayerState.MEDIA_PLAYER_STATE_IDLE
            }
        }

        override fun onPlayerError(error: PlaybackException) {
            VLog.w("playback failed (${error.errorCodeName})")
        }
    }

    override fun close() {
        isPlayerInit = false
        player?.release()
        player = null
        _state.value = MediaPlayerState.MEDIA_PLAYER_STATE_IDLE
    }
}
