/*
 * Ported from Ava (https://github.com/brownard/Ava), Copyright 2025 Brownard,
 * licensed under the Apache License, Version 2.0 (tv-app/third_party/ava/LICENSE).
 * Modified for Homeframe: a [wakeDetected] hook (the screen wakes), the run started
 * with the wake sound rather than after it (the microphone opens when it ends), the words heard
 * and the reply kept in [text] for the page, a clock for the timers, and a ringing
 * timer gives up after fifteen minutes as the Voice PE's does.
 */
package app.homeframe.tablet.voice

import app.homeframe.esphomeproto.api.VoiceAssistantAnnounceRequest
import app.homeframe.esphomeproto.api.VoiceAssistantConfigurationRequest
import app.homeframe.esphomeproto.api.VoiceAssistantEventResponse
import app.homeframe.esphomeproto.api.VoiceAssistantSetConfiguration
import app.homeframe.esphomeproto.api.VoiceAssistantTimerEvent
import app.homeframe.esphomeproto.api.VoiceAssistantTimerEventResponse
import app.homeframe.esphomeproto.api.voiceAssistantConfigurationResponse
import app.homeframe.esphomeproto.api.voiceAssistantWakeWord
import com.google.protobuf.MessageLite
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.Job
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.asSharedFlow
import kotlinx.coroutines.flow.asStateFlow
import kotlinx.coroutines.flow.combine
import kotlinx.coroutines.flow.emptyFlow
import kotlinx.coroutines.flow.flatMapLatest
import kotlinx.coroutines.flow.launchIn
import kotlinx.coroutines.flow.onEach
import kotlinx.coroutines.flow.update
import kotlinx.coroutines.job
import kotlinx.coroutines.launch
import kotlin.coroutines.CoroutineContext

data object Listening : EspHomeState
data object Responding : EspHomeState
data object Processing : EspHomeState
data class VoiceError(val message: String) : EspHomeState

/** At most two wake words at once, as on a Voice PE. */
const val MAX_ACTIVE_WAKE_WORDS = 2

@OptIn(ExperimentalCoroutinesApi::class)
class VoiceAssistant(
    coroutineContext: CoroutineContext,
    val voiceInput: VoiceInput,
    val voiceOutput: VoiceOutput,
    private val wakeDetected: () -> Unit = {},
    private val now: () -> Long = { System.currentTimeMillis() },
) : AutoCloseable {
    private val scope = CoroutineScope(coroutineContext + Job(coroutineContext.job))
    private val isConnected = MutableStateFlow(false)
    private val subscription = MutableSharedFlow<MessageLite>()
    private val _state = MutableStateFlow<EspHomeState>(Disconnected)
    val state = _state.asStateFlow()
    /** What was heard, then the reply, for the current run; cleared when a run starts. */
    private val _text = MutableStateFlow<String?>(null)
    val text = _text.asStateFlow()

    private var pipeline: VoicePipeline? = null
    private var announcement: Announcement? = null
    private val _pendingTimers = MutableStateFlow<Map<String, VoiceTimer>>(emptyMap())
    private val _ringingTimer = MutableStateFlow<VoiceTimer?>(null)
    private var ringingSince = 0L

    val allTimers = combine(_pendingTimers, _ringingTimer) { pending, ringing ->
        listOfNotNull(ringing) + pending.values.sorted()
    }

    private val isRinging: Boolean get() = _ringingTimer.value != null

    fun start() {
        isConnected
            .flatMapLatest { if (it) voiceInput.start() else emptyFlow() }
            .onEach { handleAudioResult(it) }
            .launchIn(scope)
    }

    fun subscribe() = subscription.asSharedFlow()

    fun wakeAssistant() { scope.launch { doWakeAssistant() } }

    fun stopAssistant() { scope.launch { doStopAssistant() } }

    fun stopTimer() = doStopTimer()

    suspend fun onConnected() {
        isConnected.value = true
        resetState()
    }

    suspend fun onDisconnected() {
        isConnected.value = false
        resetState(Disconnected)
    }

    suspend fun handleMessage(message: MessageLite) {
        when (message) {
            is VoiceAssistantConfigurationRequest -> subscription.emit(configuration())

            is VoiceAssistantSetConfiguration -> {
                val available = voiceInput.getAvailableWakeWords()
                val active = message.activeWakeWordsList.filter { id -> available.any { it.id == id } }.take(MAX_ACTIVE_WAKE_WORDS)
                VLog.i("Home Assistant set the wake words: $active")
                // None at all would be a deaf satellite; Home Assistant's select never sends that.
                if (active.isNotEmpty()) voiceInput.activeWakeWords.set(active)
                val ignored = message.activeWakeWordsList.filter { it !in active }
                if (ignored.isNotEmpty()) VLog.w("ignoring wake words $ignored")
            }

            is VoiceAssistantAnnounceRequest -> handleAnnouncement(
                startConversation = message.startConversation,
                mediaId = message.mediaId,
                preannounceId = message.preannounceMediaId,
            )

            is VoiceAssistantEventResponse ->
                pipeline?.handleEvent(message) ?: VLog.w("no pipeline for ${message.eventType}")

            is VoiceAssistantTimerEventResponse -> handleTimerMessage(message)
        }
    }

    /** The wake words this tablet has, which are on, and how many may be. */
    suspend fun configuration() = voiceAssistantConfigurationResponse {
        availableWakeWords += voiceInput.getAvailableWakeWords().map {
            voiceAssistantWakeWord {
                id = it.id
                wakeWord = it.wakeWord.wake_word
                trainedLanguages += it.wakeWord.trained_languages.toList()
            }
        }
        activeWakeWords += voiceInput.activeWakeWords.get()
        maxActiveWakeWords = MAX_ACTIVE_WAKE_WORDS
    }

    private suspend fun handleTimerMessage(event: VoiceAssistantTimerEventResponse) {
        VLog.i("timer ${event.eventType}")
        val timer = VoiceTimer.timerFromEvent(event, now())
        when (event.eventType) {
            VoiceAssistantTimerEvent.VOICE_ASSISTANT_TIMER_STARTED,
            VoiceAssistantTimerEvent.VOICE_ASSISTANT_TIMER_UPDATED -> _pendingTimers.update { it + (timer.id to timer) }

            VoiceAssistantTimerEvent.VOICE_ASSISTANT_TIMER_CANCELLED -> _pendingTimers.update { it - timer.id }

            VoiceAssistantTimerEvent.VOICE_ASSISTANT_TIMER_FINISHED -> {
                val wasNotRinging = !isRinging
                _pendingTimers.update { it - timer.id }
                _ringingTimer.update { timer }
                if (wasNotRinging) {
                    ringingSince = now()
                    voiceOutput.duck()
                    voiceOutput.playTimerFinishedSound { repeat -> scope.launch { onTimerSoundFinished(repeat) } }
                }
            }

            else -> {}
        }
    }

    private suspend fun handleAnnouncement(startConversation: Boolean, mediaId: String, preannounceId: String) {
        resetState()
        announcement = Announcement(
            scope = scope,
            voiceOutput = voiceOutput,
            sendMessage = { subscription.emit(it) },
            stateChanged = { _state.value = it },
            ended = { onTtsFinished(it) },
        ).apply {
            voiceOutput.duck()
            announce(mediaId, preannounceId, startConversation)
        }
    }

    private suspend fun handleAudioResult(audioResult: AudioResult) {
        when (audioResult) {
            is AudioResult.Audio -> pipeline?.processMicAudio(audioResult.audio)
            is AudioResult.WakeDetected -> onWakeDetected(audioResult.wakeWord)
            is AudioResult.StopDetected -> onStopDetected()
        }
    }

    private suspend fun onWakeDetected(wakeWordPhrase: String) {
        // The wake word stops a ringing timer, as on a Voice PE.
        if (isRinging) doStopTimer() else doWakeAssistant(wakeWordPhrase)
    }

    private suspend fun onStopDetected() {
        if (isRinging) doStopTimer() else doStopAssistant()
    }

    private suspend fun doWakeAssistant(wakeWordPhrase: String = "", isContinueConversation: Boolean = false) {
        // One wake word can be detected several frames running: wake once.
        if (pipeline?.state == Listening) return
        VLog.i("wake${if (wakeWordPhrase.isNotEmpty()) " ($wakeWordPhrase)" else ""}")
        resetState()
        _text.value = null
        if (!isContinueConversation) runCatching { wakeDetected() }.onFailure { VLog.w("wake hook failed", it) }
        val run = createPipeline()
        pipeline = run
        if (!isContinueConversation) {
            voiceOutput.duck()
            // Listening at once: the page shows it with the chime, and Home Assistant starts
            // the run while the chime plays. The microphone is heard only after the chime, so
            // the chime is not in what Home Assistant hears.
            run.start(wakeWordPhrase, micOpen = false)
            voiceOutput.playWakeSound { scope.launch { if (pipeline === run) run.openMic() } }
        } else {
            run.start()
        }
    }

    private fun createPipeline() = VoicePipeline(
        scope = scope,
        voiceOutput = voiceOutput,
        sendMessage = { subscription.emit(it) },
        listeningChanged = {
            if (it) voiceOutput.duck()
            voiceInput.isStreaming = it
        },
        stateChanged = { _state.value = it },
        ended = { onTtsFinished(it) },
        textChanged = { _text.value = it },
    )

    private suspend fun doStopAssistant() {
        // Nothing to stop while idle, and "stop" said while streaming is part of the command.
        val state = _state.value
        if (state is Connected || state is Listening) return
        VLog.i("stop")
        resetState()
        voiceOutput.unDuck()
    }

    private fun doStopTimer() {
        if (isRinging) {
            VLog.i("timer stopped")
            _ringingTimer.update { null }
            voiceOutput.stopTTS()
            voiceOutput.unDuck()
        }
    }

    private suspend fun onTtsFinished(continueConversation: Boolean) {
        if (continueConversation) {
            doWakeAssistant(isContinueConversation = true)
        } else {
            voiceOutput.unDuck()
        }
    }

    private suspend fun onTimerSoundFinished(repeat: Boolean) {
        delay(1000)
        if (isRinging) {
            if (repeat && now() - ringingSince < MAX_RING_MS) {
                voiceOutput.playTimerFinishedSound { scope.launch { onTimerSoundFinished(it) } }
            } else {
                doStopTimer()
            }
        } else {
            voiceOutput.unDuck()
        }
    }

    private suspend fun resetState(newState: EspHomeState = Connected) {
        pipeline?.stop()
        pipeline = null
        announcement?.stop()
        announcement = null
        _ringingTimer.update { null }
        voiceInput.isStreaming = false
        voiceOutput.stopTTS()
        _state.value = newState
    }

    override fun close() {
        scope.cancel()
        voiceOutput.close()
    }

    companion object {
        /** A timer nobody stops rings this long (the Voice PE's 15 minutes). */
        const val MAX_RING_MS = 15 * 60_000L
    }
}
