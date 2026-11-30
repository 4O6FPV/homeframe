package app.homeframe.tablet

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Bitmap
import android.media.Image
import android.os.Handler
import android.os.HandlerThread
import android.os.SystemClock
import android.util.Log
import com.google.mediapipe.framework.image.BitmapImageBuilder
import com.google.mediapipe.tasks.core.BaseOptions
import com.google.mediapipe.tasks.core.Delegate
import com.google.mediapipe.tasks.vision.core.RunningMode
import com.google.mediapipe.tasks.vision.objectdetector.ObjectDetector
import java.util.concurrent.atomic.AtomicBoolean

/**
 * People and dogs on the front camera ([PresenceWindow] for what is reported), with
 * MediaPipe Tasks' object detector and EfficientDet-Lite0 (int8, COCO; Apache-2.0, in
 * the app's assets: nothing is downloaded and nothing phones home). It reads the frames
 * [FaceSense] already takes: one camera, one session, for face wake, motion and
 * presence ([FaceSense.presence] keeps that camera open while presence runs). Frames
 * come only from our own low-rate camera, never from the security stream's session:
 * while the stream holds the camera presence does not look, and the report has no
 * `presence`.
 *
 * On the face thread a frame due for a look ([due], at the served `fps`) is shrunk to a
 * small upright picture in memory ([PresenceFrame]) and the camera's image is given
 * back at once; the detector runs on its own thread, so a slow tablet never holds up
 * face wake. A frame that comes while the last is still being looked at is skipped.
 * The picture is dropped after the look; nothing is stored or sent.
 */
@SuppressLint("StaticFieldLeak") // holds the application context only
object PresenceSense {
    private const val TAG = "HfPresence"
    private const val MODEL = "efficientdet_lite0.tflite"
    private const val RETRY_MS = 60_000L

    private val thread by lazy { HandlerThread("hf-presence").apply { start() } }
    private val handler by lazy { Handler(thread.looper) }

    @Volatile private var app: Context? = null
    @Volatile var config = PresenceConfig(); private set
    /** The counts changed: the service sends a report early. On the presence thread. */
    @Volatile var onChange: (() -> Unit)? = null
    private val window = PresenceWindow()
    private val busy = AtomicBoolean(false)

    // The face thread only.
    private var lastLook = Long.MIN_VALUE / 2
    private var yBuf = ByteArray(0)
    private var uBuf = ByteArray(0)
    private var vBuf = ByteArray(0)

    // The presence thread only.
    private var detector: ObjectDetector? = null
    private var failedAt = Long.MIN_VALUE / 2
    private var bitmap: Bitmap? = null

    fun init(ctx: Context) {
        if (app == null) app = ctx.applicationContext
    }

    fun configure(cfg: PresenceConfig) { config = cfg }

    /** A frame is due ([PresenceConfig.fps]) and the detector is free. On the face thread. */
    fun due(now: Long): Boolean = !busy.get() && now - lastLook >= config.intervalMs

    /**
     * Take what the detector needs from [image] (which the caller still owns and closes)
     * and look at it on the presence thread. On the face thread.
     */
    fun frame(image: Image, rotation: Int, now: Long) {
        lastLook = now
        val rgb = try {
            val planes = image.planes
            yBuf = copy(planes[0].buffer.duplicate(), yBuf)
            uBuf = copy(planes[1].buffer.duplicate(), uBuf)
            vBuf = copy(planes[2].buffer.duplicate(), vBuf)
            PresenceFrame.rgb(
                yBuf, planes[0].rowStride, uBuf, vBuf, planes[1].rowStride, planes[1].pixelStride,
                image.width, image.height, rotation,
            )
        } catch (e: Exception) {
            null
        } ?: return
        if (!busy.compareAndSet(false, true)) return
        handler.post {
            try { look(rgb, now) } finally { busy.set(false) }
        }
    }

    /** Presence stopped: forget the counts and free the detector. */
    fun stop() {
        handler.post {
            window.reset()
            runCatching { detector?.close() }
            detector = null
            bitmap?.recycle()
            bitmap = null
        }
    }

    /** `presence` in the report, or null: off, not looking, or no frame lately. */
    fun report(running: Boolean): PresenceReport? =
        if (!running) null else window.report(SystemClock.elapsedRealtime(), config.fps)

    private fun copy(buf: java.nio.ByteBuffer, into: ByteArray): ByteArray {
        val out = if (into.size < buf.remaining()) ByteArray(buf.remaining()) else into
        buf.get(out, 0, buf.remaining())
        return out
    }

    private fun look(rgb: PresenceFrame.Rgb, at: Long) {
        val det = detector() ?: return
        var bmp = bitmap
        if (bmp == null || bmp.width != rgb.width || bmp.height != rgb.height) {
            bmp?.recycle()
            bmp = Bitmap.createBitmap(rgb.width, rgb.height, Bitmap.Config.ARGB_8888)
            bitmap = bmp
        }
        bmp!!.setPixels(rgb.pixels, 0, rgb.width, 0, 0, rgb.width, rgb.height)
        val found = try {
            det.detect(BitmapImageBuilder(bmp).build()).detections().mapNotNull { d ->
                d.categories().maxByOrNull { it.score() }?.let { it.categoryName() to it.score() }
            }
        } catch (e: Exception) {
            Log.w(TAG, "detector failed (${e.javaClass.simpleName})")
            return
        }
        val (people, dogs) = PresenceCount.count(found)
        if (window.frame(people, dogs, rgb.luma, at, System.currentTimeMillis())) {
            Log.i(TAG, "presence changed: $people people, $dogs dogs")
            onChange?.invoke()
        }
    }

    /** The detector, made the first time it is needed; a failure is tried again after a minute. */
    private fun detector(): ObjectDetector? {
        detector?.let { return it }
        val ctx = app ?: return null
        val now = SystemClock.elapsedRealtime()
        if (now - failedAt < RETRY_MS) return null
        return try {
            val options = ObjectDetector.ObjectDetectorOptions.builder()
                .setBaseOptions(BaseOptions.builder().setModelAssetPath(MODEL).setDelegate(Delegate.CPU).build())
                .setRunningMode(RunningMode.IMAGE)
                .setScoreThreshold(PresenceCount.MIN_SCORE)
                .setCategoryAllowlist(listOf(PresenceCount.PERSON, PresenceCount.DOG))
                .setMaxResults(MAX_RESULTS)
                .build()
            ObjectDetector.createFromOptions(ctx, options).also { detector = it; Log.i(TAG, "detector ready") }
        } catch (e: Throwable) {
            // A missing native library is an Error, not an Exception: no crash for a sense.
            failedAt = now
            Log.w(TAG, "detector would not start (${e.javaClass.simpleName})")
            null
        }
    }

    private const val MAX_RESULTS = 25
}
