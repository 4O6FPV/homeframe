package app.homeframe.tv

import android.util.Log
import kotlinx.coroutines.flow.MutableSharedFlow
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import okhttp3.Call
import okhttp3.Callback
import okhttp3.MediaType.Companion.toMediaType
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.RequestBody.Companion.toRequestBody
import okhttp3.Response
import java.io.IOException
import java.util.concurrent.TimeUnit
import kotlin.coroutines.resume

/**
 * Voice search on the TV (the server's /api/voice, backend api/voice.py): the mic button in
 * music search asks the voice satellite in this TV's room to chime and listen, and the words
 * it heard come back for the search box. Only on a press (the button, or the remote's own
 * Search key while a music search is open); the remote's Assistant button stays Google's.
 */
object VoiceSearch {
    private const val TAG = "VoiceSearch"
    private val http = OkHttpClient.Builder().callTimeout(25, TimeUnit.SECONDS).addInterceptor(DemoNet).build()

    /** How many music search panes are on screen: the Search key is theirs only then. */
    @Volatile var panesOpen = 0
    /** The remote's Search key, pressed while a music search is open. */
    val keyPresses = MutableSharedFlow<Unit>(extraBufferCapacity = 1)

    /** A listen's end: the words, or what to say instead. */
    sealed interface Heard {
        data class Words(val text: String) : Heard
        data class Failed(val message: String, val code: String) : Heard
        data object Stopped : Heard
    }

    /** The server's answer, read (VoiceSearchTest). */
    fun parse(status: Int, body: String?): Heard = runCatching {
        val o = json.parseToJsonElement(body ?: "").jsonObject
        if (status in 200..299) {
            val text = o["text"]?.jsonPrimitive?.contentOrNull?.trim().orEmpty()
            if (text.isEmpty()) Heard.Failed("Didn't catch that", "nothing_heard") else Heard.Words(text)
        } else {
            val detail = o["detail"]?.let { runCatching { it.jsonObject }.getOrNull() } ?: o
            val code = detail["code"]?.jsonPrimitive?.contentOrNull ?: "failed"
            if (code == "cancelled") Heard.Stopped
            else Heard.Failed(detail["error"]?.jsonPrimitive?.contentOrNull ?: "Voice search isn't working", code)
        }
    }.getOrElse { Heard.Failed(if (status in 200..299) "Didn't catch that" else "Voice search isn't working", "failed") }

    @Volatile private var running: Call? = null

    /** Listen once; cancelling the coroutine (or [cancel]) stops the speaker too. */
    suspend fun listen(): Heard {
        if (Prefs.hubUrl.isEmpty()) return Heard.Failed("Not connected to the server", "not_connected")
        val req = Request.Builder().url(Prefs.hubUrl + "/api/voice/listen").header("x-device-token", Prefs.tvToken)
            .post("""{"surface":"tv"}""".toRequestBody("application/json".toMediaType())).build()
        val call = http.newCall(req)
        running = call
        return try {
            suspendCancellableCoroutine { cont ->
                cont.invokeOnCancellation { call.cancel(); stopOnServer() }
                call.enqueue(object : Callback {
                    override fun onFailure(call: Call, e: IOException) {
                        if (cont.isActive) cont.resume(if (call.isCanceled()) Heard.Stopped else Heard.Failed("The server isn't answering", "not_connected"))
                    }
                    override fun onResponse(call: Call, response: Response) {
                        val heard = response.use { parse(it.code, it.body?.string()) }
                        if (cont.isActive) cont.resume(heard)
                    }
                })
            }
        } finally {
            if (running === call) running = null
        }
    }

    /** The press again or Back: drop the listen, and have the server stop the speaker. */
    fun cancel() {
        val call = running ?: return
        running = null
        call.cancel()
        stopOnServer()
    }

    private fun stopOnServer() {
        if (Prefs.hubUrl.isEmpty()) return
        val req = Request.Builder().url(Prefs.hubUrl + "/api/voice/cancel").header("x-device-token", Prefs.tvToken)
            .post("{}".toRequestBody("application/json".toMediaType())).build()
        http.newCall(req).enqueue(object : Callback {
            override fun onFailure(call: Call, e: IOException) { Log.w(TAG, "cancel: ${e.message}") }
            override fun onResponse(call: Call, response: Response) { response.close() }
        })
    }
}
