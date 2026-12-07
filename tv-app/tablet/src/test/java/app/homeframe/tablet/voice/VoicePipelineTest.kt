/*
 * Ported from Ava (https://github.com/brownard/Ava), Copyright 2025 Brownard,
 * licensed under the Apache License, Version 2.0 (tv-app/third_party/ava/LICENSE).
 * Modified for Homeframe: packages, the stubs' shapes (no Media3 or Timber).
 */
package app.homeframe.tablet.voice

import app.homeframe.esphomeproto.api.VoiceAssistantAnnounceFinished
import app.homeframe.esphomeproto.api.VoiceAssistantAudio
import app.homeframe.esphomeproto.api.VoiceAssistantEvent
import app.homeframe.esphomeproto.api.VoiceAssistantRequest
import app.homeframe.esphomeproto.api.voiceAssistantEventData
import app.homeframe.esphomeproto.api.voiceAssistantEventResponse
import com.google.protobuf.ByteString
import com.google.protobuf.MessageLite
import kotlinx.coroutines.test.TestScope
import kotlinx.coroutines.test.advanceUntilIdle
import kotlinx.coroutines.test.runTest
import org.junit.Test
import org.junit.Assert.assertEquals

class VoicePipelineTest {
    fun TestScope.createPipeline(
        voiceOutput: StubVoiceOutput = StubVoiceOutput(),
        sendMessage: suspend (MessageLite) -> Unit = {},
        listeningChanged: (Boolean) -> Unit = {},
        stateChanged: (EspHomeState) -> Unit = {},
        ended: suspend (continueConversation: Boolean) -> Unit = {}
    ) = VoicePipeline(
        scope = this,
        voiceOutput = voiceOutput,
        sendMessage = sendMessage,
        listeningChanged = listeningChanged,
        stateChanged = stateChanged,
        ended = ended
    )

    @Test
    fun should_fire_changed_callbacks_on_start() = runTest {
        var listeningChangedCalled = false
        var stateChangedCalled = false
        val pipeline = createPipeline(
            listeningChanged = { listeningChangedCalled = true },
            stateChanged = { stateChangedCalled = true }
        )

        pipeline.start()

        assert(listeningChangedCalled)
        assert(stateChangedCalled)
    }

    @Test
    fun should_send_start_request() = runTest {
        val sentMessages = mutableListOf<MessageLite>()
        val pipeline = createPipeline(sendMessage = { sentMessages.add(it) })
        val wakeWord = "Okay Nabu"

        pipeline.start(wakeWord)

        assert(sentMessages.count() == 1)
        val sentMessage = sentMessages.first()
        assert(sentMessage is VoiceAssistantRequest)
        assert((sentMessage as VoiceAssistantRequest).wakeWordPhrase == wakeWord)
        assert(sentMessage.start)
    }

    @Test
    fun start_request_asks_for_unity_gain() = runTest {
        // Home Assistant 2026.12 multiplies the satellite's audio by its volume_multiplier;
        // unset, that is 0.0 and every run is heard as silence.
        val sentMessages = mutableListOf<MessageLite>()
        val pipeline = createPipeline(sendMessage = { sentMessages.add(it) })

        pipeline.start("Okay Nabu", micOpen = false)

        val request = sentMessages.single() as VoiceAssistantRequest
        assert(request.hasAudioSettings())
        assertEquals(1f, request.audioSettings.volumeMultiplier, 0f)
        assertEquals(0, request.audioSettings.noiseSuppressionLevel)
        assertEquals(0, request.audioSettings.autoGain)
    }

    @Test
    fun sent_audio_is_the_audio_heard_after_the_wake_sound() = runTest {
        val sentMessages = mutableListOf<MessageLite>()
        val pipeline = createPipeline(sendMessage = { sentMessages.add(it) })
        val heard = List(4) { n -> ByteString.copyFrom(ByteArray(320) { (it * 3 + n).toByte() }) }

        pipeline.start("Okay Nabu", micOpen = false)
        // The wake sound plays: nothing heard yet is sent.
        pipeline.processMicAudio(ByteString.copyFrom(ByteArray(320) { 9 }))
        pipeline.openMic()
        pipeline.processMicAudio(heard[0])
        pipeline.handleEvent(voiceAssistantEventResponse { eventType = VoiceAssistantEvent.VOICE_ASSISTANT_RUN_START })
        heard.drop(1).forEach { pipeline.processMicAudio(it) }

        val sent = sentMessages.filterIsInstance<VoiceAssistantAudio>().map { it.data }
        assertEquals(heard, sent)
    }

    @Test
    fun no_words_heard_says_so() = runTest {
        val texts = mutableListOf<String>()
        var state: EspHomeState = Listening
        val pipeline = VoicePipeline(
            scope = this, voiceOutput = StubVoiceOutput(), sendMessage = {}, listeningChanged = {},
            stateChanged = { state = it }, ended = {}, textChanged = { texts.add(it) },
        )
        pipeline.start()
        pipeline.handleEvent(voiceAssistantEventResponse { eventType = VoiceAssistantEvent.VOICE_ASSISTANT_RUN_START })

        pipeline.handleEvent(voiceAssistantEventResponse {
            eventType = VoiceAssistantEvent.VOICE_ASSISTANT_ERROR
            data += voiceAssistantEventData { name = "code"; value = "stt-no-text-recognized" }
            data += voiceAssistantEventData { name = "message"; value = "No text recognized" }
        })

        assertEquals(listOf("Sorry, I didn't catch that"), texts)
        assertEquals(VoiceError("No text recognized"), state)
    }

    @Test
    fun another_error_keeps_the_page_s_own_words() = runTest {
        val texts = mutableListOf<String>()
        val pipeline = VoicePipeline(
            scope = this, voiceOutput = StubVoiceOutput(), sendMessage = {}, listeningChanged = {},
            stateChanged = {}, ended = {}, textChanged = { texts.add(it) },
        )
        pipeline.start()
        pipeline.handleEvent(voiceAssistantEventResponse {
            eventType = VoiceAssistantEvent.VOICE_ASSISTANT_ERROR
            data += voiceAssistantEventData { name = "code"; value = "intent-failed" }
        })

        assert(texts.isEmpty())
    }

    @Test
    fun should_buffer_audio_received_before_running() = runTest {
        val sentMessages = mutableListOf<MessageLite>()
        val pipeline = createPipeline(sendMessage = { sentMessages.add(it) })
        val audioData = List(3) { ByteString.copyFrom(byteArrayOf(it.toByte())) }

        // Should buffer the audio, and not send it, until a VOICE_ASSISTANT_RUN_START event is received
        audioData.take(2).forEach {
            pipeline.processMicAudio(it)
        }

        assert(sentMessages.isEmpty())

        pipeline.handleEvent(voiceAssistantEventResponse {
            eventType = VoiceAssistantEvent.VOICE_ASSISTANT_RUN_START
        })

        // Should now send the buffered audio with the new audio
        pipeline.processMicAudio(audioData[2])

        assert(sentMessages.count() == 3)
        for (i in 0 until 3) {
            assert((sentMessages[i] as VoiceAssistantAudio).data == audioData[i])
        }
    }

    @Test
    fun should_handle_restart() = runTest {
        val sentMessages = mutableListOf<MessageLite>()
        var listening = true
        var state: EspHomeState = Listening
        val pipeline = createPipeline(
            sendMessage = { sentMessages.add(it) },
            listeningChanged = { listening = it },
            stateChanged = { state = it }
        )

        val audioData = List(3) { ByteString.copyFrom(byteArrayOf(it.toByte())) }

        // Should buffer the audio
        audioData.take(2).forEach {
            pipeline.processMicAudio(it)
        }

        // Should drop all buffered audio
        pipeline.handleEvent(voiceAssistantEventResponse {
            eventType = VoiceAssistantEvent.VOICE_ASSISTANT_RUN_END
        })

        // Should restart cleanly with new audio
        pipeline.handleEvent(voiceAssistantEventResponse {
            eventType = VoiceAssistantEvent.VOICE_ASSISTANT_RUN_START
        })
        pipeline.processMicAudio(audioData[2])

        assertEquals(true, listening)
        assertEquals(Listening, state)
        assertEquals(1, sentMessages.size)
        assertEquals(audioData[2], (sentMessages[0] as VoiceAssistantAudio).data)
    }

    @Test
    fun when_continue_conversation_is_true_should_fire_ended_with_continueConversation() = runTest {
        var continueConversation: Boolean? = null
        val pipeline = createPipeline(ended = { continueConversation = it })

        pipeline.handleEvent(voiceAssistantEventResponse {
            eventType = VoiceAssistantEvent.VOICE_ASSISTANT_INTENT_END
            data += voiceAssistantEventData { name = "continue_conversation"; value = "1" }
        })
        pipeline.handleEvent(voiceAssistantEventResponse {
            eventType = VoiceAssistantEvent.VOICE_ASSISTANT_RUN_END
        })

        assert(continueConversation == true)
    }

    @Test
    fun when_tts_start_streaming_is_true_should_stream_tts() = runTest {
        val ttsStreamUrl = "tts_stream"
        val notTtsStreamUrl = "not_tts_stream"
        var playbackUrl: String? = null
        val pipeline = createPipeline(
            voiceOutput = object : StubVoiceOutput() {
                override fun playTTS(ttsUrl: String, onCompletion: () -> Unit) {
                    playbackUrl = ttsUrl
                }
            }
        )

        pipeline.handleEvent(voiceAssistantEventResponse {
            eventType = VoiceAssistantEvent.VOICE_ASSISTANT_RUN_START
            data += voiceAssistantEventData { name = "url"; value = ttsStreamUrl }
        })
        pipeline.handleEvent(voiceAssistantEventResponse {
            eventType = VoiceAssistantEvent.VOICE_ASSISTANT_INTENT_PROGRESS
            data += voiceAssistantEventData { name = "tts_start_streaming"; value = "1" }
        })
        pipeline.handleEvent(voiceAssistantEventResponse {
            eventType = VoiceAssistantEvent.VOICE_ASSISTANT_TTS_END
            data += voiceAssistantEventData { name = "url"; value = notTtsStreamUrl }
        })

        assert(playbackUrl == ttsStreamUrl)
    }

    @Test
    fun when_tts_start_streaming_not_received_should_not_stream_tts() = runTest {
        val ttsStreamUrl = "tts_stream"
        val notTtsStreamUrl = "not_tts_stream"
        var playbackUrl: String? = null
        val pipeline = createPipeline(
            voiceOutput = object : StubVoiceOutput() {
                override fun playTTS(ttsUrl: String, onCompletion: () -> Unit) {
                    playbackUrl = ttsUrl
                }
            }
        )

        pipeline.handleEvent(voiceAssistantEventResponse {
            eventType = VoiceAssistantEvent.VOICE_ASSISTANT_RUN_START
            data += voiceAssistantEventData { name = "url"; value = ttsStreamUrl }
        })
        pipeline.handleEvent(voiceAssistantEventResponse {
            eventType = VoiceAssistantEvent.VOICE_ASSISTANT_INTENT_PROGRESS
        })
        pipeline.handleEvent(voiceAssistantEventResponse {
            eventType = VoiceAssistantEvent.VOICE_ASSISTANT_TTS_END
            data += voiceAssistantEventData { name = "url"; value = notTtsStreamUrl }
        })

        assert(playbackUrl == notTtsStreamUrl)
    }

    @Test
    fun when_tts_not_played_should_call_ended_on_pipeline_end() = runTest {
        var ended = false
        val pipeline = createPipeline(ended = { ended = true })

        pipeline.handleEvent(voiceAssistantEventResponse {
            eventType = VoiceAssistantEvent.VOICE_ASSISTANT_RUN_END
        })

        assertEquals(true, ended)
    }

    @Test
    fun when_tts_played_should_call_ended_on_tts_end() = runTest {
        var ended = false
        var playerCompletion: () -> Unit = {}
        val pipeline = createPipeline(
            voiceOutput = object : StubVoiceOutput() {
                override fun playTTS(ttsUrl: String, onCompletion: () -> Unit) {
                    playerCompletion = onCompletion
                }
            },
            ended = { ended = true }
        )

        // Should change the pipeline state to Responding
        pipeline.handleEvent(voiceAssistantEventResponse {
            eventType = VoiceAssistantEvent.VOICE_ASSISTANT_TTS_START
        })

        assertEquals(Responding, pipeline.state)

        // Start TTS playback
        pipeline.handleEvent(voiceAssistantEventResponse {
            eventType = VoiceAssistantEvent.VOICE_ASSISTANT_TTS_END
            data += voiceAssistantEventData { name = "url"; value = "tts_stream" }
        })

        pipeline.handleEvent(voiceAssistantEventResponse {
            eventType = VoiceAssistantEvent.VOICE_ASSISTANT_RUN_END
        })

        // Pipeline should not end on VOICE_ASSISTANT_RUN_END if tts playback hasn't ended yet
        assertEquals(Responding, pipeline.state)
        assertEquals(false, ended)

        // End TTS playback
        playerCompletion()
        advanceUntilIdle()

        // Now pipeline should end
        assertEquals(true, ended)
    }

    @Test
    fun when_stopped_whilst_running_should_send_pipeline_stop_event() = runTest {
        val sentMessages = mutableListOf<MessageLite>()
        var listening = true
        var state: EspHomeState = Listening
        val pipeline = createPipeline(
            sendMessage = { sentMessages.add(it) },
            listeningChanged = { listening = it },
            stateChanged = { state = it }
        )

        // Should change the pipeline state to Responding
        pipeline.handleEvent(voiceAssistantEventResponse {
            eventType = VoiceAssistantEvent.VOICE_ASSISTANT_RUN_START
        })

        pipeline.stop()

        assertEquals(false, listening)
        assertEquals(Connected, state)
        assertEquals(1, sentMessages.size)
        assert(sentMessages[0] is VoiceAssistantRequest && !(sentMessages[0] as VoiceAssistantRequest).start)

        // Should not send any messages if the pipeline is already stopped
        pipeline.stop()
        assertEquals(1, sentMessages.size)
    }

    @Test
    fun when_stopped_whilst_tts_playing_should_send_announce_finished_event() = runTest {
        val sentMessages = mutableListOf<MessageLite>()
        var listening = true
        var state: EspHomeState = Listening
        val pipeline = createPipeline(
            sendMessage = { sentMessages.add(it) },
            listeningChanged = { listening = it },
            stateChanged = { state = it }
        )

        // Should change the pipeline state to Responding
        pipeline.handleEvent(voiceAssistantEventResponse {
            eventType = VoiceAssistantEvent.VOICE_ASSISTANT_TTS_START
        })

        assertEquals(false, listening)
        assertEquals(Responding, state)

        pipeline.stop()

        assertEquals(false, listening)
        assertEquals(Connected, state)
        assertEquals(1, sentMessages.size)
        assert(sentMessages[0] is VoiceAssistantAnnounceFinished)

        // Should not send any messages if the pipeline is already stopped
        pipeline.stop()
        assertEquals(1, sentMessages.size)
    }

    @Test
    fun should_play_error_sound_on_pipeline_error() = runTest {
        var errorPlayed = false
        val pipeline = createPipeline(
            voiceOutput = object : StubVoiceOutput() {
                override suspend fun playErrorSound(onCompletion: () -> Unit) {
                    errorPlayed = true
                }
            }
        )

        // Should play the error sound
        pipeline.handleEvent(voiceAssistantEventResponse {
            eventType = VoiceAssistantEvent.VOICE_ASSISTANT_ERROR
        })

        assert(errorPlayed)
    }
}