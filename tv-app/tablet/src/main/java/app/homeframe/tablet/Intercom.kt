package app.homeframe.tablet

import android.annotation.SuppressLint
import android.content.Context
import android.media.AudioAttributes
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.os.Bundle
import android.speech.tts.TextToSpeech
import android.util.Log
import app.homeframe.tablet.speaker.SpeakerFocus
import app.homeframe.tablet.voice.VoiceSatellite
import kotlinx.serialization.json.JsonObject
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString
import okio.ByteString.Companion.toByteString
import java.io.ByteArrayOutputStream
import java.util.concurrent.TimeUnit

/**
 * The tablet's side of an intercom call (backend intercom/calls.py). The page draws
 * the call (runtime/intercom.js); this does the audio, following the same
 * `intercom` directive the page gets:
 *
 * - **live**: the microphone (voice-communication tuning, so Android's echo
 *   cancellation is on) up `WS /api/intercom/ws?call=…` in 20 ms frames of 16 kHz
 *   PCM16, and the other end's frames out of the speaker. The voice satellite's
 *   wake word is paused and a sleep sound ducked until it ends.
 * - **recording** (a message to a room's speaker): the microphone into memory, up
 *   to 20 s; **sending**: that, as a WAV, to `POST …/calls/{id}/clip`.
 * - **ended** with a reply: the reply spoken, once.
 *
 * Nothing is kept: frames go to the socket, a message to the server and is gone.
 */
object Intercom {
    private const val TAG = "HfIntercom"
    const val RATE = 16_000
    /** 20 ms of 16 kHz mono PCM16. */
    const val FRAME_BYTES = RATE / 50 * 2
    const val MAX_MESSAGE_BYTES = RATE * 2 * 20

    private val http = OkHttpClient.Builder().pingInterval(15, TimeUnit.SECONDS).build()

    @Volatile private var liveId: String? = null
    private var socket: WebSocket? = null
    private var micThread: Thread? = null
    private var track: AudioTrack? = null
    @Volatile private var recordingId: String? = null
    private var message = ByteArrayOutputStream()
    private var spokenFor: String? = null
    private var tts: TextToSpeech? = null
    private var savedMode: Int? = null

    /** The `call` of an `intercom` directive, with where and as whom to send. */
    @Synchronized
    fun follow(ctx: Context, call: JsonObject, server: String, token: String) {
        val step = IntercomPlan.step(call, liveId, recordingId) ?: return
        val id = call.str("id") ?: return
        val app = ctx.applicationContext
        when (step) {
            IntercomPlan.Step.START_LIVE -> startLive(app, id, server, token)
            IntercomPlan.Step.START_RECORDING -> startRecording(app, id)
            IntercomPlan.Step.SEND_RECORDING -> sendRecording(id, server, token)
            IntercomPlan.Step.STOP -> {
                stopAll(app)
                call.str("reply")?.takeIf { call.str("role") == "caller" && spokenFor != id }?.let {
                    spokenFor = id
                    speak(app, it)
                }
            }
        }
    }

    private fun holdAudio(ctx: Context, on: Boolean) {
        VoiceSatellite.intercomHolds(on)
        SpeakerFocus.hold(SpeakerFocus.Hold.INTERCOM, on)
        SleepPlayer.duck(on)
        val am = ctx.getSystemService(AudioManager::class.java) ?: return
        runCatching {
            if (on) {
                if (savedMode == null) savedMode = am.mode
                am.mode = AudioManager.MODE_IN_COMMUNICATION
                @Suppress("DEPRECATION")
                am.isSpeakerphoneOn = true
            } else {
                savedMode?.let { am.mode = it }
                savedMode = null
                @Suppress("DEPRECATION")
                am.isSpeakerphoneOn = false
            }
        }
    }

    @SuppressLint("MissingPermission") // RECORD_AUDIO is granted at install, as the satellite's
    private fun openMic(): AudioRecord? {
        val min = AudioRecord.getMinBufferSize(RATE, AudioFormat.CHANNEL_IN_MONO, AudioFormat.ENCODING_PCM_16BIT)
        val record = runCatching {
            AudioRecord(MediaRecorder.AudioSource.VOICE_COMMUNICATION, RATE, AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT, maxOf(min, FRAME_BYTES * 4))
        }.getOrNull() ?: return null
        if (record.state != AudioRecord.STATE_INITIALIZED) { record.release(); return null }
        return record
    }

    private fun startLive(ctx: Context, id: String, server: String, token: String) {
        stopAll(ctx)
        liveId = id
        holdAudio(ctx, true)
        // In communication mode the call stream is what the other end is heard at.
        MediaVolume.callStarting(ctx)
        val out = AudioTrack.Builder()
            .setAudioAttributes(AudioAttributes.Builder().setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
                .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build())
            .setAudioFormat(AudioFormat.Builder().setSampleRate(RATE).setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                .setChannelMask(AudioFormat.CHANNEL_OUT_MONO).build())
            .setBufferSizeInBytes(FRAME_BYTES * 8)
            .setTransferMode(AudioTrack.MODE_STREAM)
            .build()
        out.play()
        track = out
        val url = Urls.intercom(server, id)
        socket = http.newWebSocket(
            Request.Builder().url(url).header("X-Panel-Token", token).build(),
            object : WebSocketListener() {
                override fun onOpen(webSocket: WebSocket, response: Response) {
                    Log.i(TAG, "call audio open")
                    startMicPump(webSocket, id)
                }
                override fun onMessage(webSocket: WebSocket, bytes: ByteString) {
                    if (liveId == id) runCatching { out.write(bytes.toByteArray(), 0, bytes.size) }
                }
                override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) {
                    Log.w(TAG, "call audio failed (${t.javaClass.simpleName})")
                }
            },
        )
    }

    private fun startMicPump(webSocket: WebSocket, id: String) {
        val mic = openMic() ?: run { Log.w(TAG, "the microphone would not open; listening only"); return }
        micThread = Thread({
            val frame = ByteArray(FRAME_BYTES)
            try {
                mic.startRecording()
                while (liveId == id) {
                    val read = mic.read(frame, 0, frame.size)
                    if (read > 0) webSocket.send(frame.toByteString(0, read))
                }
            } catch (e: Exception) {
                Log.w(TAG, "microphone stopped (${e.javaClass.simpleName})")
            } finally {
                runCatching { mic.stop() }
                mic.release()
            }
        }, "intercom-mic").apply { isDaemon = true; start() }
    }

    private fun startRecording(ctx: Context, id: String) {
        stopAll(ctx)
        recordingId = id
        message = ByteArrayOutputStream()
        holdAudio(ctx, true)
        val mic = openMic() ?: run { Log.w(TAG, "the microphone would not open"); return }
        micThread = Thread({
            val frame = ByteArray(FRAME_BYTES)
            try {
                mic.startRecording()
                while (recordingId == id && message.size() < MAX_MESSAGE_BYTES) {
                    val read = mic.read(frame, 0, frame.size)
                    if (read > 0) synchronized(this) { message.write(frame, 0, read) }
                }
            } finally {
                runCatching { mic.stop() }
                mic.release()
            }
        }, "intercom-message").apply { isDaemon = true; start() }
    }

    private fun sendRecording(id: String, server: String, token: String) {
        recordingId = null
        micThread?.join(500)
        val pcm = synchronized(this) { message.toByteArray() }
        message = ByteArrayOutputStream()
        val wav = Wav.of(pcm, RATE)
        Thread({
            runCatching {
                val req = Request.Builder().url(Urls.intercomClip(server, id)).header("X-Panel-Token", token)
                    .post(wav.toRequestBody("audio/wav".toMediaType())).build()
                http.newCall(req).execute().use { Log.i(TAG, "message sent (${it.code})") }
            }.onFailure { Log.w(TAG, "message not sent (${it.javaClass.simpleName})") }
        }, "intercom-send").apply { isDaemon = true; start() }
    }

    /** The reply, at the announcements level (it is a message to this tablet: [SoundLevels]). */
    private fun speak(ctx: Context, text: String) {
        val params = Bundle().apply {
            putFloat(TextToSpeech.Engine.KEY_PARAM_VOLUME, MediaVolume.levels.announcementsGain())
        }
        val engine = tts
        if (engine != null) { engine.speak(text, TextToSpeech.QUEUE_FLUSH, params, "intercom-reply"); return }
        tts = TextToSpeech(ctx) { status ->
            if (status == TextToSpeech.SUCCESS) tts?.speak(text, TextToSpeech.QUEUE_FLUSH, params, "intercom-reply")
        }
    }

    private fun stopAll(ctx: Context) {
        val wasHolding = liveId != null || recordingId != null
        liveId = null
        recordingId = null
        socket?.close(1000, null)
        socket = null
        micThread?.join(300)
        micThread = null
        track?.let { runCatching { it.stop() }; it.release() }
        track = null
        if (wasHolding) holdAudio(ctx, false)
    }

    /** Whether a call or a message has the microphone now (for the heartbeat). */
    val busy: Boolean get() = liveId != null || recordingId != null
}

/** What a directive means for the audio, given what runs now. Pure, for the tests. */
object IntercomPlan {
    enum class Step { START_LIVE, START_RECORDING, SEND_RECORDING, STOP }

    fun step(call: JsonObject, liveId: String?, recordingId: String?): Step? {
        val id = call.str("id") ?: return null
        val state = call.str("state")
        val caller = call.str("role") == "caller"
        val walkie = call.str("mode") == "walkie"
        return when {
            state == "live" && !walkie -> if (liveId == id) null else Step.START_LIVE
            state == "recording" && walkie && caller -> if (recordingId == id) null else Step.START_RECORDING
            state == "sending" && walkie && caller -> if (recordingId == id) Step.SEND_RECORDING else null
            state == "ended" -> Step.STOP
            // Ringing, waiting for a reply: nothing to do with audio.
            else -> null
        }
    }
}

/** A mono PCM16 WAV around [pcm]. Pure. */
object Wav {
    fun of(pcm: ByteArray, rate: Int): ByteArray {
        val out = java.nio.ByteBuffer.allocate(44 + pcm.size).order(java.nio.ByteOrder.LITTLE_ENDIAN)
        out.put("RIFF".toByteArray()); out.putInt(36 + pcm.size); out.put("WAVE".toByteArray())
        out.put("fmt ".toByteArray()); out.putInt(16); out.putShort(1); out.putShort(1)
        out.putInt(rate); out.putInt(rate * 2); out.putShort(2); out.putShort(16)
        out.put("data".toByteArray()); out.putInt(pcm.size); out.put(pcm)
        return out.array()
    }
}
