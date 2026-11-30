/*
 * Ported from Ava (https://github.com/brownard/Ava), Copyright 2025 Brownard,
 * licensed under the Apache License, Version 2.0 (tv-app/third_party/ava/LICENSE).
 * Modified for Homeframe: a microphone factory instead of a flow of microphones,
 * and an `allowed` gate beside mute (Android grants the microphone off screen only
 * while the service holds the microphone foreground-service type).
 */
package app.homeframe.tablet.voice

import com.google.protobuf.ByteString
import kotlinx.coroutines.CoroutineDispatcher
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.flow.Flow
import kotlinx.coroutines.flow.channelFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.distinctUntilChanged
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.flow.flatMapLatest
import kotlinx.coroutines.flow.flowOf
import kotlinx.coroutines.flow.flowOn
import kotlinx.coroutines.isActive
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.retryWhen
import kotlin.coroutines.cancellation.CancellationException
import java.util.concurrent.atomic.AtomicBoolean

sealed class AudioResult {
    data class Audio(val audio: ByteString) : AudioResult()
    data class WakeDetected(val wakeWord: String) : AudioResult()
    class StopDetected : AudioResult()
}

interface VoiceInput {
    suspend fun getAvailableWakeWords(): List<WakeWordWithId>
    suspend fun getAvailableStopWords(): List<WakeWordWithId>
    val activeWakeWords: SettingState<List<String>>
    val activeStopWords: SettingState<List<String>>
    val muted: SettingState<Boolean>
    /** Whether the microphone is streaming to Home Assistant now. */
    var isStreaming: Boolean

    /**
     * Listens while not muted: wake and stop words always, and while [isStreaming]
     * the audio itself.
     */
    fun start(): Flow<AudioResult>
}

@OptIn(ExperimentalCoroutinesApi::class)
class VoiceInputImpl(
    private val microphone: () -> Microphone,
    private val wakeWord: WakeWord,
    private val availableWakeWords: suspend () -> List<WakeWordWithId>,
    private val availableStopWords: suspend () -> List<WakeWordWithId>,
    override val activeWakeWords: SettingState<List<String>>,
    override val activeStopWords: SettingState<List<String>>,
    override val muted: SettingState<Boolean>,
    private val allowed: Flow<Boolean> = flowOf(true),
    private val dispatcher: CoroutineDispatcher = Dispatchers.IO,
) : VoiceInput {
    private data class InputConfig(
        val activeWakeWords: Map<String, WakeWordWithId>,
        val activeStopWords: Map<String, WakeWordWithId>,
    )

    private companion object { const val RETRY_MS = 5_000L }

    private val _isStreaming = AtomicBoolean(false)
    override var isStreaming: Boolean
        get() = _isStreaming.get()
        set(value) = _isStreaming.set(value)

    override suspend fun getAvailableWakeWords() = availableWakeWords()
    override suspend fun getAvailableStopWords() = availableStopWords()

    private val currentInput = combine(activeWakeWords, activeStopWords) { wake, stop ->
        InputConfig(
            activeWakeWords = getAvailableWakeWords().filter { it.id in wake }.associateBy { it.id },
            activeStopWords = getAvailableStopWords().filter { it.id in stop }.associateBy { it.id },
        )
    }.distinctUntilChanged()

    override fun start() = combine(muted, allowed) { m, a -> !m && a }.distinctUntilChanged().flatMapLatest { listening ->
        if (!listening) emptyFlow()
        else currentInput.flatMapLatest { (wakeWords, stopWords) ->
            channelFlow {
                val mic = microphone()
                try {
                    mic.start()
                    wakeWord.setWakeWords(wakeWords.values.toList() + stopWords.values.toList())
                    VLog.i("listening for ${wakeWords.keys + stopWords.keys}")
                    while (isActive) {
                        val audio = mic.read()
                        if (isStreaming) {
                            send(AudioResult.Audio(ByteString.copyFrom(audio)))
                            audio.rewind()
                        }
                        // Always through the models, streaming or not, to keep their state current.
                        wakeWord.detect(audio).forEach {
                            wakeWords[it]?.let { detected -> send(AudioResult.WakeDetected(detected.wakeWord.wake_word)) }
                                ?: stopWords[it]?.let { send(AudioResult.StopDetected()) }
                        }
                    }
                } finally {
                    mic.stop()
                    wakeWord.clearWakeWords()
                    VLog.i("microphone closed")
                }
            }.flowOn(dispatcher).retryWhen { e, _ ->
                // A microphone that would not open (taken, or not allowed yet): try again.
                if (e is CancellationException) return@retryWhen false
                VLog.w("microphone failed; again in 5 s", e)
                delay(RETRY_MS)
                true
            }
        }
    }
}
