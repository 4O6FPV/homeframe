/*
 * Ported from Ava (https://github.com/brownard/Ava), Copyright 2025 Brownard,
 * licensed under the Apache License, Version 2.0 (tv-app/third_party/ava/LICENSE).
 * Modified for Homeframe: the words heard (STT end) and the reply (TTS start) are
 * passed to [textChanged], for the page's listening overlay.
 */
package app.homeframe.tablet.voice

import app.homeframe.esphomeproto.api.VoiceAssistantEvent
import app.homeframe.esphomeproto.api.VoiceAssistantEventResponse
import app.homeframe.esphomeproto.api.voiceAssistantAnnounceFinished
import app.homeframe.esphomeproto.api.voiceAssistantAudio
import app.homeframe.esphomeproto.api.voiceAssistantRequest
import com.google.protobuf.ByteString
import com.google.protobuf.MessageLite
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.launch

/** One voice pipeline run. */
class VoicePipeline(
    private val scope: CoroutineScope,
    private val voiceOutput: VoiceOutput,
    private val sendMessage: suspend (MessageLite) -> Unit,
    private val listeningChanged: (listening: Boolean) -> Unit,
    private val stateChanged: (state: EspHomeState) -> Unit,
    private val ended: suspend (continueConversation: Boolean) -> Unit,
    private val textChanged: (String) -> Unit = {},
) {
    private companion object { const val MAX_BUFFERED = 200 }

    private var continueConversation = false
    private val micAudioBuffer = ArrayDeque<ByteString>()
    private var isRunning = false
    private var ttsStreamUrl: String? = null
    private var ttsPlayed = false

    private var _state: EspHomeState = Listening
    val state get() = _state

    /** Whether the microphone is heard while listening; closed while the wake sound plays. */
    private var micOpen = true

    /**
     * Asks Home Assistant to start a run; the callbacks hear the first state at once.
     * With [micOpen] false the run starts (and the page shows listening) but no audio is
     * sent until [openMic]: the wake sound plays meanwhile and must not be heard.
     */
    suspend fun start(wakeWordPhrase: String = "", micOpen: Boolean = true) {
        this.micOpen = micOpen
        stateChanged(state)
        listeningChanged(state == Listening && micOpen)
        sendMessage(voiceAssistantRequest {
            start = true
            this.wakeWordPhrase = wakeWordPhrase
        })
    }

    /** The wake sound has finished: from now on what the microphone hears is sent. */
    fun openMic() {
        if (micOpen) return
        micOpen = true
        VLog.i("wake sound done, microphone open")
        if (_state == Listening) listeningChanged(true)
    }

    suspend fun stop() {
        val state = _state
        if (state is Responding) {
            voiceOutput.stopTTS()
            sendMessage(voiceAssistantAnnounceFinished { })
        } else if (isRunning) {
            sendMessage(voiceAssistantRequest { start = false })
        }
        isRunning = false
        ttsPlayed = false
        continueConversation = false
        micAudioBuffer.clear()
        updateState(Connected)
    }

    private fun VoiceAssistantEventResponse.data(name: String): String? = dataList.firstOrNull { it.name == name }?.value

    suspend fun handleEvent(voiceEvent: VoiceAssistantEventResponse) {
        when (voiceEvent.eventType) {
            VoiceAssistantEvent.VOICE_ASSISTANT_RUN_START -> {
                // From here microphone audio may be sent.
                isRunning = true
                continueConversation = false
                ttsPlayed = false
                ttsStreamUrl = voiceEvent.data("url")
                voiceOutput.duck()
                updateState(Listening)
            }

            VoiceAssistantEvent.VOICE_ASSISTANT_STT_VAD_END -> updateState(Processing)

            VoiceAssistantEvent.VOICE_ASSISTANT_STT_END -> {
                voiceEvent.data("text")?.takeIf { it.isNotBlank() }?.let(textChanged)
                updateState(Processing)
            }

            VoiceAssistantEvent.VOICE_ASSISTANT_INTENT_PROGRESS -> {
                // A pipeline that streams its reply starts it here.
                if (voiceEvent.data("tts_start_streaming") == "1") {
                    ttsStreamUrl?.let {
                        ttsPlayed = true
                        voiceOutput.playTTS(it) { scope.launch { fireEnded() } }
                    }
                }
            }

            VoiceAssistantEvent.VOICE_ASSISTANT_INTENT_END -> {
                if (voiceEvent.data("continue_conversation") == "1") continueConversation = true
            }

            VoiceAssistantEvent.VOICE_ASSISTANT_TTS_START -> {
                voiceEvent.data("text")?.takeIf { it.isNotBlank() }?.let(textChanged)
                updateState(Responding)
            }

            VoiceAssistantEvent.VOICE_ASSISTANT_TTS_END -> {
                // Not streamed: play the whole reply now.
                if (!ttsPlayed) {
                    voiceEvent.data("url")?.let {
                        ttsPlayed = true
                        voiceOutput.playTTS(it) { scope.launch { fireEnded() } }
                    }
                }
            }

            VoiceAssistantEvent.VOICE_ASSISTANT_RUN_END -> {
                // Without a reply, the run ends here; with one, when it has played.
                if (!ttsPlayed) fireEnded()
            }

            VoiceAssistantEvent.VOICE_ASSISTANT_ERROR -> {
                val code = voiceEvent.data("code") ?: "unknown"
                val message = voiceEvent.data("message") ?: "Unknown error"
                VLog.w("voice assistant error ($code): $message")
                updateState(VoiceError(message))
                voiceOutput.playErrorSound { scope.launch { fireEnded() } }
            }

            else -> VLog.d("unhandled voice assistant event ${voiceEvent.eventType}")
        }
    }

    private suspend fun fireEnded() {
        val continueConversation = this.continueConversation
        stop()
        ended(continueConversation)
    }

    private fun updateState(state: EspHomeState) {
        if (state != _state) {
            val oldState = _state
            _state = state
            stateChanged(state)
            if (state == Listening) listeningChanged(micOpen)
            else if (oldState == Listening) listeningChanged(false)
        }
    }

    /** Buffers audio until the run has started, then sends it (only while listening, after the wake sound). */
    suspend fun processMicAudio(audio: ByteString) {
        if (_state != Listening || !micOpen) return
        if (!isRunning) {
            micAudioBuffer.add(audio)
            // Home Assistant never answering must not grow it without end (~10 s kept).
            while (micAudioBuffer.size > MAX_BUFFERED) micAudioBuffer.removeFirst()
        } else {
            while (micAudioBuffer.isNotEmpty()) sendMessage(voiceAssistantAudio { data = micAudioBuffer.removeFirst() })
            sendMessage(voiceAssistantAudio { data = audio })
        }
    }
}
