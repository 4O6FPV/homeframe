package app.homeframe.tablet

import android.annotation.SuppressLint
import android.content.Context
import android.graphics.Bitmap
import android.graphics.ImageFormat
import android.hardware.camera2.CameraCaptureSession
import android.hardware.camera2.CameraCharacteristics
import android.hardware.camera2.CameraDevice
import android.hardware.camera2.CameraManager
import android.hardware.camera2.CaptureRequest
import android.hardware.camera2.params.OutputConfiguration
import android.hardware.camera2.params.SessionConfiguration
import android.hardware.display.DisplayManager
import android.media.FaceDetector
import android.media.Image
import android.media.ImageReader
import android.os.Handler
import android.os.HandlerThread
import android.os.Looper
import android.os.SystemClock
import android.util.Log
import android.util.Range
import android.view.Display
import java.nio.ShortBuffer
import java.util.concurrent.CountDownLatch
import java.util.concurrent.TimeUnit

/**
 * Wake on a face, on the tablet: the front camera's frames, a few a second at most,
 * through Android's own face detector (`android.media.FaceDetector`, in every Android
 * since 1.0: no Play Services, no model to download, and nothing that phones home,
 * which ML Kit's usage logging would). A frame is turned into a small gray picture in
 * memory, looked at, and dropped; no frame is stored or sent anywhere.
 *
 * One front camera, two users. The security-camera stream ([CameraStreamer]) owns the
 * camera whenever it is wanted; a second client opening the same camera would take it
 * from the stream (Android gives a camera to its newest opener). So while the stream
 * runs, face frames come from the stream's own session, a small second output beside
 * the encoder's ([streamReader]): no second camera, nothing extra opened. Otherwise
 * [OwnFaceCamera] opens the front camera itself, small and slow, only while watching.
 *
 * The motion sensor reads the same frames ([MotionDetector], two a second at most):
 * whatever camera is already open for the stream or for faces, and our own camera only
 * when the motion sensor setting asks for it ([motionSensor]).
 *
 * Presence ([PresenceSense], people and dogs) reads the same frames too, at its served
 * rate, while the kiosk is in front and the setting is on ([presence]): our own camera
 * opens for it as for the motion sensor, but it never reads the stream's frames, so it
 * does not look while the stream holds the camera.
 *
 * All camera and face-detector work runs on one thread ([handler]); `onFace` is called
 * on the main thread, `onMotion` on this one. The object detector has its own thread.
 */
@SuppressLint("StaticFieldLeak") // holds the application context only (init)
object FaceSense : FaceWake {
    private const val TAG = "HfFace"
    private const val MAX_FACES = 3
    /** The detector's own floor is 0.3; a little above it is a face, not a lampshade. */
    private const val MIN_CONFIDENCE = 0.4f
    private const val RETRY_MS = 30_000L
    /** Motion looks at two frames a second at most, whatever the camera delivers. */
    private const val MOTION_INTERVAL_MS = 500L
    /** How often a motion that is on is checked for having gone quiet ([MotionDebounce]). */
    private const val MOTION_TICK_MS = 5_000L

    // The application context (init takes nothing else): it lives as long as the process.
    private lateinit var app: Context
    private val thread by lazy { HandlerThread("hf-face").apply { start() } }
    /** The face thread: camera callbacks, frames and the detector. */
    val handler: Handler by lazy { Handler(thread.looper) }
    private val main by lazy { Handler(Looper.getMainLooper()) }

    @Volatile private var onFace: (() -> Unit)? = null
    /** The kiosk asked us to look ([FaceWakePolicy]). */
    @Volatile var watching = false; private set
    /** The security-camera stream holds the camera; frames come from it, if at all. */
    @Volatile private var streamerHolds = false
    /** An intercom call shows the camera ([CallCamera]): nothing here opens it until the call lets go. */
    @Volatile private var callHolds = false
    /** The stream's session has the face output running. */
    @Volatile private var streamTap = false
    /** Why our own camera is not looking, while it should be. */
    @Volatile private var ownError: String? = null
    /** When the last face woke the screen (elapsed realtime), for the log. */
    @Volatile var lastFaceAt = 0L; private set
    /** The motion sensor setting wants our own camera open when nothing else has it ([MotionPolicy]). */
    @Volatile private var motionOwn = false
    /** Our own camera is open (for faces, for motion, or both). */
    @Volatile private var ownOpen = false
    /** Motion changed (on the face thread): the service tells the server. */
    @Volatile var onMotion: ((Boolean) -> Unit)? = null
    @Volatile private var motionOn = false
    /** Presence wants our own camera ([PresencePolicy]); it looks only at our own camera's frames. */
    @Volatile private var presenceOwn = false

    // Touched on the face thread only.
    private var own: OwnFaceCamera? = null
    private val gate = FaceGate()
    private val motion = MotionDetector()
    private val motionDebounce = MotionDebounce()
    private var lastMotionLook = Long.MIN_VALUE / 2
    private val motionTick: Runnable = object : Runnable {
        override fun run() {
            motionDebounce.tick(SystemClock.elapsedRealtime())?.let { motionChanged(it) }
            if (motionDebounce.on) handler.postDelayed(this, MOTION_TICK_MS)
        }
    }
    private var detector: FaceDetector? = null
    private var bitmap: Bitmap? = null
    private var luma = ByteArray(0)
    private val retry = Runnable { sync() }

    fun init(ctx: Context) {
        if (!::app.isInitialized) app = ctx.applicationContext
        PresenceSense.init(ctx)
    }

    override fun start(onFace: () -> Unit) {
        this.onFace = onFace
        watching = true
        handler.post { gate.reset(); sync() }
    }

    override fun stop() {
        watching = false
        onFace = null
        handler.post { sync() }
    }

    /**
     * The stream wants the camera (before it opens it), or has let it go (after it
     * closed it). Taking it waits until our own camera is closed, so the two never
     * fight over it.
     */
    fun streamerHolds(on: Boolean) {
        if (on == streamerHolds) return
        streamerHolds = on
        val done = CountDownLatch(1)
        handler.post { sync(); done.countDown() }
        done.await(5, TimeUnit.SECONDS)
    }

    /**
     * A call wants the camera (before it opens it), or has let it go (after it closed
     * it): as [streamerHolds], and waits the same way for our own camera to close.
     */
    fun callHolds(on: Boolean) {
        if (on == callHolds) return
        callHolds = on
        val done = CountDownLatch(1)
        handler.post { sync(); done.countDown() }
        done.await(5, TimeUnit.SECONDS)
    }

    /** The stream's session started or stopped with the face output in it. */
    fun streamTap(on: Boolean) { streamTap = on }

    /** The motion sensor setting's own camera, wanted or not (the service decides: [MotionPolicy]). */
    fun motionSensor(on: Boolean) {
        if (on == motionOwn) return
        motionOwn = on
        handler.post { sync() }
    }

    /**
     * Presence on or off (the kiosk decides, every tick while in front: [PresencePolicy]),
     * at [cfg]'s rate. Off forgets the counts and frees the detector.
     */
    fun presence(on: Boolean, cfg: PresenceConfig = PresenceSense.config) {
        PresenceSense.configure(cfg)
        if (on == presenceOwn) return
        presenceOwn = on
        if (!on) PresenceSense.stop()
        handler.post { sync() }
    }

    /** Presence is looking now: wanted, our own camera open, and the stream not holding it. */
    val presenceRunning: Boolean get() = presenceOwn && ownOpen && !streamerHolds && !callHolds

    /** `motion` and `motion_source` in the report: null while no frames are read and it is off. */
    fun motionReport(): Pair<Boolean?, String?> {
        val source = MotionPolicy.source(streamerHolds && streamTap, ownOpen, watching)
        return if (source == null && !motionOn) null to null else motionOn to source
    }

    private fun motionChanged(on: Boolean) {
        motionOn = on
        Log.i(TAG, "motion ${if (on) "on" else "off"}")
        if (on) { handler.removeCallbacks(motionTick); handler.postDelayed(motionTick, MOTION_TICK_MS) }
        onMotion?.invoke(on)
    }

    /** `face_wake` in the report ([FaceWakePolicy.state]). */
    fun reportState(enabled: Boolean): String {
        val error = when {
            !streamerHolds -> ownError
            !streamTap -> "no frames from the camera stream"
            else -> null
        }
        return FaceWakePolicy.state(enabled, watching, streamerHolds, error)
    }

    /**
     * Our own camera open while watching for faces, or while the motion sensor wants it,
     * and the stream does not hold it; closed otherwise. On the face thread.
     */
    private fun sync() {
        handler.removeCallbacks(retry)
        val wantOwn = CameraOwners.own(watching || motionOwn || presenceOwn, streamerHolds, callHolds) && ::app.isInitialized
        if (wantOwn && own == null) {
            if (!CameraStreamer.permitted(app)) {
                ownError = "no camera permission"
                handler.postDelayed(retry, RETRY_MS)
            } else {
                ownError = null
                own = OwnFaceCamera.open(app, handler, onFrame = { image, rotation -> look(image, rotation) }, onFailed = { reason ->
                    // A camera that would not open, or that another app took: close, and try later.
                    ownError = reason
                    own?.close()
                    own = null
                    ownOpen = false
                    handler.postDelayed(retry, RETRY_MS)
                })
            }
        } else if (!wantOwn && own != null) {
            own?.close()
            own = null
        }
        ownOpen = own != null
        if (!wantOwn) ownError = null
    }

    /** A frame from the stream's face output (its listener runs on [handler]). Always drained. */
    fun streamFrame(reader: ImageReader, sensorOrientation: Int) {
        val image = runCatching { reader.acquireLatestImage() }.getOrNull() ?: return
        look(image, FaceFrame.rotation(sensorOrientation, displayRotation()))
    }

    /**
     * Look at [image] for a face if the gate says so, and for motion at most every
     * [MOTION_INTERVAL_MS]; closes it either way. On the face thread. Any frame that
     * reaches here comes from a camera already open for the stream, face wake or the
     * motion sensor, so motion costs no extra camera time.
     */
    private fun look(image: Image, rotation: Int) {
        val now = SystemClock.elapsedRealtime()
        val face = watching && gate.look(now)
        val moving = now - lastMotionLook >= MOTION_INTERVAL_MS
        // Our own camera's frames only: the stream's session is the stream's.
        val counting = presenceOwn && !streamerHolds && PresenceSense.due(now)
        if (!face && !moving && !counting) { image.close(); return }
        if (moving) lastMotionLook = now
        if (counting) runCatching { PresenceSense.frame(image, rotation, now) }
        if (!face && !moving) { image.close(); return }
        val picture = try {
            val plane = image.planes[0]
            val buf = plane.buffer
            if (luma.size < buf.remaining()) luma = ByteArray(buf.remaining())
            buf.get(luma, 0, buf.remaining())
            if (moving) {
                val moved = motion.frame(luma, image.width, image.height, plane.rowStride, now)
                motionDebounce.frame(moved, now)?.let { motionChanged(it) }
            }
            if (face) FaceFrame.picture(luma, image.width, image.height, plane.rowStride, rotation) else null
        } catch (e: Exception) {
            null
        } finally {
            image.close()
        }
        if (!face || picture == null || picture.width < 2 || picture.height < 2) return
        val faces = detect(picture)
        if (gate.found(faces, now)) {
            lastFaceAt = now
            Log.i(TAG, "face: waking")
            val call = onFace ?: return
            main.post { if (watching) call() }
        }
    }

    private fun detect(p: FaceFrame.Picture): Int {
        var bmp = bitmap
        if (bmp == null || bmp.width != p.width || bmp.height != p.height) {
            bmp?.recycle()
            bmp = Bitmap.createBitmap(p.width, p.height, Bitmap.Config.RGB_565)
            bitmap = bmp
            detector = FaceDetector(p.width, p.height, MAX_FACES)
        }
        bmp!!.copyPixelsFromBuffer(ShortBuffer.wrap(p.pixels))
        val found = arrayOfNulls<FaceDetector.Face>(MAX_FACES)
        val n = runCatching { detector!!.findFaces(bmp, found) }.getOrDefault(0)
        return found.take(n).count { it != null && it.confidence() >= MIN_CONFIDENCE }
    }

    fun displayRotation(): Int {
        if (!::app.isInitialized) return 0
        val d = app.getSystemService(DisplayManager::class.java)?.getDisplay(Display.DEFAULT_DISPLAY) ?: return 0
        return d.rotation * 90
    }

    /** The front camera's id, or null. */
    fun frontId(mgr: CameraManager): String? = mgr.cameraIdList.firstOrNull {
        mgr.getCameraCharacteristics(it).get(CameraCharacteristics.LENS_FACING) == CameraCharacteristics.LENS_FACING_FRONT
    }
}

/**
 * The front camera opened for faces alone: one small YUV output, the lowest frame
 * rate the camera offers, no encoder. Asynchronous: opening reports through
 * `onFailed`, frames arrive through `onFrame`, both on the face thread.
 */
internal class OwnFaceCamera private constructor(private val reader: ImageReader) {
    private var device: CameraDevice? = null
    private var session: CameraCaptureSession? = null
    @Volatile private var closed = false

    fun close() {
        closed = true
        runCatching { session?.close() }
        runCatching { device?.close() }
        runCatching { reader.close() }
    }

    companion object {
        @SuppressLint("MissingPermission") // checked first: CameraStreamer.permitted
        fun open(
            ctx: Context,
            handler: Handler,
            onFrame: (Image, Int) -> Unit,
            onFailed: (String) -> Unit,
            /** Frames a second asked of the camera: 5 for faces, more for a call's picture ([CallCamera]). */
            fps: Int = 5,
        ): OwnFaceCamera? {
            val mgr = ctx.getSystemService(CameraManager::class.java) ?: return null.also { onFailed("no camera") }
            val id = runCatching { FaceSense.frontId(mgr) }.getOrNull() ?: return null.also { onFailed("no front camera") }
            val chars = mgr.getCameraCharacteristics(id)
            val orientation = chars.get(CameraCharacteristics.SENSOR_ORIENTATION) ?: 0
            val map = chars.get(CameraCharacteristics.SCALER_STREAM_CONFIGURATION_MAP) ?: return null.also { onFailed("no camera sizes") }
            val sizes = map.getOutputSizes(ImageFormat.YUV_420_888)?.map { it.width to it.height }.orEmpty()
            val (w, h) = CameraChoice.size(sizes, 640 to 480) ?: return null.also { onFailed("no camera sizes") }
            val range = CameraChoice.fpsRange(
                chars.get(CameraCharacteristics.CONTROL_AE_AVAILABLE_TARGET_FPS_RANGES)?.map { it.lower to it.upper }.orEmpty(), fps,
            )
            val reader = ImageReader.newInstance(w, h, ImageFormat.YUV_420_888, 2)
            val cam = OwnFaceCamera(reader)
            reader.setOnImageAvailableListener({ r ->
                val image = runCatching { r.acquireLatestImage() }.getOrNull() ?: return@setOnImageAvailableListener
                if (cam.closed) image.close() else onFrame(image, FaceFrame.rotation(orientation, FaceSense.displayRotation()))
            }, handler)
            try {
                mgr.openCamera(id, object : CameraDevice.StateCallback() {
                    override fun onOpened(d: CameraDevice) {
                        if (cam.closed) { d.close(); return }
                        cam.device = d
                        try {
                            d.createCaptureSession(
                                SessionConfiguration(
                                    SessionConfiguration.SESSION_REGULAR, listOf(OutputConfiguration(reader.surface)),
                                    { r -> handler.post(r) },
                                    object : CameraCaptureSession.StateCallback() {
                                        override fun onConfigured(s: CameraCaptureSession) {
                                            if (cam.closed) { s.close(); return }
                                            cam.session = s
                                            val request = d.createCaptureRequest(CameraDevice.TEMPLATE_PREVIEW).apply {
                                                addTarget(reader.surface)
                                                range?.let { set(CaptureRequest.CONTROL_AE_TARGET_FPS_RANGE, Range(it.first, it.second)) }
                                            }.build()
                                            runCatching { s.setRepeatingRequest(request, null, handler) }
                                                .onFailure { if (!cam.closed) onFailed("camera would not start") }
                                        }
                                        override fun onConfigureFailed(s: CameraCaptureSession) {
                                            if (!cam.closed) onFailed("camera would not start")
                                        }
                                    },
                                ),
                            )
                        } catch (e: Exception) {
                            if (!cam.closed) onFailed("camera would not start")
                        }
                    }
                    override fun onDisconnected(d: CameraDevice) {
                        d.close()
                        if (!cam.closed) onFailed("camera taken by another app")
                    }
                    override fun onError(d: CameraDevice, error: Int) {
                        d.close()
                        if (!cam.closed) onFailed("camera error $error")
                    }
                }, handler)
            } catch (e: Exception) {
                cam.close()
                onFailed("camera failed (${e.javaClass.simpleName})")
                return null
            }
            return cam
        }
    }
}
