package app.homeframe.tablet

import android.content.Context
import android.graphics.Bitmap
import android.hardware.camera2.CameraManager
import android.media.Image
import android.os.Handler
import android.os.HandlerThread
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import kotlinx.serialization.json.JsonObject
import okhttp3.OkHttpClient
import okhttp3.Request
import okhttp3.Response
import okhttp3.WebSocket
import okhttp3.WebSocketListener
import okio.ByteString.Companion.toByteString
import java.io.ByteArrayOutputStream
import java.util.concurrent.TimeUnit

/**
 * The tablet's front camera in a live intercom call (#242, backend intercom/calls.py
 * `_tablet_camera`). The page draws the call and cannot have the camera (a WebView is
 * given none, and the app's own camera users would fight it), so the app does this
 * part, following the same `intercom` directive [Intercom] follows for the audio:
 *
 * - The call's view says `video: {send, native, off}`: this end shows its camera (the
 *   household turned that on for this tablet, the call is live and was not answered by
 *   itself), and the person has not turned it off. Then, and only with the kiosk in
 *   front (the page is what says "Your camera is on"), [CallCameraPlan] says start.
 * - The call's picture socket first (`WS /api/intercom/video?call=…&send=1`); the
 *   camera opens when the server has taken it and closes the moment it ends, so the
 *   camera is never open without a live call on the other side of it.
 * - One owner of the camera at a time ([CameraHandover]): the security-camera stream,
 *   face wake, the motion sensor and people counting let go first and come back after.
 * - A picture about eight times a second: upright for however the tablet is held, no
 *   wider than 640, JPEG. Not mirrored: the other end sees the room as it is. Every
 *   other one is also handed to the page, which shows it mirrored as the person's own
 *   picture ([CallCameraPage]).
 * - Without the camera permission the person is asked once a call, there and then;
 *   a device owner tablet grants it to itself instead ([Lockdown.grantCamera]);
 *   refused, the page says the call is sound only and why.
 *
 * Nothing is kept: a picture goes to the socket and the page, and is gone.
 */
object CallCamera {
    private const val TAG = "HfCallCamera"
    /** As the wall's page sends them (frontend runtime/intercom-video.js). */
    const val PICTURE_EVERY_MS = 125L
    const val JPEG_QUALITY = 60
    /** The server takes no bigger picture (intercom/calls.py MAX_PICTURE_BYTES). */
    const val MAX_PICTURE_BYTES = 256 * 1024
    /** More than this waiting to be sent: the link is slow, and a picture is skipped. */
    private const val BACKLOG_BYTES = 256 * 1024L
    /** The camera may be busy for a moment while the others let go: a few tries, then sound only. */
    private val OPEN_TRIES_MS = longArrayOf(0, 1_500, 3_000, 6_000)

    private val thread by lazy { HandlerThread("hf-call-camera").apply { start() } }
    /** The call-camera thread: every field below, the camera's callbacks and its frames. */
    private val handler by lazy { Handler(thread.looper) }
    private val main by lazy { Handler(Looper.getMainLooper()) }
    private val http by lazy { OkHttpClient.Builder().pingInterval(15, TimeUnit.SECONDS).build() }

    /**
     * The security-camera stream stands down (true) or may run again (false): the
     * service's, which owns the streamer ([CameraStreamer.hold]).
     */
    @Volatile var streamHold: ((Boolean) -> Unit)? = null
    @Volatile private var front: Boolean? = null

    private class Last(val app: Context, val call: JsonObject, val server: String, val token: String)

    private var last: Last? = null
    private var activeId: String? = null
    private var askedId: String? = null
    private var socket: WebSocket? = null
    private var camera: OwnFaceCamera? = null
    private var attempt = 0
    private var lastSentAt = 0L
    private var sent = 0L
    private var bitmap: Bitmap? = null
    private var pixels: IntArray? = null
    private var yBuf = ByteArray(0)
    private var uBuf = ByteArray(0)
    private var vBuf = ByteArray(0)
    private val jpeg = ByteArrayOutputStream(64 * 1024)
    private val retry = Runnable { activeId?.let { openCamera(it) } }

    private val handover = CameraHandover(
        standDown = {
            // Face wake, the motion sensor and counting first (the stream's end would
            // otherwise hand them the camera), then the stream.
            FaceSense.callHolds(true)
            streamHold?.invoke(true)
        },
        resume = {
            streamHold?.invoke(false)
            FaceSense.callHolds(false)
        },
    )

    /** The tablet has a front camera (the report's `intercom_camera`). Asked once. */
    fun available(ctx: Context): Boolean = front ?: runCatching {
        ctx.getSystemService(CameraManager::class.java)?.let { FaceSense.frontId(it) } != null
    }.getOrDefault(false).also { front = it }

    /** The `call` of an `intercom` directive, with where and as whom to send. */
    fun follow(ctx: Context, call: JsonObject, server: String, token: String) {
        val app = ctx.applicationContext
        handler.post {
            // Another call's news (a second one ringing) is not this call's.
            val id = call.str("id")
            if (activeId != null && id != activeId && !CallCameraPlan.wanted(call)) return@post
            last = Last(app, call, server, token)
            apply()
        }
    }

    /** Something the plan reads changed: the kiosk came to the front or left it, the tablet got hot. */
    fun refresh() { handler.post { apply() } }

    private fun apply() {
        val l = last ?: return
        val id = l.call.str("id") ?: return
        val step = CallCameraPlan.step(
            l.call, activeId, askedId,
            foreground = Panel.foreground, hot = Panel.cameraHot,
            // A device owner grants itself the camera rather than ask (#242).
            permitted = CameraStreamer.permitted(l.app) || Lockdown.grantCamera(l.app),
        )
        when (step) {
            CallCameraPlan.Step.START -> start(l, id)
            CallCameraPlan.Step.STOP -> stop(tell = true)
            CallCameraPlan.Step.ASK -> {
                askedId = id
                Log.i(TAG, "asking for the camera")
                main.post {
                    val host = Panel.host
                    if (host == null) refresh() else host.askCamera { refresh() }
                }
            }
            CallCameraPlan.Step.DENIED -> tell(id, CallCameraPage.DENIED)
            null -> {}
        }
    }

    private fun start(l: Last, id: String) {
        stop(tell = false)
        activeId = id
        attempt = 0
        sent = 0
        val request = Request.Builder().url(Urls.intercomVideo(l.server, id)).header("X-Panel-Token", l.token).build()
        socket = http.newWebSocket(request, object : WebSocketListener() {
            override fun onOpen(webSocket: WebSocket, response: Response) {
                handler.post { if (socket === webSocket && activeId == id) openCamera(id) }
            }
            override fun onClosing(webSocket: WebSocket, code: Int, reason: String) = over(webSocket)
            override fun onClosed(webSocket: WebSocket, code: Int, reason: String) = over(webSocket)
            override fun onFailure(webSocket: WebSocket, t: Throwable, response: Response?) = over(webSocket)

            /** The server ended it, or the link is gone: no camera without it, and not again for this view. */
            private fun over(webSocket: WebSocket) {
                handler.post {
                    if (socket !== webSocket) return@post
                    if (last?.call?.str("id") == id) last = null
                    stop(tell = true)
                }
            }
        })
    }

    private fun openCamera(id: String) {
        val l = last ?: return
        if (activeId != id || camera != null) return
        handover.take()
        camera = OwnFaceCamera.open(
            l.app, handler, fps = 10,
            onFrame = { image, rotation -> frame(id, image, rotation) },
            // Reported while opening too (before `camera` is set): handled after it.
            onFailed = { reason -> handler.post { failed(id, reason) } },
        )
    }

    private fun failed(id: String, reason: String) {
        if (activeId != id) return
        camera?.close()
        camera = null
        attempt += 1
        if (attempt < OPEN_TRIES_MS.size) {
            handler.postDelayed(retry, OPEN_TRIES_MS[attempt] - OPEN_TRIES_MS[attempt - 1])
        } else {
            // The call goes on, sound only; the others get the camera back.
            Log.w(TAG, "the camera would not open ($reason); sound only")
            if (last?.call?.str("id") == id) last = null
            stop(tell = true)
        }
    }

    /** One frame from the camera, on the call-camera thread. Always closes [image]. */
    private fun frame(id: String, image: Image, rotation: Int) {
        try {
            val ws = socket
            val now = SystemClock.elapsedRealtime()
            if (activeId != id || ws == null || !CallFrame.due(now, lastSentAt)) return
            if (ws.queueSize() > BACKLOG_BYTES) return
            val planes = image.planes
            yBuf = copy(planes[0].buffer.duplicate(), yBuf)
            uBuf = copy(planes[1].buffer.duplicate(), uBuf)
            vBuf = copy(planes[2].buffer.duplicate(), vBuf)
            val picture = CallFrame.picture(
                yBuf, planes[0].rowStride, uBuf, vBuf, planes[1].rowStride, planes[1].pixelStride,
                image.width, image.height, rotation, into = pixels,
            ) ?: return
            pixels = picture.pixels
            var bmp = bitmap
            if (bmp == null || bmp.width != picture.width || bmp.height != picture.height) {
                bmp?.recycle()
                bmp = Bitmap.createBitmap(picture.width, picture.height, Bitmap.Config.ARGB_8888)
                bitmap = bmp
            }
            bmp!!.setPixels(picture.pixels, 0, picture.width, 0, 0, picture.width, picture.height)
            jpeg.reset()
            if (!bmp.compress(Bitmap.CompressFormat.JPEG, JPEG_QUALITY, jpeg)) return
            val bytes = jpeg.toByteArray()
            if (bytes.size > MAX_PICTURE_BYTES || !ws.send(bytes.toByteString())) return
            lastSentAt = now
            // The page says "Your camera is on" for as long as these keep coming.
            if (sent++ % 2 == 0L) tell(id, CallCameraPage.ON, bytes)
        } catch (e: Exception) {
            Log.w(TAG, "a picture was not sent (${e.javaClass.simpleName})")
        } finally {
            image.close()
        }
    }

    private fun stop(tell: Boolean) {
        val id = activeId ?: return
        activeId = null
        handler.removeCallbacks(retry)
        camera?.close()
        camera = null
        socket?.close(1000, null)
        socket = null
        bitmap?.recycle()
        bitmap = null
        pixels = null
        lastSentAt = 0
        handover.give()
        if (tell) tell(id, CallCameraPage.OFF)
        Log.i(TAG, "call camera closed")
    }

    private fun tell(id: String, state: String, picture: ByteArray? = null) {
        val js = CallCameraPage.script(id, state, picture) ?: return
        main.post { Panel.host?.runScript(js) }
    }

    private fun copy(buf: java.nio.ByteBuffer, into: ByteArray): ByteArray {
        val out = if (into.size < buf.remaining()) ByteArray(buf.remaining()) else into
        buf.get(out, 0, buf.remaining())
        return out
    }
}

/** What a call's view means for the camera, given what runs now. Pure, for the tests. */
object CallCameraPlan {
    enum class Step { START, STOP, ASK, DENIED }

    /**
     * This end's camera is to be shown in [call]: live (never ringing, and the server
     * never says `send` on a call that answered itself), the app's to send (`native`),
     * and not turned off by the person here.
     */
    fun wanted(call: JsonObject): Boolean {
        val video = call.obj("video") ?: return false
        return call.str("state") == "live" && call.str("mode") != "walkie" &&
            video.bool("send") == true && video.bool("native") == true && video.bool("off") != true
    }

    /**
     * [activeId]: the call the camera is held for now. [askedId]: the call the person
     * was last asked for the camera permission in (once a call, never while it rings).
     * [foreground]: the kiosk is in front, so its page can say the camera is on.
     */
    fun step(
        call: JsonObject, activeId: String?, askedId: String?,
        foreground: Boolean, hot: Boolean, permitted: Boolean,
    ): Step? {
        val id = call.str("id") ?: return null
        if (!wanted(call) || !foreground || hot) return if (activeId == id) Step.STOP else null
        return when {
            activeId == id -> null
            permitted -> Step.START
            askedId == id -> Step.DENIED
            else -> Step.ASK
        }
    }
}

/**
 * One owner of the front camera at a time. A call takes it: the others are stood down
 * once, before the call opens it; and gives it back: they resume once, after the call
 * closed it. Taking twice or giving what was not taken does nothing, so a call that
 * ends twice (its socket and its directive both say so) resumes the others once.
 */
class CameraHandover(private val standDown: () -> Unit, private val resume: () -> Unit) {
    var held = false; private set

    fun take() {
        if (held) return
        held = true
        standDown()
    }

    fun give() {
        if (!held) return
        held = false
        resume()
    }
}

/** A camera frame as the call's picture: upright, thinned to at most [MAX_WIDTH] wide. Pure. */
object CallFrame {
    const val MAX_WIDTH = 640

    class Picture(val width: Int, val height: Int, val pixels: IntArray)

    /** Whether the next picture is due: the camera runs faster than the call sends. */
    fun due(nowMs: Long, lastSentMs: Long, everyMs: Long = CallCamera.PICTURE_EVERY_MS): Boolean =
        lastSentMs == 0L || nowMs - lastSentMs >= everyMs

    /** Every how many pixels one is taken, so the upright picture is no wider than [maxWidth]. */
    fun step(width: Int, height: Int, rotation: Int, maxWidth: Int = MAX_WIDTH): Int {
        val across = if (rotation == 90 || rotation == 270) height else width
        return ((across + maxWidth - 1) / maxWidth).coerceAtLeast(1)
    }

    /**
     * A YUV_420_888 frame (its three planes as the camera gave them) turned [rotation]
     * degrees clockwise ([FaceFrame.rotation]) into ARGB. Not mirrored. [into] is used
     * again when it is the right size. Null for a frame that is not what it says.
     */
    fun picture(
        y: ByteArray, yRowStride: Int,
        u: ByteArray, v: ByteArray, uvRowStride: Int, uvPixelStride: Int,
        width: Int, height: Int, rotation: Int, maxWidth: Int = MAX_WIDTH, into: IntArray? = null,
    ): Picture? {
        if (width < 2 || height < 2 || yRowStride < width) return null
        if (y.size < yRowStride * (height - 1) + width) return null
        val uvLast = uvRowStride * ((height - 1) / 2) + ((width - 1) / 2) * uvPixelStride
        if (u.size <= uvLast || v.size <= uvLast) return null
        val s = step(width, height, rotation, maxWidth)
        val sw = width / s
        val sh = height / s
        val turned = rotation == 90 || rotation == 270
        val outW = if (turned) sh else sw
        val outH = if (turned) sw else sh
        if (outW < 2 || outH < 2) return null
        val px = if (into != null && into.size == outW * outH) into else IntArray(outW * outH)
        var i = 0
        for (oy in 0 until outH) for (ox in 0 until outW) {
            // Where (ox, oy) of the upright picture comes from in the thinned frame.
            val x: Int
            val yy: Int
            when (rotation) {
                90 -> { x = oy; yy = sh - 1 - ox }
                180 -> { x = sw - 1 - ox; yy = sh - 1 - oy }
                270 -> { x = sw - 1 - oy; yy = ox }
                else -> { x = ox; yy = oy }
            }
            val fx = x * s
            val fy = yy * s
            val uvi = (fy / 2) * uvRowStride + (fx / 2) * uvPixelStride
            px[i++] = PresenceFrame.argb(
                y[fy * yRowStride + fx].toInt() and 0xff, (u[uvi].toInt() and 0xff) - 128, (v[uvi].toInt() and 0xff) - 128,
            )
        }
        return Picture(outW, outH, px)
    }
}

/**
 * What the page is told of the camera (frontend runtime/intercom-video.js): a
 * `homeframe-call-camera` event with `{call, state, picture}`, and the last state in
 * `window.__hfCallCamera` for a page that was not listening yet. Pure.
 */
object CallCameraPage {
    const val ON = "on"
    const val OFF = "off"
    const val DENIED = "denied"
    private val ID = Regex("^[0-9A-Za-z_-]{1,64}$")

    /** The script, or null for an id that is not one (nothing from the server is pasted into a script unchecked). */
    fun script(callId: String, state: String, jpeg: ByteArray? = null): String? {
        if (!ID.matches(callId) || state !in setOf(ON, OFF, DENIED)) return null
        val picture = if (state == ON && jpeg != null) {
            ",picture:'data:image/jpeg;base64,${java.util.Base64.getEncoder().encodeToString(jpeg)}'"
        } else ""
        return "(function(){var d={call:'$callId',state:'$state'$picture};" +
            "window.__hfCallCamera={call:d.call,state:d.state};" +
            "window.dispatchEvent(new CustomEvent('homeframe-call-camera',{detail:d}))})()"
    }
}
