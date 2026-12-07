/*
 * Ported from Ava (https://github.com/brownard/Ava), Copyright 2025 Brownard,
 * licensed under the Apache License, Version 2.0 (tv-app/third_party/ava/LICENSE).
 * Modified for Homeframe: the words heard (STT end) and the reply (TTS start) are
 * passed to [textChanged], for the page's listening overlay; the start request names
 * unity gain ([AUDIO_SETTINGS]); each run logs the level of the audio it sent
 * ([AudioLevel]); a run that heard no words says so on the page.
 */
package app.homeframe.tablet.voice

import app.homeframe.esphomeproto.api.VoiceAssistantEvent
import app.homeframe.esphomeproto.api.VoiceAssistantEventResponse
import app.homeframe.esphomeproto.api.voiceAssistantAnnounceFinished
import app.homeframe.esphomeproto.api.voiceAssistantAudio
import app.homeframe.esphomeproto.api.voiceAssistantAudioSettings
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
    companion object {
        private const val MAX_BUFFERED = 200

        /**
         * What a Voice PE asks for: no noise suppression, no auto gain, unity volume.
         * Home Assistant 2026.12 applies the satellite's volume_multiplier to the audio it
         * hears, and an unset one reads as 0.0: every sample multiplied by zero, so speech
         * to text heard silence (stt-no-text-recognized) on every run.
         */
        val AUDIO_SETTINGS = voiceAssistantAudioSettings {
            noiseSuppressionLevel = 0
            autoGain = 0
            volumeMultiplier = 1f
        }

        /** Home Assistant's error when speech to text heard no words. */
        const val NO_TEXT_CODE = "stt-no-text-recognized"
        const val NO_TEXT_MESSAGE = "Sorry, I didn't catch that"
    }

    private var continueConversation = false
    private val micAudioBuffer = ArrayDeque<ByteString>()
    private var isRunning = false
    private var ttsStreamUrl: String? = null
    private var ttsPlayed = false
    /** The audio this run sent: its loudest sample and how much, for the run's log line. */
    private val sent = AudioLevel()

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
            audioSettings = AUDIO_SETTINGS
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
        logSent()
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
                // No words heard: say so on the page rather than end in silence. (A Voice PE
                // shows nothing for this one; the page's pill is all the tablet has.)
                updateState(VoiceError(message))
                if (code == NO_TEXT_CODE) textChanged(NO_TEXT_MESSAGE)
                voiceOutput.playErrorSound { scope.launch { fireEnded() } }
            }

            else -> VLog.d("unhandled voice assistant event ${voiceEvent.eventType}")
        }
    }

    /** The run's audio, once: how much and how loud; all zeros is a warning (a muted input, a zero gain). */
    private fun logSent() {
        if (sent.bytes == 0L) return
        val line = "run sent ${sent.bytes} bytes of audio, peak ${sent.peak}"
        if (sent.silent) VLog.w("$line: all zeros, Home Assistant heard nothing") else VLog.i(line)
        sent.reset()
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
            while (micAudioBuffer.isNotEmpty()) send(micAudioBuffer.removeFirst())
            send(audio)
        }
    }

    private suspend fun send(audio: ByteString) {
        sent.add(audio)
        sendMessage(voiceAssistantAudio { data = audio })
    }
}
