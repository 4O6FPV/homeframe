/*
 * Ported from Ava (https://github.com/brownard/Ava), Copyright 2025 Brownard,
 * licensed under the Apache License, Version 2.0 (tv-app/third_party/ava/LICENSE).
 * Modified for Homeframe: Ava's test stubs in one file, for this package's types.
 */
package app.homeframe.tablet.voice

import app.homeframe.esphomeproto.api.MediaPlayerState
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.update
import java.nio.ByteBuffer

open class StubMediaPlayer(
    override val state: StateFlow<MediaPlayerState> = MutableStateFlow(MediaPlayerState.MEDIA_PLAYER_STATE_IDLE),
    override var volume: Float = 1f,
    override var muted: Boolean = false,
) : MediaPlayer {
    override fun requestFocus() {}
    override fun play(mediaUris: Iterable<String>, onCompletion: () -> Unit) = onCompletion()
    override fun setPaused(paused: Boolean) {}
    override fun stop() {}
}

private val EMPTY_BYTE_BUFFER = ByteBuffer.allocate(0)

open class StubMicrophone : Microphone {
    val readCount = MutableStateFlow(0)
    override fun start() {}
    override fun read(): ByteBuffer {
        readCount.update { it + 1 }
        return EMPTY_BYTE_BUFFER
    }
    override fun stop() {}
    override fun close() {}
}

open class StubVoiceInput : VoiceInput {
    override suspend fun getAvailableWakeWords() = emptyList<WakeWordWithId>()
    override suspend fun getAvailableStopWords() = emptyList<WakeWordWithId>()
    override val activeWakeWords = SettingState(emptyList<String>())
    override val activeStopWords = SettingState(emptyList<String>())
    override val muted = SettingState(false)
    override var isStreaming: Boolean = false
    val audioResults = MutableSharedFlow<AudioResult>()
    override fun start(): Flow<AudioResult> = audioResults
}

open class StubVoiceOutput(
    val wakeSound: String = "",
    val timerFinishedSound: String = "",
    val errorSound: String = "",
    val repeatTimerFinishedSound: Boolean = true,
) : VoiceOutput {
    open fun play(mediaUris: Iterable<String>, onCompletion: () -> Unit) = onCompletion()
    override fun playTTS(ttsUrl: String, onCompletion: () -> Unit) = play(listOf(ttsUrl), onCompletion)
    override fun playAnnouncement(preannounceUrl: String, mediaUrl: String, onCompletion: () -> Unit) =
        play(listOf(preannounceUrl, mediaUrl), onCompletion)
    override suspend fun playWakeSound(onCompletion: () -> Unit) = play(listOf(wakeSound), onCompletion)
    override suspend fun playTimerFinishedSound(onCompletion: (repeat: Boolean) -> Unit) =
        play(listOf(timerFinishedSound)) { onCompletion(repeatTimerFinishedSound) }
    override suspend fun playErrorSound(onCompletion: () -> Unit) = play(listOf(errorSound), onCompletion)
    override fun duck() {}
    override fun unDuck() {}
    override fun stopTTS() {}
    override fun close() {}
}

open class StubWakeWord : WakeWord {
    var wakeWords: List<WakeWordWithId> = emptyList()
    override suspend fun setWakeWords(wakeWords: List<WakeWordWithId>) { this.wakeWords = wakeWords }
    override fun clearWakeWords() { wakeWords = emptyList() }
    override fun detect(audio: ByteBuffer): List<String> = wakeWords.map { it.id }
    override fun close() = clearWakeWords()
}

fun stubWakeWordWithId(id: String, wakeWord: String = "") = WakeWordWithId(
    id = id,
    wakeWord = WakeWordModel(type = "", wake_word = wakeWord, model = "", micro = WakeWordModel.Micro(0f, 0)),
) { ByteBuffer.allocate(0) }
